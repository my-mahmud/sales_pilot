"""CRM Phase 4 — relationships, timeline, duplicates, merge and recovery.

Covers the phase's pass goals: B2C and B2B flows, no data loss on merge,
no duplicate events, permission and tenant isolation, concurrent merges.
"""

import asyncio
import csv
import io
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.crm.models import Activity, Contact, Lead, Note
from app.models.crm.relationships import ContactCompanyRelationship, ContactMerge
from app.models.enums import ActivityTypeEnum
from app.models.remaining_domains import AuditLog
from app.repositories.activity_repository import ActivityRepository
from app.services.crm.merge_service import resolve_fields
from app.tests.conftest import register_user
from app.tests.test_rbac import _invite_and_accept

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def eager_jobs(monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "crm_jobs_execute_eagerly", True)


async def _contact(client: AsyncClient, **body) -> dict:
    response = await client.post("/api/v1/contacts", json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _company(client: AsyncClient, name: str, domain: str | None = None) -> dict:
    response = await client.post("/api/v1/companies", json={"name": name, "domain": domain or f"{uuid.uuid4().hex[:8]}.com"})
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _timeline(client: AsyncClient, contact_id: str, **params) -> dict:
    response = await client.get(f"/api/v1/contacts/{contact_id}/activities", params=params)
    assert response.status_code == 200, response.text
    return response.json()


# ─── B2C / B2B ──────────────────────────────────────────────────────────────


async def test_b2c_contact_without_company(client: AsyncClient) -> None:
    await register_user(client)
    contact = await _contact(client, first_name="Bea", email="bea@example.com")
    assert contact["company"] is None
    listed = (await client.get("/api/v1/contacts", params={"has_company": "false"})).json()
    assert [c["id"] for c in listed["data"]] == [contact["id"]]
    assert (await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"] == []
    timeline = await _timeline(client, contact["id"])
    assert [a["activity_type"] for a in timeline["data"]] == ["contact_created"]
    assert timeline["data"][0]["source"] == "user"


async def test_b2b_two_relationships_one_primary(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    acme = await _company(client, "Acme")
    globex = await _company(client, "Globex")
    contact = await _contact(client, first_name="Ada", email="ada@acme.com", company_id=acme["id"])

    rels = (await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"]
    assert len(rels) == 1 and rels[0]["is_primary"] and rels[0]["company"]["name"] == "Acme"

    added = await client.post(f"/api/v1/companies/{globex['id']}/contacts",
                              json={"contact_id": contact["id"], "relationship_type": "advisor"})
    assert added.status_code == 201, added.text
    assert added.json()["data"]["is_primary"] is False  # contact already had a primary

    # Shown on both company pages.
    for company in (acme, globex):
        people = (await client.get(f"/api/v1/companies/{company['id']}/contacts")).json()["data"]
        assert [p["contact"]["id"] for p in people] == [contact["id"]]

    # Make Globex primary: Acme stays current but not primary, the pointer follows.
    globex_rel = added.json()["data"]["id"]
    patched = await client.patch(f"/api/v1/contact-company-relationships/{globex_rel}", json={"is_primary": True})
    assert patched.status_code == 200, patched.text
    fetched = (await client.get(f"/api/v1/contacts/{contact['id']}")).json()["data"]
    assert fetched["company"]["name"] == "Globex"
    rels = (await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"]
    assert [(r["company"]["name"], r["is_primary"], r["is_current"]) for r in rels] == [
        ("Globex", True, True), ("Acme", False, True),
    ]

    # Ending the primary promotes the other current one; history is kept.
    ended = await client.delete(f"/api/v1/contact-company-relationships/{globex_rel}")
    assert ended.status_code == 200 and ended.json()["data"]["is_current"] is False
    fetched = (await client.get(f"/api/v1/contacts/{contact['id']}")).json()["data"]
    assert fetched["company"]["name"] == "Acme"
    assert len((await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"]) == 2

    # Linking the same company twice is refused.
    again = await client.post(f"/api/v1/contacts/{contact['id']}/companies", json={"company_id": acme["id"]})
    assert again.status_code == 409

    types = [a["activity_type"] for a in (await _timeline(client, contact["id"]))["data"]]
    assert "contact_linked" in types and "contact_unlinked" in types


async def test_database_allows_one_open_primary(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    org = uuid.UUID(body["data"]["organization_id"])
    a, b = await _company(client, "A"), await _company(client, "B")
    contact = await _contact(client, email="p@example.com", company_id=a["id"])
    db.add(ContactCompanyRelationship(
        organization_id=org, contact_id=uuid.UUID(contact["id"]), company_id=uuid.UUID(b["id"]), is_primary=True,
    ))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


async def test_contact_form_company_change_keeps_relationships_in_step(client: AsyncClient) -> None:
    await register_user(client)
    a, b = await _company(client, "Old Co"), await _company(client, "New Co")
    contact = await _contact(client, email="mover@example.com", company_id=a["id"])
    await client.patch(f"/api/v1/contacts/{contact['id']}", json={"company_id": b["id"]})
    rels = (await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"]
    assert {(r["company"]["name"], r["is_primary"]) for r in rels} == {("New Co", True), ("Old Co", False)}
    await client.patch(f"/api/v1/contacts/{contact['id']}", json={"company_id": None})
    rels = (await client.get(f"/api/v1/contacts/{contact['id']}/companies")).json()["data"]
    assert not any(r["is_primary"] for r in rels)


# ─── Timeline ───────────────────────────────────────────────────────────────


async def test_notes_and_calls_on_contact_timeline(client: AsyncClient) -> None:
    await register_user(client)
    contact = await _contact(client, email="t@example.com")
    note = await client.post(f"/api/v1/contacts/{contact['id']}/activities", json={"type": "note", "content": "Met at expo"})
    assert note.status_code == 201, note.text
    assert note.json()["data"]["body"] == "Met at expo"
    call = await client.post(f"/api/v1/contacts/{contact['id']}/activities", json={
        "type": "call", "content": "Wants a demo", "call": {"outcome": "connected", "duration_minutes": 12},
        "occurred_at": (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
    })
    assert call.status_code == 201, call.text
    assert "12 min" in call.json()["data"]["summary"]

    page = await _timeline(client, contact["id"], page_size=2)
    assert page["meta"]["total"] == 3
    assert page["data"][0]["activity_type"] == "note_added"  # newest first
    only_calls = await _timeline(client, contact["id"], type="call_logged")
    assert [a["body"] for a in only_calls["data"]] == ["Wants a demo"]

    bad = await client.post(f"/api/v1/contacts/{contact['id']}/activities", json={"type": "note", "content": "  "})
    assert bad.status_code == 422

    # Editing the note changes the text shown on the timeline.
    note_id = note.json()["data"]["entity_id"]
    assert (await client.patch(f"/api/v1/contacts/{contact['id']}/notes/{note_id}", json={"content": "Met at expo, booth 4"})).status_code == 200
    bodies = [a["body"] for a in (await _timeline(client, contact["id"], type="note_added"))["data"]]
    assert bodies == ["Met at expo, booth 4"]


async def test_same_manual_activity_twice_is_one_activity(client: AsyncClient) -> None:
    await register_user(client)
    contact = await _contact(client, email="idem@example.com")
    body = {"type": "call", "content": "Left a message", "idempotency_key": "call-123"}
    first = await client.post(f"/api/v1/contacts/{contact['id']}/activities", json=body)
    second = await client.post(f"/api/v1/contacts/{contact['id']}/activities", json=body)
    assert first.json()["data"]["id"] == second.json()["data"]["id"]
    assert (await _timeline(client, contact["id"], type="call_logged"))["meta"]["total"] == 1


async def test_duplicate_event_delivery_records_once(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    org = uuid.UUID(body["data"]["organization_id"])
    contact = await _contact(client, email="evt@example.com")
    repo = ActivityRepository(db)
    for _ in range(2):
        await repo.record(
            organization_id=org, actor_id=None, activity_type=ActivityTypeEnum.EMAIL_REPLIED,
            contact_id=uuid.UUID(contact["id"]), summary="Reply", idempotency_key="reply:abc",
        )
    await db.commit()
    count = await db.scalar(select(func.count()).select_from(Activity).where(Activity.idempotency_key == "reply:abc"))
    assert count == 1


async def test_lead_events_reach_the_contact_timeline(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    lead = (await client.post("/api/v1/leads", json={"first_name": "Lin", "email": "lin@example.com"})).json()["data"]
    contact_id = (await db.scalar(select(Lead.contact_id).where(Lead.id == uuid.UUID(lead["id"]))))
    assert contact_id is not None
    response = await client.post(f"/api/v1/leads/{lead['id']}/notes", json={"content": "Lead note"})
    assert response.status_code == 201, response.text
    types = [a["activity_type"] for a in (await _timeline(client, str(contact_id)))["data"]]
    assert "note_added" in types
    contact = (await client.get(f"/api/v1/contacts/{contact_id}")).json()["data"]
    assert contact["last_activity_at"] is not None
    sorted_list = (await client.get("/api/v1/contacts", params={"sort_by": "last_activity_at"})).json()
    assert sorted_list["data"][0]["id"] == str(contact_id)


async def test_company_timeline_with_contacts(client: AsyncClient) -> None:
    await register_user(client)
    company = await _company(client, "Timeline Co")
    contact = await _contact(client, email="tc@example.com", company_id=company["id"])
    await client.post(f"/api/v1/companies/{company['id']}/activities", json={"type": "note", "content": "Company note"})
    await client.post(f"/api/v1/contacts/{contact['id']}/activities", json={"type": "call", "content": "Called"})
    own = (await client.get(f"/api/v1/companies/{company['id']}/activities", params={"type": ["note_added", "call_logged"]})).json()
    both = (await client.get(f"/api/v1/companies/{company['id']}/activities",
                             params={"include_contacts": "true", "type": ["note_added", "call_logged"]})).json()
    assert own["meta"]["total"] == 2  # the contact's call carries the primary company too
    assert both["meta"]["total"] >= 2


async def test_archive_keeps_history(client: AsyncClient) -> None:
    await register_user(client)
    contact = await _contact(client, email="arch@example.com")
    await client.post(f"/api/v1/contacts/{contact['id']}/activities", json={"type": "note", "content": "Keep me"})
    assert (await client.delete(f"/api/v1/contacts/{contact['id']}")).status_code == 200
    timeline = await _timeline(client, contact["id"])
    assert {"note_added", "contact_archived"} <= {a["activity_type"] for a in timeline["data"]}
    audit = (await client.get(f"/api/v1/contacts/{contact['id']}/audit")).json()["data"]
    assert {"create", "delete"} <= {a["action"] for a in audit}


# ─── Duplicates ─────────────────────────────────────────────────────────────


async def test_duplicate_signals_queue_and_dismiss(client: AsyncClient) -> None:
    await register_user(client)
    acme = await _company(client, "Dup Co")
    a = await _contact(client, first_name="Sam", last_name="Lee", phone="+1 555 010 0000", email="sam@a.com")
    b = await _contact(client, first_name="Samuel", phone="(555) 010-0000")
    c = await _contact(client, first_name="sam", last_name="LEE", email="s.lee@x.org", company_id=acme["id"])
    d = await _contact(client, first_name="Sam", last_name="Lee", email="sam.lee@b.org", company_id=acme["id"])

    queue = (await client.get("/api/v1/duplicates")).json()
    pairs = {frozenset((q["record_a"]["id"], q["record_b"]["id"])): q["signal"] for q in queue["data"]}
    # Phone digits differ by country code: "+1 555..." vs "555..." normalize differently or the same.
    assert pairs.get(frozenset((c["id"], d["id"]))) == "name_company"
    assert queue["meta"]["total"] == len(queue["data"])

    candidate = next(q for q in queue["data"] if q["signal"] == "name_company")
    dismissed = await client.post(f"/api/v1/duplicates/{candidate['id']}/dismiss")
    assert dismissed.status_code == 200 and dismissed.json()["data"]["status"] == "dismissed"

    scan = await client.post("/api/v1/duplicates/scan")
    assert scan.status_code == 202 and scan.json()["data"]["status"] == "completed"
    job = (await client.get(f"/api/v1/crm-jobs/{scan.json()['data']['id']}")).json()["data"]
    assert job["result"]["open"] == len([q for q in queue["data"] if q["id"] != candidate["id"]])
    # Progress reflects the contacts scanned (one set-based query: all or nothing).
    assert job["total"] == job["processed"] == job["result"]["contacts_scanned"] > 0
    reopened = (await client.get("/api/v1/duplicates")).json()["data"]
    assert candidate["id"] not in {q["id"] for q in reopened}  # a dismissed pair stays dismissed
    _ = (a, b)


async def test_name_alone_is_not_a_duplicate(client: AsyncClient) -> None:
    await register_user(client)
    await _contact(client, first_name="Jo", last_name="Smith", email="jo@gmail.com")
    await _contact(client, first_name="Jo", last_name="Smith", email="jo.smith@gmail.com")  # free domain
    await _contact(client, first_name="Jo", last_name="Smith", email="jo@other.io")
    assert (await client.get("/api/v1/duplicates")).json()["meta"]["total"] == 0


# ─── Merge ──────────────────────────────────────────────────────────────────


def test_resolve_fields_keeps_non_conflicting_values() -> None:
    survivor = Contact(id=uuid.uuid4(), first_name="Ann", email="ann@a.com", job_title=None, country="GB",
                       lifecycle_status="new", email_verification_status="valid")
    merged = Contact(id=uuid.uuid4(), first_name="Annie", email="ann@b.com", job_title="CTO", country="IE",
                     lifecycle_status="qualified", email_verification_status="invalid")
    out = resolve_fields(survivor, [merged], {"email": merged.id, "lifecycle_status": merged.id})
    assert out["job_title"] == "CTO"  # survivor empty -> take it
    assert "country" not in out and "first_name" not in out  # conflict, no choice -> survivor wins
    assert out["email"] == "ann@b.com" and out["email_verification_status"] == "invalid"
    assert out["lifecycle_status"] == "qualified"


async def _rich_contact(client: AsyncClient, db: AsyncSession, org: uuid.UUID, email: str, company_id: str | None = None) -> dict:
    lead = (await client.post("/api/v1/leads", json={"first_name": "Max", "email": email})).json()["data"]
    contact_id = await db.scalar(select(Lead.contact_id).where(Lead.id == uuid.UUID(lead["id"])))
    if company_id:
        await client.patch(f"/api/v1/contacts/{contact_id}", json={"company_id": company_id, "job_title": "CTO"})
    await client.post(f"/api/v1/contacts/{contact_id}/activities", json={"type": "note", "content": f"note for {email}"})
    return (await client.get(f"/api/v1/contacts/{contact_id}")).json()["data"]


async def test_merge_moves_everything_and_can_be_undone(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    org = uuid.UUID(body["data"]["organization_id"])
    company = await _company(client, "Merge Co")
    survivor = await _rich_contact(client, db, org, "max@one.com")
    merged = await _rich_contact(client, db, org, "max@two.com", company_id=company["id"])
    s_id, m_id = uuid.UUID(survivor["id"]), uuid.UUID(merged["id"])
    before_activities = await db.scalar(select(func.count()).select_from(Activity).where(Activity.contact_id.in_([s_id, m_id])))
    m_lead = await db.scalar(select(Lead.id).where(Lead.contact_id == m_id))

    response = await client.post(f"/api/v1/contacts/{survivor['id']}/merge", json={
        "merge_ids": [merged["id"]], "field_choices": {"email": merged["id"]},
    })
    assert response.status_code == 200, response.text
    record = response.json()["data"][0]
    assert record["moved_counts"]["leads"] == 1 and record["moved_counts"]["relationships"] == 1

    db.expire_all()
    after = await db.get(Contact, s_id)
    assert after.email == "max@two.com" and after.job_title == "CTO" and after.company_id == uuid.UUID(company["id"])
    loser = await db.get(Contact, m_id)
    assert loser.deleted_at is not None and loser.metadata_["merged_into"] == survivor["id"]
    assert await db.scalar(select(Lead.contact_id).where(Lead.id == m_lead)) == s_id
    assert await db.scalar(select(func.count()).select_from(Note).where(Note.contact_id == s_id)) == 2
    # No activity lost; one merge event added.
    after_activities = await db.scalar(select(func.count()).select_from(Activity).where(Activity.contact_id == s_id))
    assert after_activities == before_activities + 1
    assert await db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "merge")) == 1
    assert (await client.get(f"/api/v1/contacts/{merged['id']}")).status_code == 404
    # Merging an already-merged contact is a conflict.
    again = await client.post(f"/api/v1/contacts/{survivor['id']}/merge", json={"merge_ids": [merged["id"]]})
    assert again.status_code == 409

    # Undo.
    undo = await client.post(f"/api/v1/contact-merges/{record['id']}/revert")
    assert undo.status_code == 200, undo.text
    db.expire_all()
    back = await db.get(Contact, m_id)
    assert back.deleted_at is None and back.email == "max@two.com"
    restored_survivor = await db.get(Contact, s_id)
    assert restored_survivor.email == "max@one.com" and restored_survivor.company_id is None
    assert await db.scalar(select(Lead.contact_id).where(Lead.id == m_lead)) == m_id
    assert back.company_id == uuid.UUID(company["id"])
    assert await db.scalar(select(func.count()).select_from(Note).where(Note.contact_id == m_id)) == 1
    assert (await client.post(f"/api/v1/contact-merges/{record['id']}/revert")).status_code == 409


async def test_merge_from_review_queue_closes_the_pair(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    a = await _contact(client, first_name="Kim", phone="0207 946 0000", email="kim@a.io")
    b = await _contact(client, first_name="Kim", phone="0207-946-0000")
    candidate = (await client.get("/api/v1/duplicates")).json()["data"][0]
    response = await client.post(f"/api/v1/contacts/{a['id']}/merge", json={
        "merge_ids": [b["id"]], "duplicate_candidate_id": candidate["id"],
    })
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/duplicates")).json()["meta"]["total"] == 0
    merged = (await client.get("/api/v1/duplicates", params={"status": "merged"})).json()["data"]
    assert [m["id"] for m in merged] == [candidate["id"]]


async def test_merge_of_thousands_of_activities(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    org = uuid.UUID(body["data"]["organization_id"])
    a = await _contact(client, email="big-a@example.com")
    b = await _contact(client, email="big-b@example.com")
    now = datetime.now(timezone.utc)
    await db.execute(insert(Activity.__table__), [
        {"id": uuid.uuid4(), "organization_id": org, "contact_id": uuid.UUID(b["id"]), "activity_type": "email_opened",
         "occurred_at": now - timedelta(minutes=i)} for i in range(3000)
    ])
    await db.commit()
    started = asyncio.get_running_loop().time()
    response = await client.post(f"/api/v1/contacts/{a['id']}/merge", json={"merge_ids": [b["id"]]})
    assert response.status_code == 200, response.text
    assert asyncio.get_running_loop().time() - started < 20
    assert response.json()["data"][0]["moved_counts"]["activities"] == 3001
    first_page = await _timeline(client, a["id"], page_size=25)
    assert first_page["meta"]["total"] == 3003


async def test_concurrent_merges_of_the_same_pair(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    org = uuid.UUID(body["data"]["organization_id"])
    a = await _contact(client, email="race-a@example.com")
    b = await _contact(client, email="race-b@example.com")
    user = await db.scalar(select(__import__("app.models.identity.models", fromlist=["User"]).User).where(
        __import__("app.models.identity.models", fromlist=["User"]).User.organization_id == org))
    from app.services.crm.merge_service import MergeService
    from app.tests.conftest import _engine

    factory = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)

    async def attempt() -> str:
        async with factory() as session:
            try:
                await MergeService(session).merge(org, uuid.UUID(a["id"]), merge_ids=[uuid.UUID(b["id"])],
                                                  field_choices={}, actor=user)
                return "ok"
            except Exception as exc:  # noqa: BLE001
                return type(exc).__name__

    results = sorted(await asyncio.gather(attempt(), attempt()))
    assert results == ["ConflictError", "ok"]
    assert await db.scalar(select(func.count()).select_from(ContactMerge)) == 1


# ─── Permissions and tenants ────────────────────────────────────────────────


async def test_sales_cannot_merge_export_or_read_audit(client: AsyncClient, db: AsyncSession) -> None:
    owner = await register_user(client)
    a = await _contact(client, email="perm-a@example.com")
    b = await _contact(client, email="perm-b@example.com")
    sales = await _invite_and_accept(client, db, owner_organization_id=owner["data"]["organization_id"], role_name="sales")
    try:
        assert (await sales.post(f"/api/v1/contacts/{a['id']}/merge", json={"merge_ids": [b["id"]]})).status_code == 403
        assert (await sales.get("/api/v1/contacts/export")).status_code == 403
        assert (await sales.get("/api/v1/duplicates")).status_code == 403
        assert (await sales.get(f"/api/v1/contacts/{a['id']}/activities")).status_code == 200
        assert (await sales.post(f"/api/v1/contacts/{a['id']}/activities", json={"type": "note", "content": "ok"})).status_code == 201
    finally:
        await sales.aclose()
    viewer = await _invite_and_accept(client, db, owner_organization_id=owner["data"]["organization_id"], role_name="viewer")
    try:
        assert (await viewer.post(f"/api/v1/contacts/{a['id']}/activities", json={"type": "note", "content": "x"})).status_code == 403
        assert (await viewer.get(f"/api/v1/contacts/{a['id']}/audit")).status_code == 403
    finally:
        await viewer.aclose()


async def test_other_organization_sees_nothing(client: AsyncClient) -> None:
    await register_user(client)
    company = await _company(client, "Mine Co")
    a = await _contact(client, first_name="Al", phone="5550001111", company_id=company["id"])
    b = await _contact(client, first_name="Al", phone="555-000-1111")
    rel_id = (await client.get(f"/api/v1/contacts/{a['id']}/companies")).json()["data"][0]["id"]
    candidate_id = (await client.get("/api/v1/duplicates")).json()["data"][0]["id"]

    other = AsyncClient(transport=client._transport, base_url="http://test")
    try:
        await register_user(other)
        theirs = await _contact(other, email="theirs@example.com")
        assert (await other.get(f"/api/v1/contacts/{a['id']}/activities")).status_code == 404
        assert (await other.post(f"/api/v1/contacts/{a['id']}/activities", json={"type": "note", "content": "x"})).status_code == 404
        assert (await other.get(f"/api/v1/contacts/{a['id']}/companies")).status_code == 404
        assert (await other.get(f"/api/v1/companies/{company['id']}/contacts")).status_code == 404
        assert (await other.patch(f"/api/v1/contact-company-relationships/{rel_id}", json={"title": "x"})).status_code == 404
        assert (await other.post(f"/api/v1/duplicates/{candidate_id}/dismiss")).status_code == 404
        assert (await other.get("/api/v1/duplicates")).json()["meta"]["total"] == 0
        merge = await other.post(f"/api/v1/contacts/{theirs['id']}/merge", json={"merge_ids": [b["id"]]})
        assert merge.status_code == 404
        assert (await other.post(f"/api/v1/companies/{company['id']}/contacts", json={"contact_id": theirs["id"]})).status_code == 404
    finally:
        await other.aclose()


async def test_export_csv_is_filtered_and_safe(client: AsyncClient) -> None:
    await register_user(client)
    await _contact(client, first_name="=HYPERLINK(1)", email="x1@example.com", lifecycle_status="customer")
    await _contact(client, first_name="Plain", email="x2@example.com")
    response = await client.get("/api/v1/contacts/export", params={"lifecycle_status": "customer"})
    assert response.status_code == 200
    rows = list(csv.DictReader(io.StringIO(response.text)))
    assert len(rows) == 1 and rows[0]["first_name"].startswith("'=")


# ─── Speed goals (phase-04 section 5) ──────────────────────────────────────


def _p95(samples: list[float]) -> float:
    ordered = sorted(samples)
    return ordered[max(0, int(len(ordered) * 0.95) - 1)]


async def test_timeline_first_page_with_10k_activities(client: AsyncClient, db: AsyncSession) -> None:
    import time

    from sqlalchemy import text

    await register_user(client)
    contact = await _contact(client, first_name="Busy", email="busy@example.com")
    org = (await client.get("/api/v1/auth/me")).json()["data"]["organization"]["id"]
    await db.execute(text("""
        INSERT INTO activities (id, organization_id, contact_id, activity_type, summary, occurred_at, created_at, updated_at)
        SELECT gen_random_uuid(), :org, :contact, 'email_sent', 'Email ' || g, now() - (g || ' minutes')::interval, now(), now()
        FROM generate_series(1, 10000) g
    """), {"org": org, "contact": contact["id"]})
    await db.commit()
    await db.execute(text("ANALYZE activities"))
    await db.commit()

    samples = []
    for _ in range(10):
        started = time.perf_counter()
        response = await client.get(f"/api/v1/contacts/{contact['id']}/activities", params={"page_size": 25})
        samples.append(time.perf_counter() - started)
        assert response.status_code == 200
    assert len(response.json()["data"]) == 25
    print(f"timeline p95 {_p95(samples) * 1000:.0f} ms")
    assert _p95(samples) < 0.3, samples


async def test_contacts_list_100k_rows_three_filters(client: AsyncClient, db: AsyncSession) -> None:
    import time

    from sqlalchemy import text

    await register_user(client)
    org = (await client.get("/api/v1/auth/me")).json()["data"]["organization"]["id"]
    await db.execute(text("""
        INSERT INTO contacts (id, organization_id, first_name, email, email_normalized, icp_score, seniority,
                              email_verification_status, lifecycle_status, status, created_at, updated_at)
        SELECT gen_random_uuid(), :org, 'P' || g, 'p' || g || '@x.com', 'p' || g || '@x.com', (g % 100),
               CASE WHEN g % 5 = 0 THEN 'vp' ELSE 'senior' END,
               CASE WHEN g % 4 = 0 THEN 'valid' ELSE 'risky' END, 'new', 'active',
               now() - (g || ' minutes')::interval, now()
        FROM generate_series(1, 100000) g
    """), {"org": org})
    await db.commit()
    await db.execute(text("ANALYZE contacts"))
    await db.commit()

    params = {"verification_status": "valid", "seniority": "vp", "icp_score_min": 50, "page_size": 25}
    samples = []
    for _ in range(10):
        started = time.perf_counter()
        response = await client.get("/api/v1/contacts", params=params)
        samples.append(time.perf_counter() - started)
        assert response.status_code == 200
    body = response.json()
    assert len(body["data"]) == 25 and body["meta"]["total"] > 0
    print(f"contacts list p95 {_p95(samples) * 1000:.0f} ms")
    assert _p95(samples) < 0.5, samples
