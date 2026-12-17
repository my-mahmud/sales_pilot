"""CRM Phase 1 — background CSV import (ACQ-09/10): queue returns 202, the
worker imports in chunks, a crashed import resumes from its last committed
chunk without recording any row twice, failed imports retry, two concurrent
imports never create duplicate leads (DQ-06), and the problem-rows CSV."""

import asyncio
import io
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import ValidationError
from app.models.crm.acquisition import ImportFile, ImportJob, ImportRow
from app.models.crm.models import Contact, Lead
from app.services.crm import csv_import_service as csv_module
from app.services.crm.acquisition_service import AcquisitionService
from app.services.crm.csv_import_service import CsvImportService
from app.tests.conftest import _SessionLocal, register_user

pytestmark = pytest.mark.asyncio

MAPPING = {"Name": "full_name", "Email": "email", "Company": "company_name"}


def _csv(*rows: str) -> str:
    return "Name,Email,Company\n" + "\n".join(rows) + "\n"


async def _queue(client: AsyncClient, csv_text: str, mapping: dict | None = None):
    return await client.post(
        "/api/v1/leads/import",
        data={"mode": "queue", "mapping": json.dumps(mapping or MAPPING)},
        files={"file": ("people.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )


@pytest.fixture
def dispatched(monkeypatch) -> list[uuid.UUID]:
    sent: list[uuid.UUID] = []
    monkeypatch.setattr("app.api.v1.lead_sources._dispatch_import", sent.append)
    return sent


async def _lead_count(db: AsyncSession, org_id: uuid.UUID, domain: str) -> int:
    return await db.scalar(
        select(func.count(Lead.id)).where(Lead.organization_id == org_id, Lead.email.like(f"%@{domain}"))
    )


async def test_queue_returns_202_and_worker_imports(client: AsyncClient, db: AsyncSession, dispatched) -> None:
    await register_user(client)
    csv_text = _csv(
        "Ada Lovelace,ada@bg.example.com,Engines",
        "Grace Hopper,GRACE@bg.example.com,Navy",
        "No Email,,Nowhere",
        "Ada Again,ada@bg.example.com,Engines",
    )
    response = await _queue(client, csv_text)
    assert response.status_code == 202, response.text
    job = response.json()["data"]
    assert (job["status"], job["total_rows"], job["file_name"]) == ("queued", 4, "people.csv")
    assert dispatched == [uuid.UUID(job["id"])]
    assert await db.get(ImportFile, uuid.UUID(job["id"])) is not None

    done = await CsvImportService(db).process(dispatched[0])
    assert done.status == "completed", done.error_message
    assert (done.processed_rows, done.created_count, done.skipped_count, done.failed_count) == (4, 2, 1, 1)
    assert await db.get(ImportFile, done.id) is None  # the stored upload is gone

    ada = await db.scalar(select(Lead).where(Lead.email == "ada@bg.example.com"))
    assert ada.source == "csv_import" and ada.status == "new" and ada.contact_id is not None
    contact = await db.get(Contact, ada.contact_id)
    assert contact.import_job_id == done.id

    status = (await client.get(f"/api/v1/imports/{done.id}")).json()["data"]
    assert status["status"] == "completed" and status["processed_rows"] == 4

    problems = await client.get(f"/api/v1/imports/{done.id}/errors")
    assert problems.status_code == 200
    assert problems.headers["content-type"].startswith("text/csv")
    lines = problems.text.strip().splitlines()
    assert lines[0] == "row_number,outcome,reason,Name,Email,Company"
    assert lines[1].startswith("4,failed,Email is required.")
    assert lines[2].startswith("5,skipped_duplicate,")

    # Running the same job again does nothing.
    again = await CsvImportService(db).process(done.id)
    assert again.created_count == 2

    history = (await client.get("/api/v1/imports", params={"job_type": "csv_import"})).json()
    assert [j["id"] for j in history["data"]] == [str(done.id)]


async def test_queue_validates_mapping_before_storing(client: AsyncClient, db: AsyncSession, dispatched) -> None:
    await register_user(client)
    no_email = await _queue(client, _csv("Ada,ada@bg.example.com,X"), {"Name": "full_name"})
    assert no_email.status_code == 400
    assert "mapping" in no_email.json()["errors"]
    unknown = await _queue(client, _csv("Ada,ada@bg.example.com,X"), {**MAPPING, "Phone": "phone"})
    assert unknown.status_code == 400
    assert dispatched == []
    assert await db.scalar(select(func.count(ImportJob.id))) == 0


async def test_crashed_import_resumes_from_last_chunk(
    client: AsyncClient, db: AsyncSession, dispatched, monkeypatch
) -> None:
    body = await register_user(client)
    org_id = uuid.UUID(body["data"]["organization_id"])
    monkeypatch.setattr(csv_module, "CHUNK_SIZE", 2)
    await _queue(client, _csv(*[f"Person {i},p{i}@crash.example.com,Co" for i in range(5)]))
    job_id = dispatched[0]

    real_ingest = AcquisitionService.ingest
    calls = {"n": 0}

    async def dies_on_second_chunk(self, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("worker killed")
        return await real_ingest(self, **kwargs)

    monkeypatch.setattr(AcquisitionService, "ingest", dies_on_second_chunk)
    with pytest.raises(RuntimeError):
        await CsvImportService(db).process(job_id)
    await db.rollback()

    job = await db.get(ImportJob, job_id)
    await db.refresh(job)
    assert (job.status, job.processed_rows, job.created_count) == ("processing", 2, 2)
    assert await _lead_count(db, org_id, "crash.example.com") == 2

    # A redelivery while the heartbeat is fresh leaves it alone...
    await CsvImportService(db).process(job_id)
    await db.refresh(job)
    assert job.processed_rows == 2 and job.attempt_count == 1

    # ...and once it goes stale the sweeper finds it and the next attempt resumes.
    job.heartbeat_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    await db.commit()
    assert job_id in await CsvImportService(db).resumable_job_ids()

    monkeypatch.setattr(AcquisitionService, "ingest", real_ingest)
    done = await CsvImportService(db).process(job_id)
    assert done.status == "completed"
    assert (done.processed_rows, done.created_count, done.attempt_count) == (5, 5, 2)
    assert await _lead_count(db, org_id, "crash.example.com") == 5
    rows = await db.scalar(select(func.count(ImportRow.id)).where(ImportRow.import_job_id == job_id))
    assert rows == 5


async def test_failed_import_can_be_retried(client: AsyncClient, db: AsyncSession, dispatched, monkeypatch) -> None:
    await register_user(client)
    monkeypatch.setattr(csv_module, "CHUNK_SIZE", 2)
    await _queue(client, _csv(*[f"Person {i},p{i}@retry.example.com,Co" for i in range(3)]))
    job_id = dispatched[0]

    real_ingest = AcquisitionService.ingest
    calls = {"n": 0}

    async def rejects_second_chunk(self, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise ValidationError("Something was wrong with this chunk.")
        return await real_ingest(self, **kwargs)

    monkeypatch.setattr(AcquisitionService, "ingest", rejects_second_chunk)
    failed = await CsvImportService(db).process(job_id)
    assert (failed.status, failed.processed_rows, failed.error_code) == ("failed", 2, "validation_error")
    assert await db.get(ImportFile, job_id) is not None  # kept for the retry

    monkeypatch.setattr(AcquisitionService, "ingest", real_ingest)
    retry = await client.post(f"/api/v1/imports/{job_id}/retry")
    assert retry.status_code == 202, retry.text
    assert retry.json()["data"]["status"] == "queued"
    assert dispatched == [job_id, job_id]

    done = await CsvImportService(db).process(job_id)
    assert (done.status, done.created_count, done.processed_rows) == ("completed", 3, 3)
    assert (await client.post(f"/api/v1/imports/{job_id}/retry")).status_code == 409


async def test_concurrent_imports_never_duplicate(client: AsyncClient, db: AsyncSession, dispatched) -> None:
    body = await register_user(client)
    org_id = uuid.UUID(body["data"]["organization_id"])
    shared = [f"Shared {i},s{i}@race.example.com,Co" for i in range(30)]
    await _queue(client, _csv(*shared, *[f"A {i},a{i}@race.example.com,Co" for i in range(10)]))
    await _queue(client, _csv(*reversed(shared), *[f"B {i},b{i}@race.example.com,Co" for i in range(10)]))
    first, second = dispatched

    async def run(job_id: uuid.UUID) -> ImportJob:
        async with _SessionLocal() as session:
            return await CsvImportService(session).process(job_id)

    job_a, job_b = await asyncio.gather(run(first), run(second))
    assert job_a.status == job_b.status == "completed"
    assert job_a.created_count + job_b.created_count == 50
    assert job_a.skipped_count + job_b.skipped_count == 30
    assert await _lead_count(db, org_id, "race.example.com") == 50
    duplicates = await db.scalar(
        select(func.count()).select_from(
            select(func.lower(Lead.email)).where(Lead.organization_id == org_id)
            .group_by(func.lower(Lead.email)).having(func.count() > 1).subquery()
        )
    )
    assert duplicates == 0
    contacts = await db.scalar(select(func.count(Contact.id)).where(Contact.organization_id == org_id))
    assert contacts == 50


async def test_imports_are_isolated_per_organization(client: AsyncClient, dispatched) -> None:
    await register_user(client)
    await _queue(client, _csv("Ada,ada@iso.example.com,X"))
    job_id = dispatched[0]

    other = AsyncClient(transport=client._transport, base_url="http://test")
    try:
        await register_user(other)
        assert (await other.get(f"/api/v1/imports/{job_id}")).status_code == 404
        assert (await other.get(f"/api/v1/imports/{job_id}/errors")).status_code == 404
        assert (await other.post(f"/api/v1/imports/{job_id}/retry")).status_code == 404
    finally:
        await other.aclose()
