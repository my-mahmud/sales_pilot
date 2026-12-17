"""CRM Phase 2: email verification (prompts/phases/phase-02-email-verification.md).

Unit: stop rules, final verdict, every provider's status mapping, internal checks.
API: user-chosen pipelines (single provider, default, custom chain) with every
stop rule, per-step outcomes, verdict propagation to leads/contacts, freshness
reuse, quota, retries and provider errors, bulk jobs, permissions, secrets.

External providers are replaced by scripted FakeProviders (no network)."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.crm.models import Contact, Lead
from app.models.crm.verification import EmailVerificationProviderConfig, EmailVerificationResult
from app.services.verification import runner as runner_module
from app.services.verification.pipeline import StepView, final_verdict, should_stop
from app.services.verification.providers import internal as internal_module
from app.services.verification.providers.fake import FakeProvider, check
from app.services.verification.providers.hunter import map_hunter
from app.services.verification.providers.internal import InternalProvider
from app.services.verification.providers.neverbounce import map_neverbounce
from app.services.verification.providers.reacher import map_reacher
from app.services.verification.providers.zerobounce import map_zerobounce
from app.services.verification.registry import ADAPTER_OVERRIDES
from app.services.verification.types import (
    ProviderAuthError,
    ProviderBadResponse,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderTemporaryError,
)
from app.tests.conftest import register_user
from app.tests.test_rbac import _invite_and_accept


EXTERNAL = ("reacher", "zerobounce", "neverbounce", "hunter")


# ─── Unit: rules ───────────────────────────────────────────────────────────────


def test_stop_rules() -> None:
    assert should_stop("stop_on_definitive", "pass") and should_stop("stop_on_definitive", "fail")
    assert not any(should_stop("stop_on_definitive", o) for o in ("warn", "inconclusive", "error"))
    assert should_stop("stop_on_fail", "fail") and should_stop("stop_on_fail", "warn")
    assert not any(should_stop("stop_on_fail", o) for o in ("pass", "inconclusive", "error"))
    assert not any(should_stop("run_all", o) for o in ("pass", "fail", "warn", "inconclusive", "error"))


def test_final_verdict_most_severe_wins_and_flags_conflict() -> None:
    v = final_verdict([
        StepView("internal", "inconclusive", "unknown"),
        StepView("reacher", "pass", "valid"),
        StepView("zerobounce", "fail", "invalid"),
    ])
    assert (v.status, v.decided_by, v.conflict) == ("invalid", "zerobounce", True)

    v = final_verdict([StepView("internal", "inconclusive", "unknown"), StepView("hunter", "warn", "catch_all"),
                       StepView("neverbounce", "pass", "valid")])
    assert (v.status, v.decided_by, v.conflict) == ("catch_all", "hunter", False)

    v = final_verdict([StepView("internal", "inconclusive", "unknown"), StepView("reacher", "error", "error"),
                       StepView("zerobounce", "skipped", None)])
    assert (v.status, v.decided_by) == ("unknown", "internal")

    v = final_verdict([StepView("reacher", "error", "error"), StepView("hunter", "error", "error")])
    assert v.status == "error"


# ─── Unit: provider mappings ───────────────────────────────────────────────────


def test_reacher_mapping() -> None:
    assert map_reacher({"is_reachable": "safe"}).status == "valid"
    invalid = map_reacher({"is_reachable": "invalid", "mx": {"accepts_mail": True}, "smtp": {"is_deliverable": False}})
    assert (invalid.status, invalid.sub_status) == ("invalid", "mailbox_not_found")
    assert map_reacher({"is_reachable": "invalid", "mx": {"accepts_mail": False}}).sub_status == "no_mail_server"
    assert map_reacher({"is_reachable": "risky", "smtp": {"is_catch_all": True}}).status == "catch_all"
    risky = map_reacher({"is_reachable": "risky", "misc": {"is_disposable": True}})
    assert (risky.status, risky.sub_status) == ("risky", "disposable")
    assert map_reacher({"is_reachable": "unknown"}).status == "unknown"
    assert map_reacher({"is_reachable": "safe"}).credits_used == 0
    with pytest.raises(ProviderBadResponse):
        map_reacher({"error": "boom"})


def test_zerobounce_mapping() -> None:
    expected = {"valid": "valid", "invalid": "invalid", "catch-all": "catch_all", "unknown": "unknown",
                "spamtrap": "risky", "abuse": "risky", "do_not_mail": "risky"}
    for code, status in expected.items():
        result = map_zerobounce({"status": code, "sub_status": "", "mx_found": "true"})
        assert result.status == status, code
        assert result.credits_used == (0 if code == "unknown" else 1)
    assert map_zerobounce({"status": "do_not_mail", "sub_status": "role_based"}).flags["is_role_based"] is True
    with pytest.raises(ProviderQuotaExceeded):
        map_zerobounce({"error": "Your account ran out of credits"})
    with pytest.raises(ProviderAuthError):
        map_zerobounce({"error": "Invalid API Key"})
    with pytest.raises(ProviderBadResponse):
        map_zerobounce({"status": "weird"})


def test_neverbounce_mapping() -> None:
    expected = {"valid": "valid", "invalid": "invalid", "disposable": "risky", "catchall": "catch_all",
                "unknown": "unknown"}
    for code, status in expected.items():
        assert map_neverbounce({"status": "success", "result": code, "flags": ["has_dns_mx"]}).status == status
    with pytest.raises(ProviderAuthError):
        map_neverbounce({"status": "auth_failure", "message": "Invalid API key"})
    with pytest.raises(ProviderRateLimited):
        map_neverbounce({"status": "throttle_triggered"})
    with pytest.raises(ProviderTemporaryError):
        map_neverbounce({"status": "temp_unavail"})
    with pytest.raises(ProviderQuotaExceeded):
        map_neverbounce({"status": "general_failure", "message": "Insufficient credits"})


def test_hunter_mapping() -> None:
    expected = {"valid": "valid", "invalid": "invalid", "accept_all": "catch_all", "disposable": "risky",
                "unknown": "unknown"}
    for code, status in expected.items():
        assert map_hunter(200, {"data": {"status": code}}).status == status
    assert map_hunter(200, {"data": {"status": "webmail", "result": "deliverable"}}).status == "valid"
    assert map_hunter(200, {"data": {"status": "webmail", "result": "undeliverable"}}).status == "invalid"
    assert map_hunter(222, {"data": {}}).status == "unknown"
    with pytest.raises(ProviderTemporaryError):
        map_hunter(202, {})
    with pytest.raises(ProviderRateLimited):
        map_hunter(403, {})
    with pytest.raises(ProviderQuotaExceeded):
        map_hunter(429, {})


async def test_internal_checks(monkeypatch) -> None:
    domains = {
        "example.com": ("ok", None, {"mx_found": True}),
        "nowhere-xyz.com": ("invalid", "domain_not_found", {"mx_found": False}),
        "slow.com": ("unknown", "dns_timeout", {"mx_found": None}),
        "mailinator.com": ("ok", None, {"mx_found": True}),
    }

    async def fake_domain(domain: str):
        return domains[domain]

    monkeypatch.setattr(internal_module, "_check_domain", fake_domain)
    provider = InternalProvider()
    assert (await provider.verify("not an email")).status == "invalid"
    assert (await provider.verify("a@nowhere-xyz.com")).sub_status == "domain_not_found"
    disposable = await provider.verify("x@mailinator.com")
    assert (disposable.status, disposable.sub_status) == ("risky", "disposable")
    role = await provider.verify("sales@example.com")
    assert (role.status, role.flags["is_role_based"]) == ("unknown", True)
    assert (await provider.verify("ada@slow.com")).sub_status == "dns_timeout"
    assert (await provider.verify("ada@example.com")).status != "valid"  # internal never confirms a mailbox


# ─── API fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
def providers(monkeypatch):
    """Eager execution + scripted adapters. Default script: internal unknown,
    every external provider unknown (0 credits for unknown on paid ones)."""
    monkeypatch.setattr(get_settings(), "verification_execute_eagerly", True)
    monkeypatch.setattr(runner_module, "BACKOFF_SECONDS", (0.0, 0.0))
    fakes = {
        "internal": FakeProvider("internal", {"*": check("unknown", credits=0)}),
        **{name: FakeProvider(name, {"*": check("unknown", credits=0)}) for name in EXTERNAL},
    }
    ADAPTER_OVERRIDES.clear()
    ADAPTER_OVERRIDES.update(fakes)
    yield fakes
    ADAPTER_OVERRIDES.clear()


async def _configure(client: AsyncClient, *names: str) -> None:
    for name in names:
        body = {"base_url": "http://reacher.test:8080"} if name == "reacher" else {"api_key": f"{name}-secret-key"}
        response = await client.put(f"/api/v1/verification/providers/{name}", json=body)
        assert response.status_code == 200, response.text


async def _lead(client: AsyncClient, email: str | None, **extra) -> dict:
    response = await client.post("/api/v1/leads", json={"first_name": "Ada", "email": email, **extra})
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _verify_lead(client: AsyncClient, lead_id: str, **pipeline) -> dict:
    response = await client.post(f"/api/v1/leads/{lead_id}/verify-email", json=pipeline)
    assert response.status_code == 202, response.text
    run = response.json()["data"]
    assert run["status"] == "completed", run
    return run


def _steps(run: dict) -> list[tuple[str, str, str | None]]:
    return [(s["provider"], s["outcome"], s["skip_reason"]) for s in run["steps"]]


# ─── API: pipelines ────────────────────────────────────────────────────────────


async def test_single_provider_hunter_only(client: AsyncClient, db: AsyncSession, providers) -> None:
    await register_user(client)
    await _configure(client, *EXTERNAL)
    providers["hunter"].script["*"] = check("valid")
    lead = await _lead(client, "Ada@Example.com")

    run = await _verify_lead(client, lead["id"], mode="single", steps=["hunter"])
    assert _steps(run) == [("internal", "inconclusive", None), ("hunter", "pass", None)]
    assert (run["final_status"], run["decided_by"], run["credits_total"]) == ("valid", "hunter", 1)
    assert run["steps"][1]["label"] == "Hunter"
    assert providers["reacher"].calls == [] and providers["zerobounce"].calls == []

    fetched = (await client.get(f"/api/v1/leads/{lead['id']}")).json()["data"]
    assert (fetched["email_verification_status"], fetched["email_verified_by"]) == ("valid", "hunter")

    summary = (await client.get(f"/api/v1/leads/{lead['id']}/email-verification")).json()["data"]
    assert summary["status"] == "valid" and summary["latest_run"]["id"] == run["id"]


async def test_full_chain_stops_at_first_clear_answer(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, *EXTERNAL)
    providers["zerobounce"].script["*"] = check("valid")
    lead = await _lead(client, "grace@example.com")

    run = await _verify_lead(
        client, lead["id"], mode="custom", steps=["reacher", "zerobounce", "neverbounce", "hunter"],
        stop_rule="stop_on_definitive",
    )
    assert _steps(run) == [
        ("internal", "inconclusive", None),
        ("reacher", "inconclusive", None),
        ("zerobounce", "pass", None),
        ("neverbounce", "skipped", "stopped_early"),
        ("hunter", "skipped", "stopped_early"),
    ]
    assert run["final_status"] == "valid" and run["decided_by"] == "zerobounce"
    assert providers["neverbounce"].calls == [] and providers["hunter"].calls == []


async def test_stop_on_fail_runs_while_passing_and_run_all_flags_conflict(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, *EXTERNAL)
    for name in EXTERNAL:
        providers[name].script["*"] = check("valid")
    lead = await _lead(client, "linus@example.com")
    run = await _verify_lead(client, lead["id"], mode="custom", steps=list(EXTERNAL), stop_rule="stop_on_fail")
    assert [s[1] for s in _steps(run)] == ["inconclusive", "pass", "pass", "pass", "pass"]

    providers["neverbounce"].script["*"] = check("invalid")
    other = await _lead(client, "margaret@example.com")
    run = await _verify_lead(client, other["id"], mode="custom", steps=list(EXTERNAL), stop_rule="run_all")
    assert [s[1] for s in _steps(run)] == ["inconclusive", "pass", "pass", "fail", "pass"]
    assert (run["final_status"], run["decided_by"], run["conflict"]) == ("invalid", "neverbounce", True)


async def test_internal_invalid_skips_every_paid_step(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, *EXTERNAL)
    providers["internal"].script["*"] = check("invalid", credits=0, sub_status="domain_not_found")
    lead = await _lead(client, "nobody@nowhere.example")
    run = await _verify_lead(client, lead["id"], mode="custom", steps=list(EXTERNAL), stop_rule="run_all")
    assert [s[2] for s in _steps(run)[1:]] == ["internal_invalid"] * 4
    assert run["final_status"] == "invalid" and run["credits_total"] == 0
    assert all(providers[name].calls == [] for name in EXTERNAL)


async def test_default_pipeline_drops_unconfigured_and_custom_rejects_them(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "zerobounce")
    providers["zerobounce"].script["*"] = check("catch_all")
    lead = await _lead(client, "ken@example.com")

    run = await _verify_lead(client, lead["id"])  # default mode
    assert run["pipeline"]["steps"] == ["zerobounce"]
    assert set(run["pipeline"]["dropped"]) == {"reacher", "neverbounce", "hunter"}
    assert run["final_status"] == "catch_all"

    bad = await client.post(f"/api/v1/leads/{lead['id']}/verify-email", json={"mode": "single", "steps": ["hunter"]})
    assert bad.status_code == 400 and "Hunter" in bad.json()["message"]
    dup = await client.post(f"/api/v1/leads/{lead['id']}/verify-email",
                            json={"mode": "custom", "steps": ["zerobounce", "zerobounce"]})
    assert dup.status_code == 400


async def test_fresh_results_are_reused_unless_forced(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "zerobounce")
    providers["zerobounce"].script["*"] = check("valid")
    lead = await _lead(client, "barbara@example.com")

    await _verify_lead(client, lead["id"], mode="single", steps=["zerobounce"])
    again = await _verify_lead(client, lead["id"], mode="single", steps=["zerobounce"])
    assert again["steps"][1]["cached"] is True and again["credits_total"] == 0
    assert len(providers["zerobounce"].calls) == 1

    forced = await _verify_lead(client, lead["id"], mode="single", steps=["zerobounce"], force=True)
    assert forced["steps"][1]["cached"] is False and len(providers["zerobounce"].calls) == 2


async def test_verdict_updates_linked_contact_and_email_valid(client: AsyncClient, db: AsyncSession, providers) -> None:
    await register_user(client)
    await _configure(client, "hunter")
    providers["hunter"].script["*"] = check("invalid")
    contact = (await client.post("/api/v1/contacts", json={"email": "alan@example.com"})).json()["data"]
    lead = await _lead(client, "alan@example.com")

    await _verify_lead(client, lead["id"], mode="single", steps=["hunter"])
    stored = await db.get(Contact, uuid.UUID(contact["id"]))
    await db.refresh(stored)
    assert (stored.email_verification_status, stored.email_valid) == ("invalid", False)

    listed = (await client.get("/api/v1/contacts", params={"verification_status": "invalid"})).json()["data"]
    assert [c["id"] for c in listed] == [contact["id"]]
    leads = (await client.get("/api/v1/leads", params={"verification_status": "invalid"})).json()["data"]
    assert [item["id"] for item in leads] == [lead["id"]]
    unverified = (await client.get("/api/v1/leads", params={"verification_status": "unverified"})).json()["data"]
    assert unverified == []

    by_contact = await client.post(f"/api/v1/contacts/{contact['id']}/verify-email",
                                   json={"mode": "single", "steps": ["hunter"]})
    assert by_contact.status_code == 202 and by_contact.json()["data"]["contact_id"] == contact["id"]


# ─── API: provider failures, quota ─────────────────────────────────────────────


async def test_retries_temporary_errors_and_rate_limits(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "neverbounce")
    providers["neverbounce"].script["*"] = [
        ProviderTemporaryError("timeout"), ProviderRateLimited("slow down", retry_after=0), check("valid"),
    ]
    lead = await _lead(client, "tim@example.com")
    run = await _verify_lead(client, lead["id"], mode="single", steps=["neverbounce"])
    assert run["final_status"] == "valid" and len(providers["neverbounce"].calls) == 3


async def test_errors_are_recorded_and_chain_continues(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "reacher", "zerobounce")
    providers["reacher"].script["*"] = ProviderTemporaryError("Reacher timed out.")
    providers["zerobounce"].script["*"] = ProviderBadResponse("garbled")
    lead = await _lead(client, "edsger@example.com")
    run = await _verify_lead(client, lead["id"], mode="custom", steps=["reacher", "zerobounce"])
    assert [s[1] for s in _steps(run)] == ["inconclusive", "error", "error"]
    assert run["steps"][1]["error_message"] == "Reacher timed out."
    assert len(providers["reacher"].calls) == 3  # retried, then gave up
    assert run["final_status"] == "unknown"


async def test_quota_and_bad_key_block_provider_for_rest_of_bulk_job(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "zerobounce", "hunter")
    assert (await client.put("/api/v1/verification/providers/zerobounce", json={"monthly_quota": 1})).status_code == 200
    providers["zerobounce"].script["*"] = check("unknown", credits=1)
    providers["hunter"].script["*"] = ProviderAuthError("Hunter rejected the credentials (HTTP 401).")
    ids = [(await _lead(client, f"user{i}@example.com"))["id"] for i in range(3)]

    response = await client.post("/api/v1/leads/bulk/verify-email",
                                 json={"ids": ids, "mode": "custom", "steps": ["zerobounce", "hunter"]})
    assert response.status_code == 202, response.text
    job = response.json()["data"]
    assert (job["status"], job["processed"], job["total"]) == ("completed", 3, 3)
    assert job["credits"] == {"zerobounce": 1}
    assert len(providers["zerobounce"].calls) == 1 and len(providers["hunter"].calls) == 1
    assert "Hunter" in job["error_message"]

    results = (await client.get(f"/api/v1/verification/jobs/{job['id']}/results")).json()["data"]
    later = [r for r in results if r["email"] != "user0@example.com"]
    assert all(r["steps"][1]["skip_reason"] == "quota_reached" for r in later)
    assert all(r["steps"][2]["skip_reason"] == "provider_unavailable" for r in later)


# ─── API: bulk ─────────────────────────────────────────────────────────────────


async def test_bulk_dedupes_emails_skips_missing_and_is_idempotent(
    client: AsyncClient, db: AsyncSession, providers
) -> None:
    await register_user(client)
    await _configure(client, "reacher")
    providers["reacher"].script = {"a@example.com": check("valid", credits=0), "*": check("catch_all", credits=0)}
    a = await _lead(client, "a@example.com")
    b = await _lead(client, "b@example.com")
    no_email = await _lead(client, None, phone="+1 555 0100")

    estimate = await client.post("/api/v1/verification/estimate", json={
        "target_type": "lead", "ids": [a["id"], b["id"], no_email["id"]], "mode": "single", "steps": ["reacher"],
    })
    assert estimate.status_code == 200, estimate.text
    est = estimate.json()["data"]
    assert (est["emails"], est["no_email"]) == (2, 1)
    assert est["providers"][0]["worst_case_credits"] == 0  # self-hosted

    job = (await client.post("/api/v1/leads/bulk/verify-email", json={
        "ids": [a["id"], b["id"], no_email["id"]], "mode": "single", "steps": ["reacher"],
    })).json()["data"]
    assert (job["total"], job["skipped_no_email"], job["counts"]) == (2, 1, {"valid": 1, "catch_all": 1})

    from app.services.verification.service import VerificationService

    await VerificationService(db).process_job(uuid.UUID(job["id"]))  # duplicate delivery: no-op
    assert len(providers["reacher"].calls) == 2
    fetched = (await client.get(f"/api/v1/verification/jobs/{job['id']}")).json()["data"]
    assert fetched["status"] == "completed"
    cancel = await client.post(f"/api/v1/verification/jobs/{job['id']}/cancel")
    assert cancel.status_code == 409


class WorkerKilled(BaseException):
    """Escapes every `except Exception`, like a worker process dying mid-step."""


async def test_crashed_run_resumes_without_repeating_paid_steps(
    client: AsyncClient, db: AsyncSession, providers, monkeypatch
) -> None:
    from app.models.crm.verification import EmailVerificationRun
    from app.services.verification.service import VerificationService

    await register_user(client)
    await _configure(client, "zerobounce", "neverbounce")
    providers["zerobounce"].script["*"] = check("unknown", credits=1)
    providers["neverbounce"].script["*"] = WorkerKilled()
    lead = await _lead(client, "crash@example.com")

    async def queue_only(self, run_id):  # leave the run queued, as if waiting for a worker
        return None

    monkeypatch.setattr(VerificationService, "_dispatch_run", queue_only)
    queued = await client.post(f"/api/v1/leads/{lead['id']}/verify-email",
                               json={"mode": "custom", "steps": ["zerobounce", "neverbounce"]})
    assert queued.status_code == 202 and queued.json()["data"]["status"] == "queued"
    run_id = uuid.UUID(queued.json()["data"]["id"])

    with pytest.raises(WorkerKilled):  # the worker dies during step 2
        await VerificationService(db).execute_run(run_id)
    await db.rollback()

    run = await db.get(EmailVerificationRun, run_id)
    await db.refresh(run)
    assert run.status == "running"
    run.heartbeat_at = None  # the worker is gone
    await db.commit()
    providers["neverbounce"].script["*"] = check("valid")
    await VerificationService(db).execute_run(run.id)
    await db.refresh(run)
    assert run.status == "completed" and run.final_status == "valid"
    assert len(providers["zerobounce"].calls) == 1  # step 1 was not paid for twice
    assert run.credits_total == 2


# ─── API: settings, secrets, permissions ───────────────────────────────────────


async def test_provider_keys_are_encrypted_and_never_returned(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    # A key in the local .env would keep the provider configured after the org key is cleared.
    monkeypatch.setattr(get_settings(), "zerobounce_api_key", None)
    await register_user(client)
    response = await client.put("/api/v1/verification/providers/zerobounce", json={"api_key": "zb-very-secret"})
    data = response.json()["data"]
    assert data["configured"] and data["has_org_api_key"] and data["credential_source"] == "organization"
    assert "zb-very-secret" not in response.text
    stored = await db.scalar(select(EmailVerificationProviderConfig))
    assert stored.api_key_encrypted and "zb-very-secret" not in stored.api_key_encrypted

    listing = await client.get("/api/v1/verification/providers")
    assert "zb-very-secret" not in listing.text
    names = [p["name"] for p in listing.json()["data"]]
    assert names == ["internal", "reacher", "zerobounce", "neverbounce", "hunter"]

    cleared = await client.put("/api/v1/verification/providers/zerobounce", json={"api_key": ""})
    assert cleared.json()["data"]["configured"] is False

    bad_url = await client.put("/api/v1/verification/providers/reacher", json={"base_url": "reacher.local"})
    assert bad_url.status_code == 400


async def test_settings_round_trip_and_locked_pipeline(client: AsyncClient, db: AsyncSession, providers) -> None:
    body = await register_user(client)
    await _configure(client, "hunter", "zerobounce")
    saved = await client.put("/api/v1/verification/settings", json={
        "default_steps": ["hunter", "zerobounce"], "default_stop_rule": "run_all", "freshness_days": 30,
        "allow_custom_pipeline": False,
    })
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["default_steps"] == ["hunter", "zerobounce"]

    sales = await _invite_and_accept(client, db, owner_organization_id=body["data"]["organization_id"],
                                     role_name="sales")
    lead = await _lead(client, "sales-check@example.com")
    custom = await sales.post(f"/api/v1/leads/{lead['id']}/verify-email", json={"mode": "single", "steps": ["hunter"]})
    assert custom.status_code == 403
    default = await sales.post(f"/api/v1/leads/{lead['id']}/verify-email", json={})
    assert default.status_code == 202
    assert default.json()["data"]["pipeline"]["steps"] == ["hunter", "zerobounce"]
    assert default.json()["data"]["pipeline"]["stop_rule"] == "run_all"
    await sales.aclose()


async def test_permissions(client: AsyncClient, db: AsyncSession, providers) -> None:
    body = await register_user(client)
    await _configure(client, "hunter")
    lead = await _lead(client, "perm@example.com")
    org_id = body["data"]["organization_id"]

    sales = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="sales")
    assert (await sales.post(f"/api/v1/leads/{lead['id']}/verify-email", json={})).status_code == 202
    assert (await sales.post("/api/v1/leads/bulk/verify-email", json={"ids": [lead["id"]]})).status_code == 403
    assert (await sales.put("/api/v1/verification/providers/hunter", json={"api_key": "x"})).status_code == 403
    forced = await sales.post(f"/api/v1/leads/{lead['id']}/verify-email", json={"force": True})
    assert forced.status_code == 403
    await sales.aclose()

    member = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="member")
    assert (await member.post(f"/api/v1/leads/{lead['id']}/verify-email", json={})).status_code == 403
    await member.aclose()


async def test_tenant_isolation(client: AsyncClient, providers) -> None:
    await register_user(client)
    await _configure(client, "hunter")
    lead = await _lead(client, "mine@example.com")
    run = await _verify_lead(client, lead["id"], mode="single", steps=["hunter"])

    other = AsyncClient(transport=client._transport, base_url="http://test")
    await register_user(other)
    assert (await other.get(f"/api/v1/verification/runs/{run['id']}")).status_code == 404
    assert (await other.post(f"/api/v1/leads/{lead['id']}/verify-email", json={})).status_code == 404
    await other.aclose()


async def test_usage_report_matches_call_log(client: AsyncClient, db: AsyncSession, providers) -> None:
    await register_user(client)
    await _configure(client, "zerobounce")
    await client.put("/api/v1/verification/providers/zerobounce", json={"cost_per_check": 0.008})
    providers["zerobounce"].script["*"] = check("valid")
    for i in range(3):
        lead = await _lead(client, f"usage{i}@example.com")
        await _verify_lead(client, lead["id"], mode="single", steps=["zerobounce"])

    lines = (await client.get("/api/v1/verification/usage")).json()["data"]
    zb = next(line for line in lines if line["provider"] == "zerobounce")
    assert (zb["checks"], zb["credits"], zb["by_status"]) == (3, 3, {"valid": 3})
    assert zb["estimated_cost"] == pytest.approx(0.024)
    stored = list(await db.scalars(select(EmailVerificationResult).where(EmailVerificationResult.provider == "zerobounce")))
    assert sum(r.credits_used for r in stored) == zb["credits"] == len(providers["zerobounce"].calls)


async def test_lead_without_email_cannot_be_verified(client: AsyncClient, providers) -> None:
    await register_user(client)
    lead = await _lead(client, None, phone="+1 555 0101")
    response = await client.post(f"/api/v1/leads/{lead['id']}/verify-email", json={})
    assert response.status_code == 400
    stored_leads = (await client.get("/api/v1/leads")).json()["data"]
    assert stored_leads[0]["email_verification_status"] is None
    _ = Lead  # model import kept for readers: verdicts land on leads.email_verification_status
