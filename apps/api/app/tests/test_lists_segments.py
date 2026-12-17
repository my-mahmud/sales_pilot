"""CRM Phase 5 — lists, segments, rule engine, explain, audiences.

The rule-engine cases run against a small hand-built data set where the
expected members of every rule were worked out by hand (pass goal: 100%
match). Then lists, bulk add from a segment, live membership, permissions,
tenant isolation, merge interplay and a 100,000-contact speed check.
"""

import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.audiences import ContactListMembership
from app.models.crm.models import Company, CompanyTag, Contact, Lead, LeadTag, Tag
from app.services.segments.rules import parse_rules, summarize
from app.tests.conftest import register_user
from app.tests.test_rbac import _invite_and_accept

pytestmark = pytest.mark.asyncio

NOW = datetime.now(timezone.utc)


@pytest.fixture(autouse=True)
def eager_jobs(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "crm_jobs_execute_eagerly", True)


def _c(field: str, operator: str, value=None) -> dict:
    return {"field": field, "operator": operator, "value": value}


def _and(*conditions) -> dict:
    return {"op": "and", "conditions": list(conditions)}


def _or(*conditions) -> dict:
    return {"op": "or", "conditions": list(conditions)}


async def _seed(client: AsyncClient, db: AsyncSession) -> dict:
    """Five visible contacts plus an archived one, a deleted one and one in another org."""
    owner = await register_user(client)
    org = uuid.UUID(owner["data"]["organization_id"])
    owner_id = uuid.UUID((await client.get("/api/v1/auth/me")).json()["data"]["user"]["id"])

    acme = Company(organization_id=org, name="Acme", domain="acme.com", industry="SaaS", employee_count=120,
                   size_range="51-200", country="US")
    globex = Company(organization_id=org, name="Globex", domain="globex.de", industry="Retail", employee_count=2000,
                     size_range="1001-5000", country="DE")
    nameless = Company(organization_id=org, name="Nameless", domain="nameless.io")
    db.add_all([acme, globex, nameless])
    await db.flush()

    def contact(first: str, email: str, **kw) -> Contact:
        return Contact(organization_id=org, first_name=first, email=email, email_normalized=email.lower(), **kw)

    ada = contact("Ada", "ada@acme.com", company_id=acme.id, job_title="VP Sales", seniority="vp", country="US",
                  email_verification_status="valid", icp_score=82, icp_band="A", lifecycle_status="qualified",
                  source="manual", is_decision_maker=True, owner_id=owner_id, last_activity_at=NOW - timedelta(days=5))
    bob = contact("Bob", "bob@acme.com", company_id=acme.id, job_title="Engineer", seniority="senior", country="US",
                  email_verification_status="invalid", icp_score=40, icp_band="C", lifecycle_status="new",
                  source="csv_import", is_decision_maker=False, last_activity_at=NOW - timedelta(days=60))
    cy = contact("Cy", "cy@globex.de", company_id=globex.id, job_title="Head of Ops", seniority="head", country="DE",
                 icp_score=70, icp_band="B", lifecycle_status="active", source="csv_import")
    dee = contact("Dee", "dee@gmail.com", email_verification_status="risky", lifecycle_status="new", source="manual",
                  last_activity_at=NOW - timedelta(days=1))
    eve = contact("Eve", "eve@nameless.io", company_id=nameless.id, job_title="", email_verification_status="valid",
                  icp_score=95, icp_band="A", lifecycle_status="customer", source="api")
    archived = contact("Arch", "arch@acme.com", company_id=acme.id, email_verification_status="valid",
                       archived_at=NOW, icp_score=99)
    deleted = contact("Del", "del@acme.com", company_id=acme.id, email_verification_status="valid",
                      deleted_at=NOW, icp_score=99)
    db.add_all([ada, bob, cy, dee, eve, archived, deleted])
    await db.flush()

    hot = Tag(organization_id=org, name="Hot")
    enterprise = Tag(organization_id=org, name="enterprise")
    db.add_all([hot, enterprise])
    await db.flush()
    lead = Lead(organization_id=org, contact_id=ada.id, email="ada@acme.com", first_name="Ada")
    db.add(lead)
    await db.flush()
    db.add_all([LeadTag(lead_id=lead.id, tag_id=hot.id), CompanyTag(company_id=acme.id, tag_id=enterprise.id)])
    await db.commit()
    return {
        "org": org, "owner_id": owner_id,
        "ids": {c.first_name: str(c.id) for c in (ada, bob, cy, dee, eve, archived, deleted)},
    }


