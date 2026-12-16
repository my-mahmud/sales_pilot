"""CRM Phase 1 — shared ingestion pipeline, CSV import, single entry, and
scheduled Google Sheet lead sources."""

import io
import json
import uuid
from datetime import datetime, timezone

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.acquisition import ImportJob, ImportRow, LeadSource
from app.models.crm.models import Contact, Lead
from app.services.crm import lead_source_service as lead_source_module
from app.services.crm.google_sheets import SheetRef, SheetSourceError, fetch_sheet_csv, parse_sheet_url
from app.services.crm.lead_source_service import LeadSourceService
from app.services.crm.normalization import (
    is_valid_email,
    normalize_company_size,
    normalize_domain,
    normalize_email,
    normalize_phone,
)
from app.services.crm.schedule import next_daily_run
from app.tests.conftest import register_user, unique_email

SHEET_URL = "https://docs.google.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789/edit#gid=42"


# ─── Pure helpers ────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  Ada@Example.COM ", "ada@example.com"),
        ("<ada@example.com>", "ada@example.com"),
        ("mailto:Ada@example.com", "ada@example.com"),
        ("", None),
        (None, None),
    ],
)
def test_normalize_email(raw, expected) -> None:
    assert normalize_email(raw) == expected


def test_is_valid_email() -> None:
    assert is_valid_email("ada@example.com")
    assert not is_valid_email("not-an-email")
    assert not is_valid_email("ada@")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("+44 20 7946 0958", "+442079460958"),
        ("0044 20 7946 0958", "+442079460958"),
        ("(555) 123-4567", "5551234567"),
        ("12", None),
    ],
)
def test_normalize_phone(raw, expected) -> None:
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1-10", "2-10"),
        ("11-50", "11-50"),
        ("201-500", "201-1000"),
        ("501-1000", "201-1000"),
        ("1,001-5,000", "1001-5000"),
        ("5001-10000", "5000+"),
        ("10,000+", "5000+"),
        ("5000+", "5000+"),
        ("1", "1"),
        ("250 employees", "201-1000"),
        ("about a dozen", None),
        ("0", None),
        ("", None),
    ],
)
def test_normalize_company_size(raw, expected) -> None:
    assert normalize_company_size(raw) == expected


def test_normalize_domain() -> None:
    assert normalize_domain("https://www.Acme.com/about") == "acme.com"
    assert normalize_domain("acme.io") == "acme.io"
    assert normalize_domain("localhost") is None


def test_next_daily_run_same_day_and_next_day() -> None:
    after = datetime(2026, 12, 16, 2, 0, tzinfo=timezone.utc)  # 08:00 in Dhaka (UTC+6)
    assert next_daily_run("09:00", "Asia/Dhaka", after=after) == datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)
    after_slot = datetime(2026, 12, 16, 3, 0, tzinfo=timezone.utc)  # exactly 09:00 local -> tomorrow
    assert next_daily_run("09:00", "Asia/Dhaka", after=after_slot) == datetime(2026, 12, 17, 3, 0, tzinfo=timezone.utc)


def test_next_daily_run_keeps_local_time_across_dst() -> None:
    # US DST starts 8 Mar 2026: 09:00 New York is 14:00 UTC before, 13:00 UTC after.
    before = next_daily_run("09:00", "America/New_York", after=datetime(2026, 3, 7, 15, 0, tzinfo=timezone.utc))
    assert before == datetime(2026, 3, 8, 13, 0, tzinfo=timezone.utc)


def test_parse_sheet_url_variants() -> None:
    ref = parse_sheet_url(SHEET_URL)
    assert ref.gid == "42"
    assert ref.export_url.endswith("/export?format=csv&gid=42")

    published = parse_sheet_url("https://docs.google.com/spreadsheets/d/e/2PACX-1vQabcdefghijklmnopqrst/pubhtml")
    assert published.spreadsheet_id.startswith("e/")
    assert published.export_url.endswith("/pub?output=csv")


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example.com/spreadsheets/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit",
        "http://169.254.169.254/latest/meta-data",
        "https://docs.google.com/document/d/1AbCdEfGhIjKlMnOpQrStUvWxYz/edit",
    ],
)
def test_parse_sheet_url_rejects_other_hosts_and_paths(url) -> None:
    with pytest.raises(SheetSourceError):
        parse_sheet_url(url)


