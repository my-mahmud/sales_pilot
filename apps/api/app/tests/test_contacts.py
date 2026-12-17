"""CRM Phase 1 — Contacts module: create rules (email, or first name + phone),
duplicate email 409, update, archive/restore, list filters, permissions and
tenant isolation."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.models import Contact
from app.tests.conftest import register_user
from app.tests.test_rbac import _invite_and_accept

pytestmark = pytest.mark.asyncio


async def _create(client: AsyncClient, **body) -> dict:
    response = await client.post("/api/v1/contacts", json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def test_create_with_email_normalizes_and_records_source(client: AsyncClient) -> None:
    await register_user(client)
    contact = await _create(
        client, first_name="  Ada ", last_name="Lovelace", email=" Ada@Example.COM ", phone="+44 20 7946 0958",
    )
    assert contact["email"] == "ada@example.com"
    assert contact["first_name"] == "Ada"
    assert contact["full_name"] == "Ada Lovelace"
    assert contact["source"] == "manual"
    assert contact["lifecycle_status"] == "new"
    assert contact["lead_count"] == 0

    fetched = await client.get(f"/api/v1/contacts/{contact['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["data"]["email"] == "ada@example.com"


async def test_create_without_email_needs_first_name_and_phone(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    contact = await _create(client, first_name="Grace", phone="(555) 123-4567")
    assert contact["email"] is None
    stored = await db.get(Contact, uuid.UUID(contact["id"]))
    assert stored.normalized_phone == "5551234567"

    for body in ({"first_name": "No Phone"}, {"phone": "+1 555 000 1111"}, {"first_name": "X", "phone": "12"}):
        response = await client.post("/api/v1/contacts", json=body)
        assert response.status_code == 400, body
        assert "email" in response.json()["errors"]

    bad = await client.post("/api/v1/contacts", json={"email": "not-an-email"})
    assert bad.status_code == 400
    assert bad.json()["errors"]["email"] == ["Enter a valid email address."]


async def test_database_enforces_identity_rule(client: AsyncClient, db: AsyncSession) -> None:
    body = await register_user(client)
    db.add(Contact(organization_id=uuid.UUID(body["data"]["organization_id"]), first_name="Nobody"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()


async def test_duplicate_email_is_rejected_even_when_archived(client: AsyncClient) -> None:
    await register_user(client)
    first = await _create(client, email="dup@example.com")

    clash = await client.post("/api/v1/contacts", json={"email": "DUP@example.com "})
    assert clash.status_code == 409
    assert clash.json()["meta"]["existing_contact_id"] == first["id"]
    assert clash.json()["meta"]["existing_contact_archived"] is False

    assert (await client.delete(f"/api/v1/contacts/{first['id']}")).status_code == 200
    clash = await client.post("/api/v1/contacts", json={"email": "dup@example.com"})
    assert clash.status_code == 409
    assert clash.json()["meta"]["existing_contact_archived"] is True


async def test_update_changes_only_sent_fields_and_checks_email(client: AsyncClient) -> None:
    await register_user(client)
    ada = await _create(client, first_name="Ada", email="ada@example.com", job_title="CTO")
    await _create(client, email="taken@example.com")

    response = await client.patch(
        f"/api/v1/contacts/{ada['id']}", json={"lifecycle_status": "qualified", "phone": "+1 555 222 3333"}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["lifecycle_status"] == "qualified"
    assert data["job_title"] == "CTO"

    clash = await client.patch(f"/api/v1/contacts/{ada['id']}", json={"email": "Taken@example.com"})
    assert clash.status_code == 409

    same = await client.patch(f"/api/v1/contacts/{ada['id']}", json={"email": "ADA@example.com"})
    assert same.status_code == 200

    # Clearing the email is fine while first name + phone remain...
    cleared = await client.patch(f"/api/v1/contacts/{ada['id']}", json={"email": None})
    assert cleared.status_code == 200
    assert cleared.json()["data"]["email"] is None
    # ...but not once the phone goes too.
    stripped = await client.patch(f"/api/v1/contacts/{ada['id']}", json={"phone": None})
    assert stripped.status_code == 400

    invalid = await client.patch(f"/api/v1/contacts/{ada['id']}", json={"lifecycle_status": "archived"})
    assert invalid.status_code == 422


async def test_archive_restore_and_list_filters(client: AsyncClient) -> None:
    await register_user(client)
    ada = await _create(client, first_name="Ada", email="ada@example.com", lifecycle_status="customer")
    await _create(client, first_name="Grace", email="grace@example.com")
    company = await client.post("/api/v1/companies", json={"name": "Navy Labs"})
    assert company.status_code == 201, company.text
    alan = await _create(
        client, first_name="Alan", email="alan@example.com", company_id=company.json()["data"]["id"]
    )
    assert alan["company"]["name"] == "Navy Labs"

    listing = (await client.get("/api/v1/contacts")).json()
    assert listing["meta"]["total"] == 3

    by_search = (await client.get("/api/v1/contacts", params={"search": "grace"})).json()
    assert [c["first_name"] for c in by_search["data"]] == ["Grace"]
    by_company = (await client.get("/api/v1/contacts", params={"search": "navy"})).json()
    assert [c["first_name"] for c in by_company["data"]] == ["Alan"]
    by_status = (await client.get("/api/v1/contacts", params={"lifecycle_status": "customer"})).json()
    assert [c["first_name"] for c in by_status["data"]] == ["Ada"]

    archived = await client.delete(f"/api/v1/contacts/{ada['id']}")
    assert archived.json()["data"]["archived_at"] is not None
    assert (await client.get("/api/v1/contacts")).json()["meta"]["total"] == 2
    archived_list = (await client.get("/api/v1/contacts", params={"archived": True})).json()
    assert [c["id"] for c in archived_list["data"]] == [ada["id"]]

    restored = await client.post(f"/api/v1/contacts/{ada['id']}/restore")
    assert restored.json()["data"]["archived_at"] is None
    assert (await client.get("/api/v1/contacts")).json()["meta"]["total"] == 3

    page = (await client.get("/api/v1/contacts", params={"page_size": 2, "sort_by": "email", "sort_desc": False})).json()
    assert [c["email"] for c in page["data"]] == ["ada@example.com", "alan@example.com"]


async def test_ingested_lead_shows_on_its_contact(client: AsyncClient) -> None:
    await register_user(client)
    lead = await client.post(
        "/api/v1/leads", json={"first_name": "Kat", "last_name": "Johnson", "email": "kat@example.com"}
    )
    assert lead.status_code == 201, lead.text
    contacts = (await client.get("/api/v1/contacts", params={"search": "kat@"})).json()["data"]
    assert len(contacts) == 1
    assert contacts[0]["lead_count"] == 1


async def test_permissions_follow_the_crm_grants(client: AsyncClient, db: AsyncSession) -> None:
    owner = await register_user(client)
    org_id = owner["data"]["organization_id"]
    contact = await _create(client, email="viewer-test@example.com")

    viewer = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="viewer")
    sales = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="sales")
    try:
        assert (await viewer.get("/api/v1/contacts")).status_code == 200
        assert (await viewer.post("/api/v1/contacts", json={"email": "v@example.com"})).status_code == 403
        assert (await sales.post("/api/v1/contacts", json={"email": "s@example.com"})).status_code == 201
        assert (await sales.delete(f"/api/v1/contacts/{contact['id']}")).status_code == 403
    finally:
        await viewer.aclose()
        await sales.aclose()


async def test_contacts_are_isolated_per_organization(client: AsyncClient) -> None:
    await register_user(client)
    mine = await _create(client, email="mine@example.com")

    other = AsyncClient(transport=client._transport, base_url="http://test")
    try:
        await register_user(other)
        assert (await other.get(f"/api/v1/contacts/{mine['id']}")).status_code == 404
        assert (await other.get("/api/v1/contacts")).json()["meta"]["total"] == 0
        # The same email is free in another organization.
        assert (await other.post("/api/v1/contacts", json={"email": "mine@example.com"})).status_code == 201
        assert (await other.patch(f"/api/v1/contacts/{mine['id']}", json={"first_name": "x"})).status_code == 404
    finally:
        await other.aclose()


async def test_owner_and_company_must_belong_to_the_organization(client: AsyncClient) -> None:
    registration = await register_user(client)
    response = await client.post(
        "/api/v1/contacts", json={"email": "a@example.com", "company_id": str(uuid.uuid4())}
    )
    assert response.status_code == 400
    assert "company_id" in response.json()["errors"]
    response = await client.post(
        "/api/v1/contacts", json={"email": "a@example.com", "owner_id": str(uuid.uuid4())}
    )
    assert response.status_code == 400
    assert "owner_id" in response.json()["errors"]
    owner_id = registration["data"]["id"]
    owned = await _create(client, email="b@example.com", owner_id=owner_id)
    assert owned["owner"]["id"] == owner_id