async def _names(client: AsyncClient, rules: dict) -> set[str]:
    response = await client.post("/api/v1/segments/preview", json={"rules": rules, "page_size": 100})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    names = {c["first_name"] for c in data["contacts"]}
    assert data["count"] == len(names)
    return names


ALL = {"Ada", "Bob", "Cy", "Dee", "Eve"}


# ─── Rule engine: every operator against hand-computed sets ─────────────────


async def test_every_operator_matches_hand_computed_sets(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    cases: list[tuple[dict, set[str]]] = [
        (_c("company.industry", "eq", "saas"), {"Ada", "Bob"}),
        (_c("company.industry", "neq", "SaaS"), {"Cy", "Dee", "Eve"}),  # negatives include empty values
        (_c("company.industry", "in", ["SaaS", "retail"]), {"Ada", "Bob", "Cy"}),
        (_c("company.industry", "not_in", ["SaaS"]), {"Cy", "Dee", "Eve"}),
        (_c("contact.job_title", "contains", "HEAD"), {"Cy"}),
        (_c("contact.job_title", "contains", "%"), set()),  # wildcards are literal
        (_c("contact.job_title", "is_empty"), {"Dee", "Eve"}),  # NULL and ""
        (_c("contact.job_title", "is_not_empty"), {"Ada", "Bob", "Cy"}),
        (_c("contact.icp_score", "gte", 70), {"Ada", "Cy", "Eve"}),
        (_c("contact.icp_score", "lte", 70), {"Bob", "Cy"}),
        (_c("contact.icp_score", "eq", 70), {"Cy"}),
        (_c("contact.icp_score", "neq", 70), {"Ada", "Bob", "Dee", "Eve"}),
        (_c("contact.icp_score", "is_empty"), {"Dee"}),
        (_c("contact.verification_status", "in", ["valid", "unverified"]), {"Ada", "Cy", "Eve"}),
        (_c("contact.verification_status", "not_in", ["valid"]), {"Bob", "Cy", "Dee"}),
        (_c("contact.verification_status", "eq", "unverified"), {"Cy"}),
        (_c("contact.verification_status", "neq", "unverified"), {"Ada", "Bob", "Dee", "Eve"}),
        (_c("contact.last_activity_at", "after", "-30d"), {"Ada", "Dee"}),
        (_c("contact.last_activity_at", "before", "-30d"), {"Bob"}),
        (_c("contact.last_activity_at", "is_empty"), {"Cy", "Eve"}),
        (_c("contact.created_at", "after", (NOW - timedelta(days=1)).date().isoformat()), ALL),
        (_c("contact.created_at", "before", "2000-01-01"), set()),
        (_c("contact.is_decision_maker", "eq", True), {"Ada"}),
        (_c("contact.is_decision_maker", "eq", False), {"Bob"}),
        (_c("contact.is_decision_maker", "is_empty"), {"Cy", "Dee", "Eve"}),
        (_c("contact.tags", "in", ["HOT"]), {"Ada"}),
        (_c("contact.tags", "not_in", ["hot"]), {"Bob", "Cy", "Dee", "Eve"}),
        (_c("contact.tags", "is_empty"), {"Bob", "Cy", "Dee", "Eve"}),
        (_c("company.tags", "in", ["Enterprise"]), {"Ada", "Bob"}),
        (_c("company.tags", "is_not_empty"), {"Ada", "Bob"}),
        (_c("contact.email_domain", "eq", "ACME.com"), {"Ada", "Bob"}),
        (_c("contact.email", "contains", "@gmail"), {"Dee"}),
        (_c("contact.name", "eq", "ada"), {"Ada"}),
        (_c("company.size_range", "in", ["51-200"]), {"Ada", "Bob"}),
        (_c("company.employee_count", "gte", 1000), {"Cy"}),
        (_c("company.name", "is_empty"), {"Dee"}),
        (_c("company.country", "eq", "de"), {"Cy"}),
        (_c("contact.country", "is_empty"), {"Dee", "Eve"}),
        (_c("contact.seniority", "in", ["vp", "head"]), {"Ada", "Cy"}),
        (_c("contact.source", "eq", "csv_import"), {"Bob", "Cy"}),
        (_c("contact.lifecycle_status", "neq", "new"), {"Ada", "Cy", "Eve"}),
        (_c("contact.icp_band", "eq", "A"), {"Ada", "Eve"}),
        (_c("contact.owner", "eq", str(seed["owner_id"])), {"Ada"}),
        (_c("contact.owner", "is_empty"), {"Bob", "Cy", "Dee", "Eve"}),
    ]
    for condition, expected in cases:
        assert await _names(client, _and(condition)) == expected, condition


async def test_nested_and_empty_groups(client: AsyncClient, db: AsyncSession) -> None:
    await _seed(client, db)
    saas = _c("company.industry", "eq", "SaaS")
    assert await _names(client, _and(saas, _or(_c("contact.icp_score", "gte", 80), _c("contact.verification_status", "eq", "invalid")))) == {"Ada", "Bob"}
    assert await _names(client, _and(saas, _or(_c("contact.icp_score", "gte", 90), _c("contact.seniority", "eq", "head")))) == set()
    assert await _names(client, _or(_and(saas, _c("contact.icp_score", "gte", 80)), _c("contact.country", "eq", "DE"))) == {"Ada", "Cy"}
    assert await _names(client, _and()) == ALL  # no rules = every visible contact
    assert await _names(client, _and(saas, _or())) == {"Ada", "Bob"}  # an empty group adds nothing
    assert await _names(client, _or(_c("company.industry", "eq", "Retail"), _and())) == {"Cy"}  # ...and never widens an OR
    assert await _names(client, _and(_or(_and(_or(saas))))) == {"Ada", "Bob"}


async def test_rule_validation_rejects_unsafe_input(client: AsyncClient) -> None:
    await register_user(client)
    bad_rules = [
        _and(_c("contact.password_hash", "eq", "x")),
        _and(_c("contact.icp_score", "contains", "7")),
        _and(_c("contact.verification_status", "eq", "great")),
        _and(_c("company.industry", "in", [])),
        _and(_c("contact.icp_score", "gte", "lots")),
        _and(_c("contact.created_at", "after", "last tuesday")),
        _and(_c("contact.owner", "eq", "not-a-uuid")),
        _and({"field": "contact.email", "operator": "eq", "value": "a", "sql": "1=1"}),
        {"op": "xor", "conditions": []},
        _and(_and(_and(_and(_and(_c("contact.email", "is_empty")))))),
        _and(*[_c("contact.email", "is_empty")] * 51),
        "DROP TABLE contacts",
    ]
    for rules in bad_rules:
        response = await client.post("/api/v1/segments/preview", json={"rules": rules})
        assert response.status_code == 422, (rules, response.text)
        assert response.json()["errors"]
    created = await client.post("/api/v1/segments", json={"name": "Bad", "rules": bad_rules[0]})
    assert created.status_code == 422
    assert "rules.conditions[0].field" in created.json()["errors"]


def test_summary_reads_like_a_sentence() -> None:
    group = parse_rules(_and(
        _c("company.industry", "eq", "SaaS"),
        _c("company.employee_count", "gte", 50),
        _c("contact.verification_status", "eq", "valid"),
        _or(_c("contact.icp_score", "gte", 70), _c("contact.seniority", "in", ["vp", "c_level"])),
    ))
    assert summarize(group) == (
        'Industry is "SaaS", Employees is at least 50, Email verification is Valid and '
        "(ICP score is at least 70 or Seniority is any of VP, C-level)"
    )
    assert summarize(parse_rules(_and())) == "All contacts"
    assert summarize(parse_rules(_and(_c("contact.last_activity_at", "after", "-30d")))) == "Last activity is after 30 days ago"


# ─── Saved segments, explain, live membership ───────────────────────────────


async def test_saved_segment_preview_explain_and_live_membership(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    rules = _and(_c("company.industry", "eq", "SaaS"), _c("contact.icp_score", "gte", 70))
    created = await client.post("/api/v1/segments", json={"name": "SaaS fit", "rules": rules})
    assert created.status_code == 201, created.text
    segment = created.json()["data"]
    assert segment["last_count"] == 1 and segment["version"] == 1
    assert segment["summary"] == 'Industry is "SaaS" and ICP score is at least 70'

    explain = (await client.get(f"/api/v1/segments/{segment['id']}/explain/{seed['ids']['Bob']}")).json()["data"]
    assert explain["matches"] is False
    first, second = explain["result"]["children"]
    assert first["matched"] is True and first["actual"] == "SaaS"
    assert second["matched"] is False and second["actual"] == 40
    assert (await client.get(f"/api/v1/segments/{segment['id']}/explain/{seed['ids']['Ada']}")).json()["data"]["matches"] is True
    # Archived / deleted contacts are not part of any audience.
    assert (await client.get(f"/api/v1/segments/{segment['id']}/explain/{seed['ids']['Arch']}")).status_code == 404

    # Change CRM data: Bob's score goes up, the segment follows with no manual step (SEG-07).
    await client.patch(f"/api/v1/contacts/{seed['ids']['Bob']}", json={"job_title": "Lead Engineer"})
    await db.execute(text("UPDATE contacts SET icp_score = 75 WHERE id = :id"), {"id": seed["ids"]["Bob"]})
    await db.commit()
    preview = (await client.post(f"/api/v1/segments/{segment['id']}/preview")).json()["data"]
    assert {c["first_name"] for c in preview["contacts"]} == {"Ada", "Bob"} and preview["count"] == 2
    assert (await client.get(f"/api/v1/segments/{segment['id']}")).json()["data"]["last_count"] == 2

    matches = (await client.get(f"/api/v1/contacts/{seed['ids']['Bob']}/segments")).json()["data"]
    assert [m["name"] for m in matches] == ["SaaS fit"]

    updated = await client.patch(f"/api/v1/segments/{segment['id']}", json={"rules": _and(_c("contact.country", "eq", "DE"))})
    assert updated.json()["data"]["version"] == 2 and updated.json()["data"]["last_count"] == 1
    renamed = await client.patch(f"/api/v1/segments/{segment['id']}", json={"name": "Germany"})
    assert renamed.json()["data"]["version"] == 2
    assert (await client.post("/api/v1/segments", json={"name": "germany"})).status_code == 409
    assert (await client.delete(f"/api/v1/segments/{segment['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/segments/{segment['id']}")).status_code == 404


async def test_segment_fields_catalog(client: AsyncClient) -> None:
    await register_user(client)
    fields = {f["key"]: f for f in (await client.get("/api/v1/segments/fields")).json()["data"]}
    assert {"contact.email", "company.industry", "contact.icp_score", "contact.tags", "membership.list"} <= set(fields)
    assert [o["key"] for o in fields["contact.icp_score"]["operators"]] == ["eq", "neq", "gte", "lte", "is_empty", "is_not_empty"]
    assert {"value": "unverified", "label": "Not verified"} in fields["contact.verification_status"]["choices"]


# ─── Lists ──────────────────────────────────────────────────────────────────


async def test_list_add_remove_and_timeline(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    ids = seed["ids"]
    created = await client.post("/api/v1/lists", json={"name": "Q1 webinar", "description": " invited "})
    assert created.status_code == 201
    lst = created.json()["data"]
    assert lst["member_count"] == 0 and lst["description"] == "invited"
    assert (await client.post("/api/v1/lists", json={"name": "q1 WEBINAR"})).status_code == 409

    added = await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={
        "contact_ids": [ids["Ada"], ids["Bob"], ids["Ada"], ids["Arch"], ids["Del"], str(uuid.uuid4())],
    })
    assert added.status_code == 200, added.text
    assert added.json()["data"] == {"added": 2, "already_members": 0, "skipped": 3}
    again = (await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [ids["Ada"]]})).json()["data"]
    assert again == {"added": 0, "already_members": 1, "skipped": 0}

    members = (await client.get("/api/v1/contacts", params={"list_id": lst["id"]})).json()
    assert {c["first_name"] for c in members["data"]} == {"Ada", "Bob"}
    assert (await client.get(f"/api/v1/lists/{lst['id']}")).json()["data"]["member_count"] == 2
    assert await _names(client, _and(_c("membership.list", "in", [lst["id"]]))) == {"Ada", "Bob"}
    assert await _names(client, _and(_c("membership.list", "not_in", [lst["id"]]))) == {"Cy", "Dee", "Eve"}

    timeline = (await client.get(f"/api/v1/contacts/{ids['Ada']}/activities")).json()["data"]
    assert [a["activity_type"] for a in timeline].count("list_member_added") == 1
    on_contact = (await client.get(f"/api/v1/contacts/{ids['Ada']}/lists")).json()["data"]
    assert [m["list_name"] for m in on_contact] == ["Q1 webinar"] and on_contact[0]["source"] == "manual"

    assert (await client.delete(f"/api/v1/lists/{lst['id']}/contacts/{ids['Ada']}")).status_code == 204
    assert (await client.delete(f"/api/v1/lists/{lst['id']}/contacts/{ids['Ada']}")).status_code == 404
    timeline = (await client.get(f"/api/v1/contacts/{ids['Ada']}/activities")).json()["data"]
    assert timeline[0]["activity_type"] == "list_member_removed"

    archived = await client.patch(f"/api/v1/lists/{lst['id']}", json={"archived": True, "name": "Q1 (done)"})
    assert archived.json()["data"]["archived_at"] is not None
    assert (await client.get("/api/v1/lists")).json()["meta"]["total"] == 0
    assert (await client.get("/api/v1/lists", params={"include_archived": True})).json()["meta"]["total"] == 1
    assert (await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [ids["Cy"]]})).status_code == 400
    assert (await client.delete(f"/api/v1/lists/{lst['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/lists/{lst['id']}")).status_code == 404

    bad = await client.post("/api/v1/lists/" + str(uuid.uuid4()) + "/contacts", json={"contact_ids": [ids["Cy"]], "segment_id": str(uuid.uuid4())})
    assert bad.status_code == 422