@pytest.mark.asyncio
async def test_fetch_sheet_csv_maps_errors() -> None:
    ref = SheetRef(spreadsheet_id="1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", gid=None)

    def ok(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "docs.google.com"
        return httpx.Response(200, content=b"Email\na@example.com\n", headers={"content-type": "text/csv"})

    assert await fetch_sheet_csv(ref, transport=httpx.MockTransport(ok)) == b"Email\na@example.com\n"

    def private(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>Sign in</html>", headers={"content-type": "text/html"})

    with pytest.raises(SheetSourceError) as not_shared:
        await fetch_sheet_csv(ref, transport=httpx.MockTransport(private))
    assert not_shared.value.meta["code"] == "not_shared"

    with pytest.raises(SheetSourceError) as missing:
        await fetch_sheet_csv(ref, transport=httpx.MockTransport(lambda r: httpx.Response(404)))
    assert missing.value.meta["code"] == "not_found"


# ─── Single entry ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_single_entry_links_contact_and_rejects_duplicate_email(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    email = unique_email("single")
    first = await client.post("/api/v1/leads", json={"first_name": "Ada", "email": email.upper()})
    assert first.status_code == 201, first.text
    lead_id = uuid.UUID(first.json()["data"]["id"])

    lead = await db.scalar(select(Lead).where(Lead.id == lead_id))
    assert lead.email == email  # normalized
    assert lead.status == "new"
    contact = await db.scalar(select(Contact).where(Contact.id == lead.contact_id))
    assert contact is not None and contact.email_normalized == email

    duplicate = await client.post("/api/v1/leads", json={"first_name": "Again", "email": f"  {email} "})
    assert duplicate.status_code == 409, duplicate.text
    assert duplicate.json()["meta"]["existing_lead_id"] == str(lead_id)


# ─── CSV import through the shared pipeline ──────────────────────────────────

@pytest.mark.asyncio
async def test_csv_import_requires_email_and_skips_in_file_duplicates(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    csv_text = (
        "Name,Email\n"
        "Grace Hopper,grace@example.com\n"
        "No Email,\n"
        "Bad Email,not-an-email\n"
        "Grace Again,GRACE@example.com\n"
    )
    response = await client.post(
        "/api/v1/leads/import",
        data={"mode": "commit", "mapping": json.dumps({"Name": "full_name", "Email": "email"})},
        files={"file": ("leads.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["successful_count"] == 1
    assert result["duplicate_count"] == 1
    assert result["failed_count"] == 2
    reasons = {row["row_number"]: row["errors"] for row in result["failed_rows"]}
    assert reasons[3] == ["Email is required."]
    assert "not a valid email" in reasons[4][0]

    job = await db.scalar(select(ImportJob).where(ImportJob.job_type == "csv_import"))
    assert job is not None and job.status == "completed"
    assert (job.created_count, job.skipped_count, job.failed_count) == (1, 1, 2)
    assert await db.scalar(select(func.count(ImportRow.id)).where(ImportRow.import_job_id == job.id)) == 4


@pytest.mark.asyncio
async def test_csv_import_normalizes_company_size_and_email(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    csv_text = (
        "Name,Email,Company Size\n"
        "Ada Lovelace,mailto:Ada@Example.com,1-10\n"
        "Alan Turing,alan@example.com,201-500\n"
        "Grace Hopper,grace@example.com,501-1000\n"
        "Linus Pauling,linus@example.com,about a dozen\n"
    )
    response = await client.post(
        "/api/v1/leads/import",
        data={"mode": "commit", "mapping": json.dumps(
            {"Name": "full_name", "Email": "email", "Company Size": "company_size"})},
        files={"file": ("leads.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert (result["successful_count"], result["failed_count"]) == (4, 0)

    sizes = dict((await db.execute(select(Lead.email, Lead.company_size))).all())
    assert sizes == {
        "ada@example.com": "2-10",
        "alan@example.com": "201-1000",
        "grace@example.com": "201-1000",
        "linus@example.com": None,
    }
    warning_row = await db.scalar(select(ImportRow).where(ImportRow.email == "linus@example.com"))
    assert warning_row.outcome == "created"
    assert "wasn't recognised" in warning_row.reasons[0]


# ─── Google Sheet lead sources ───────────────────────────────────────────────

def _fake_sheet(csv_text: str):
    async def _fetch(ref, **_kwargs) -> bytes:
        return csv_text.encode()
    return _fetch


async def _create_source(client: AsyncClient, **overrides) -> dict:
    payload = {
        "name": "Daily prospects",
        "sheet_url": SHEET_URL,
        "column_mapping": {"Name": "full_name", "Email": "email", "Company": "company_name"},
        "schedule_time": "09:00",
        "timezone": "Asia/Dhaka",
        **overrides,
    }
    response = await client.post("/api/v1/lead-sources", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_create_lead_source_validates_input(client: AsyncClient) -> None:
    await register_user(client)
    bad_url = await client.post("/api/v1/lead-sources", json={"name": "x", "sheet_url": "https://example.com/x"})
    assert bad_url.status_code == 422

    no_email = await client.post(
        "/api/v1/lead-sources",
        json={"name": "x", "sheet_url": SHEET_URL, "column_mapping": {"Name": "full_name"}},
    )
    # App-level ValidationError is 400 in this codebase (pydantic body errors are 422).
    assert no_email.status_code == 400
    assert "column_mapping" in no_email.json()["errors"]

    bad_time = await client.post(
        "/api/v1/lead-sources", json={"name": "x", "sheet_url": SHEET_URL, "schedule_time": "25:00"}
    )
    assert bad_time.status_code == 400
    assert "schedule_time" in bad_time.json()["errors"]

    source = await _create_source(client)
    assert source["next_run_at"] is not None
    assert source["is_active"] is True


@pytest.mark.asyncio
async def test_run_now_ingests_new_rows_and_skips_duplicates(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register_user(client)
    existing_email = unique_email("existing")
    await client.post("/api/v1/leads", json={"first_name": "Old", "email": existing_email})

    sheet = (
        "Name,Email,Company\n"
        f"Ada Lovelace,ada@example.com,Engines\n"
        f"Old Lead,{existing_email.upper()},Somewhere\n"
        "Missing Email,,Nowhere\n"
        "Ada Twice,ADA@example.com,Engines\n"
    )
    monkeypatch.setattr(lead_source_module, "fetch_sheet_csv", _fake_sheet(sheet))
    dispatched: list[uuid.UUID] = []
    monkeypatch.setattr("app.api.v1.lead_sources._dispatch_sync", dispatched.append)

    source = await _create_source(client)
    run = await client.post(f"/api/v1/lead-sources/{source['id']}/run")
    assert run.status_code == 202, run.text
    assert run.json()["data"]["status"] == "queued"
    assert len(dispatched) == 1

    job = await LeadSourceService(db).sync(dispatched[0])
    assert job.status == "completed", job.error_message
    assert (job.total_rows, job.created_count, job.skipped_count, job.failed_count) == (4, 1, 2, 1)

    ada = await db.scalar(select(Lead).where(Lead.email == "ada@example.com"))
    assert ada.status == "new" and ada.source == "google_sheet"
    assert ada.contact_id is not None

    rows = await client.get(f"/api/v1/imports/{job.id}/rows", params={"outcome": "skipped_duplicate"})
    assert rows.status_code == 200
    assert [r["row_number"] for r in rows.json()["data"]] == [3, 5]

    refreshed = await client.get(f"/api/v1/lead-sources/{source['id']}")
    assert refreshed.json()["data"]["last_status"] == "completed"

    # Re-reading the same sheet the next day creates nothing new.
    second = await LeadSourceService(db).queue_run(
        await db.get(LeadSource, uuid.UUID(source["id"])), trigger="schedule", actor_id=None
    )
    await db.commit()
    second = await LeadSourceService(db).sync(second.id)
    assert (second.created_count, second.skipped_count) == (0, 3)


@pytest.mark.asyncio
async def test_sync_failure_is_recorded_on_job_and_source(
    client: AsyncClient, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await register_user(client)

    async def _private(ref, **_kwargs) -> bytes:
        raise SheetSourceError("The sheet isn't shared publicly.", meta={"code": "not_shared"})

    monkeypatch.setattr(lead_source_module, "fetch_sheet_csv", _private)
    monkeypatch.setattr("app.api.v1.lead_sources._dispatch_sync", lambda _job_id: None)
    source = await _create_source(client)
    run = await client.post(f"/api/v1/lead-sources/{source['id']}/run")
    job = await LeadSourceService(db).sync(uuid.UUID(run.json()["data"]["id"]))

    assert job.status == "failed" and job.error_code == "not_shared"
    stored = await db.get(LeadSource, uuid.UUID(source["id"]))
    await db.refresh(stored)
    assert stored.last_status == "failed" and stored.consecutive_failures == 1

    # A redelivered task for a finished job does nothing.
    again = await LeadSourceService(db).sync(job.id)
    assert again.status == "failed"


@pytest.mark.asyncio
async def test_dispatcher_claims_due_sources_and_advances_schedule(client: AsyncClient, db: AsyncSession) -> None:
    from app.workers.lead_source_tasks import claim_due_sources

    await register_user(client)
    due = await _create_source(client, name="due")
    later = await _create_source(client, name="later")
    paused = await _create_source(client, name="paused", is_active=False)

    now = datetime.now(timezone.utc)
    due_row = await db.get(LeadSource, uuid.UUID(due["id"]))
    due_row.next_run_at = now.replace(year=now.year - 1)
    await db.commit()

    job_ids = await claim_due_sources(db, now=now)
    assert len(job_ids) == 1
    job = await db.get(ImportJob, job_ids[0])
    assert str(job.lead_source_id) == due["id"] and job.trigger == "schedule" and job.status == "queued"

    await db.refresh(due_row)
    assert due_row.next_run_at > now
    assert paused["next_run_at"] is None
    assert later["id"] not in {str(job.lead_source_id)}


@pytest.mark.asyncio
async def test_lead_sources_are_tenant_isolated(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    source = await _create_source(client)

    other = AsyncClient(transport=client._transport, base_url="http://test")
    await register_user(other)
    assert (await other.get(f"/api/v1/lead-sources/{source['id']}")).status_code == 404
    assert (await other.get("/api/v1/lead-sources")).json()["data"] == []
    await other.aclose()