async def test_bulk_add_from_segment_is_a_job(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    segment = (await client.post("/api/v1/segments", json={"name": "Valid", "rules": _and(_c("contact.verification_status", "eq", "valid"))})).json()["data"]
    lst = (await client.post("/api/v1/lists", json={"name": "Valid people"})).json()["data"]
    await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [seed["ids"]["Ada"]]})

    response = await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"segment_id": segment["id"], "idempotency_key": "k1"})
    assert response.status_code == 202, response.text
    job = response.json()["data"]
    status = (await client.get(f"/api/v1/crm-jobs/{job['id']}")).json()["data"]
    assert status["status"] == "completed"
    assert status["result"]["matched"] == 2 and status["result"]["added"] == 1 and status["result"]["already_members"] == 1
    # Same idempotency key: same job, nothing added twice.
    again = await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"segment_id": segment["id"], "idempotency_key": "k1"})
    assert again.json()["data"]["id"] == job["id"]
    rows = list(await db.scalars(select(ContactListMembership).where(ContactListMembership.list_id == uuid.UUID(lst["id"]))))
    assert sorted(r.source for r in rows) == ["manual", "segment"]
    assert (await client.get(f"/api/v1/lists/{lst['id']}")).json()["data"]["member_count"] == 2


async def test_merge_moves_list_memberships_and_undo_restores_them(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    ada, bob = seed["ids"]["Ada"], seed["ids"]["Bob"]
    one = (await client.post("/api/v1/lists", json={"name": "One"})).json()["data"]
    two = (await client.post("/api/v1/lists", json={"name": "Two"})).json()["data"]
    await client.post(f"/api/v1/lists/{one['id']}/contacts", json={"contact_ids": [ada, bob]})
    await client.post(f"/api/v1/lists/{two['id']}/contacts", json={"contact_ids": [bob]})

    merged = await client.post(f"/api/v1/contacts/{ada}/merge", json={"merge_ids": [bob]})
    assert merged.status_code == 200, merged.text
    assert {m["list_name"] for m in (await client.get(f"/api/v1/contacts/{ada}/lists")).json()["data"]} == {"One", "Two"}
    assert (await client.get(f"/api/v1/lists/{one['id']}")).json()["data"]["member_count"] == 1

    merge_id = merged.json()["data"][0]["id"]
    assert (await client.post(f"/api/v1/contact-merges/{merge_id}/revert")).status_code == 200
    assert {m["list_name"] for m in (await client.get(f"/api/v1/contacts/{ada}/lists")).json()["data"]} == {"One"}
    assert {m["list_name"] for m in (await client.get(f"/api/v1/contacts/{bob}/lists")).json()["data"]} == {"One", "Two"}


# ─── Permissions and tenants (SEG-10) ──────────────────────────────────────


async def test_roles_on_lists_and_segments(client: AsyncClient, db: AsyncSession) -> None:
    owner = await register_user(client)
    org_id = owner["data"]["organization_id"]
    lst = (await client.post("/api/v1/lists", json={"name": "Shared"})).json()["data"]
    seg = (await client.post("/api/v1/segments", json={"name": "Everyone"})).json()["data"]

    viewer = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="viewer")
    try:
        assert (await viewer.get("/api/v1/lists")).status_code == 200
        assert (await viewer.get(f"/api/v1/segments/{seg['id']}")).status_code == 200
        assert (await viewer.post(f"/api/v1/segments/{seg['id']}/preview")).status_code == 200
        assert (await viewer.post("/api/v1/lists", json={"name": "Mine"})).status_code == 403
        assert (await viewer.post("/api/v1/segments", json={"name": "Mine"})).status_code == 403
        assert (await viewer.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [str(uuid.uuid4())]})).status_code == 403
        assert (await viewer.delete(f"/api/v1/segments/{seg['id']}")).status_code == 403
    finally:
        await viewer.aclose()
    sales = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="sales")
    try:
        assert (await sales.post("/api/v1/lists", json={"name": "Sales list"})).status_code == 201
        assert (await sales.patch(f"/api/v1/segments/{seg['id']}", json={"name": "All"})).status_code == 200
    finally:
        await sales.aclose()


async def test_segment_evaluation_needs_contacts_read(client: AsyncClient, db: AsyncSession) -> None:
    """A custom role with segments.read but not contacts.read sees no contacts (SEG-10)."""
    seed = await _seed(client, db)
    viewer = await _invite_and_accept(client, db, owner_organization_id=str(seed["org"]), role_name="viewer")
    try:
        await db.execute(text(
            "DELETE FROM role_permissions WHERE role_id = (SELECT id FROM roles WHERE organization_id = :org AND name = 'viewer') "
            "AND permission_id = (SELECT id FROM permissions WHERE resource = 'contacts' AND action = 'read')"
        ), {"org": seed["org"]})
        await db.commit()
        preview = (await viewer.post("/api/v1/segments/preview", json={"rules": _and()})).json()["data"]
        assert preview["count"] == 0 and preview["contacts"] == []
    finally:
        await viewer.aclose()


async def test_other_organization_never_sees_audiences(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    lst = (await client.post("/api/v1/lists", json={"name": "Private"})).json()["data"]
    seg = (await client.post("/api/v1/segments", json={"name": "All mine"})).json()["data"]

    other = AsyncClient(transport=client._transport, base_url="http://test")
    try:
        await register_user(other)
        theirs = (await other.post("/api/v1/contacts", json={"first_name": "T", "email": "t@acme.com"})).json()["data"]
        everyone = (await other.post("/api/v1/segments/preview", json={"rules": _and(_c("company.industry", "is_empty"))})).json()["data"]
        assert [c["id"] for c in everyone["contacts"]] == [theirs["id"]]
        assert (await other.post("/api/v1/segments/preview", json={"rules": _and()})).json()["data"]["count"] == 1
        assert (await other.get(f"/api/v1/lists/{lst['id']}")).status_code == 404
        assert (await other.get(f"/api/v1/segments/{seg['id']}")).status_code == 404
        assert (await other.post(f"/api/v1/segments/{seg['id']}/preview")).status_code == 404
        assert (await other.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [theirs["id"]]})).status_code == 404
        assert (await other.get(f"/api/v1/contacts/{seed['ids']['Ada']}/lists")).status_code == 404
        assert (await other.get(f"/api/v1/contacts/{seed['ids']['Ada']}/segments")).status_code == 404
        probe = await other.post("/api/v1/segments/preview", json={"rules": _and(_c("membership.list", "in", [lst["id"]]))})
        assert probe.status_code == 422
        own_seg = (await other.post("/api/v1/segments", json={"name": "x"})).json()["data"]
        assert (await other.get(f"/api/v1/segments/{own_seg['id']}/explain/{seed['ids']['Ada']}")).status_code == 404
        own_list = (await other.post("/api/v1/lists", json={"name": "x"})).json()["data"]
        added = (await other.post(f"/api/v1/lists/{own_list['id']}/contacts", json={"contact_ids": [seed["ids"]["Ada"]]})).json()["data"]
        assert added == {"added": 0, "already_members": 0, "skipped": 1}
    finally:
        await other.aclose()
    # The owner's own audience never includes the other org's contact.
    assert await _names(client, _and()) == ALL


# ─── Scale: 100,000 contacts ────────────────────────────────────────────────


async def test_preview_on_100k_contacts_is_fast_and_capped(client: AsyncClient, db: AsyncSession, monkeypatch) -> None:
    owner = await register_user(client)
    org = owner["data"]["organization_id"]
    await db.execute(text("""
        INSERT INTO companies (id, organization_id, name, industry, employee_count, currency, status, created_at, updated_at)
        SELECT gen_random_uuid(), :org, 'Co ' || g, CASE WHEN g % 3 = 0 THEN 'SaaS' ELSE 'Retail' END, g * 10, 'USD', 'prospect', now(), now()
        FROM generate_series(1, 200) g
    """), {"org": org})
    await db.execute(text("""
        INSERT INTO contacts (id, organization_id, first_name, email, email_normalized, company_id, icp_score,
                              email_verification_status, lifecycle_status, status, created_at, updated_at)
        SELECT gen_random_uuid(), :org, 'P' || g, 'p' || g || '@x' || (g % 50) || '.com', 'p' || g || '@x' || (g % 50) || '.com',
               (SELECT id FROM companies WHERE organization_id = :org ORDER BY name OFFSET (g % 200) LIMIT 1),
               (g % 100), CASE WHEN g % 4 = 0 THEN 'valid' ELSE 'risky' END, 'new', 'active', now() - (g || ' minutes')::interval, now()
        FROM generate_series(1, 100000) g
    """), {"org": org})
    await db.commit()
    await db.execute(text("ANALYZE contacts"))
    await db.execute(text("ANALYZE companies"))
    await db.commit()

    rules = _and(
        _c("company.industry", "eq", "SaaS"),
        _c("company.employee_count", "gte", 50),
        _c("contact.verification_status", "eq", "valid"),
        _c("contact.icp_score", "gte", 70),
    )
    timings = []
    for _ in range(7):
        started = time.perf_counter()
        response = await client.post("/api/v1/segments/preview", json={"rules": rules, "page_size": 25})
        timings.append(time.perf_counter() - started)
        assert response.status_code == 200
    data = response.json()["data"]
    assert data["count"] > 0 and len(data["contacts"]) == 25 and not data["capped"]
    timings.sort()
    p95 = timings[int(len(timings) * 0.95) - 1]
    print(f"segment preview p95 {p95 * 1000:.0f} ms")
    assert p95 < 1.0, timings

    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "segment_max_rows", 1000)
    capped = (await client.post("/api/v1/segments/preview", json={"rules": _and()})).json()["data"]
    assert capped["capped"] is True and capped["count"] == 1000 and capped["cap"] == 1000


# ─── Audience contract (input to Phase 6) ──────────────────────────────────


async def test_audience_stream_pages_by_cursor(client: AsyncClient, db: AsyncSession) -> None:
    from app.exceptions.errors import NotFoundError
    from app.services.segments.audience import AudienceRef, audience_count, audience_page, contains

    seed = await _seed(client, db)
    org = seed["org"]
    seg = (await client.post("/api/v1/segments", json={"name": "Has email", "rules": _and(_c("contact.email", "is_not_empty"))})).json()["data"]
    ref = AudienceRef("segment", uuid.UUID(seg["id"]))

    seen: list[uuid.UUID] = []
    cursor = None
    while True:
        page = await audience_page(db, org, ref, after=cursor, limit=2)
        assert page.segment_version == 1 and len(page.contact_ids) <= 2
        seen.extend(page.contact_ids)
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    expected = {uuid.UUID(seed["ids"][n]) for n in ALL}
    assert set(seen) == expected and len(seen) == len(expected) == await audience_count(db, org, ref)
    assert seen == sorted(seen)
    assert not await contains(db, org, ref, uuid.UUID(seed["ids"]["Arch"]))

    lst = (await client.post("/api/v1/lists", json={"name": "Stream"})).json()["data"]
    await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [seed["ids"]["Cy"], seed["ids"]["Dee"]]})
    list_ref = AudienceRef("list", uuid.UUID(lst["id"]))
    page = await audience_page(db, org, list_ref)
    assert set(page.contact_ids) == {uuid.UUID(seed["ids"]["Cy"]), uuid.UUID(seed["ids"]["Dee"])} and page.next_cursor is None
    # Archiving a member takes it out of the audience; the membership stays.
    await client.delete(f"/api/v1/contacts/{seed['ids']['Dee']}")
    assert await audience_count(db, org, list_ref) == 1

    with pytest.raises(NotFoundError):
        await audience_page(db, uuid.uuid4(), ref)


async def test_deleted_list_no_longer_matches_saved_segment(client: AsyncClient, db: AsyncSession) -> None:
    seed = await _seed(client, db)
    ids = seed["ids"]
    lst = (await client.post("/api/v1/lists", json={"name": "Short-lived"})).json()["data"]
    await client.post(f"/api/v1/lists/{lst['id']}/contacts", json={"contact_ids": [ids["Ada"], ids["Bob"]]})
    segment = (await client.post("/api/v1/segments", json={
        "name": "In short-lived", "rules": _and(_c("membership.list", "in", [lst["id"]]))})).json()["data"]

    async def members() -> set[str]:
        response = await client.post(f"/api/v1/segments/{segment['id']}/preview", json={})
        assert response.status_code == 200, response.text
        return {c["first_name"] for c in response.json()["data"]["contacts"]}

    assert await members() == {"Ada", "Bob"}
    await client.patch(f"/api/v1/lists/{lst['id']}", json={"archived": True})
    assert await members() == {"Ada", "Bob"}  # archived lists still count
    assert (await client.delete(f"/api/v1/lists/{lst['id']}")).status_code == 204
    assert await members() == set()
