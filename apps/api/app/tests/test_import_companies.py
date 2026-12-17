"""CRM Phase 1 follow-up: ingestion finds or creates the row's company and
links the lead and the new contact to it (companies deduplicated by domain)."""

import io
import json

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.models import Activity, Company, Contact, Lead
from app.models.crm.relationships import ContactCompanyRelationship as Rel
from app.services.crm.company_matching import company_domain
from app.tests.conftest import register_user

MAPPING = {
    "Name": "full_name", "Email": "email", "Company": "company_name", "Website": "website",
    "Industry": "industry", "Company Size": "company_size", "Country": "country",
}


async def _import(client: AsyncClient, csv_text: str, mapping: dict | None = None) -> dict:
    response = await client.post(
        "/api/v1/leads/import",
        data={"mode": "commit", "mapping": json.dumps(mapping or MAPPING)},
        files={"file": ("leads.csv", io.BytesIO(csv_text.encode()), "text/csv")},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_company_domain_rules() -> None:
    assert company_domain("https://www.Acme.com/about", "x@other.com", has_company_hint=True) == "acme.com"
    assert company_domain(None, "ada@acme.io", has_company_hint=True) == "acme.io"
    # Free mail never identifies a company; no company columns means B2C.
    assert company_domain(None, "ada@gmail.com", has_company_hint=True) is None
    assert company_domain(None, "ada@acme.io", has_company_hint=False) is None


@pytest.mark.asyncio
async def test_csv_import_creates_companies_deduped_by_domain_and_links_records(
    client: AsyncClient, db: AsyncSession,
) -> None:
    await register_user(client)
    csv_text = (
        "Name,Email,Company,Website,Industry,Company Size,Country\n"
        "Ada Lovelace,ada@acme.com,Acme Inc,https://www.acme.com,Software,51-200,US\n"
        "Alan Turing,alan@acme.com,ACME,acme.com/about,,,\n"
        "Grace Hopper,grace@navy.example.org,Navy Labs,,Defense,201-500,US\n"
        "Bea Consumer,bea@gmail.com,,,,,\n"
    )
    result = await _import(client, csv_text)
    assert result["successful_count"] == 4, result

    companies = {c.domain: c for c in await db.scalars(select(Company))}
    # Website domain for Acme; work-email domain for Navy Labs (no website column value).
    assert set(companies) == {"acme.com", "navy.example.org"}
    acme = companies["acme.com"]
    assert (acme.name, acme.industry, acme.size_range, acme.country) == ("Acme Inc", "Software", "51-200", "US")
    assert companies["navy.example.org"].size_range == "201-1000"

    contacts = {c.email: c for c in await db.scalars(select(Contact))}
    assert contacts["ada@acme.com"].company_id == acme.id
    assert contacts["alan@acme.com"].company_id == acme.id
    assert contacts["grace@navy.example.org"].company_id == companies["navy.example.org"].id
    assert contacts["bea@gmail.com"].company_id is None  # B2C stays without a company

    leads = {lead.email: lead for lead in await db.scalars(select(Lead))}
    assert leads["ada@acme.com"].company_id == acme.id
    assert leads["bea@gmail.com"].company_id is None

    rels = list(await db.scalars(select(Rel).where(Rel.company_id == acme.id)))
    assert len(rels) == 2 and all(r.is_primary and r.ended_at is None for r in rels)
    created = await db.scalar(select(func.count(Activity.id)).where(
        Activity.company_id == acme.id, Activity.activity_type == "company_created"))
    assert created == 1

    # The company's People list (relationship-backed) shows both contacts.
    company_contacts = await client.get(f"/api/v1/companies/{acme.id}/contacts")
    assert company_contacts.status_code == 200, company_contacts.text
    assert len(company_contacts.json()["data"]) == 2


@pytest.mark.asyncio
async def test_import_reuses_existing_company_and_never_modifies_it(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    existing = await client.post("/api/v1/companies", json={"name": "Globex", "website": "https://globex.com", "industry": "Energy"})
    assert existing.status_code == 201, existing.text
    company_id = existing.json()["data"]["id"]
    # Same domain, different spelling of the name and a different industry.
    await _import(client, "Name,Email,Company,Website,Industry\nHank Scorpio,hank@globex.com,GLOBEX CORP,globex.com,Mining\n")

    assert await db.scalar(select(func.count(Company.id))) == 1
    company = await db.scalar(select(Company).where(Company.domain == "globex.com"))
    assert str(company.id) == company_id and company.name == "Globex" and company.industry == "Energy"
    contact = await db.scalar(select(Contact).where(Contact.email == "hank@globex.com"))
    assert str(contact.company_id) == company_id


@pytest.mark.asyncio
async def test_name_match_only_joins_a_domainless_company(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await client.post("/api/v1/companies", json={"name": "Initech"})  # no website, no domain
    await client.post("/api/v1/companies", json={"name": "Acme", "website": "https://acme.com"})
    await _import(client, (
        "Name,Email,Company,Website\n"
        "Peter Gibbons,peter@gmail.com,initech,,\n"  # name only -> joins the domainless Initech
        "Wile Coyote,wile@acme.co.uk,Acme,https://acme.co.uk\n"  # other domain -> a new Acme
    ))
    names = sorted((c.name, c.domain) for c in await db.scalars(select(Company)))
    assert names == [("Acme", "acme.co.uk"), ("Acme", "acme.com"), ("Initech", None)]
    peter = await db.scalar(select(Contact).where(Contact.email == "peter@gmail.com"))
    initech = await db.scalar(select(Company).where(Company.name == "Initech"))
    assert peter.company_id == initech.id


@pytest.mark.asyncio
async def test_existing_contact_keeps_its_company(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    first = await client.post("/api/v1/companies", json={"name": "Umbrella", "website": "https://umbrella.com"})
    contact = await client.post("/api/v1/contacts", json={
        "first_name": "Jill", "email": "jill@stars.example.com", "company_id": first.json()["data"]["id"]})
    assert contact.status_code == 201, contact.text
    # A lead arrives for the same email with another company.
    await _import(client, "Name,Email,Company,Website\nJill V,jill@stars.example.com,S.T.A.R.S,https://stars.example.com\n")
    row = await db.scalar(select(Contact).where(Contact.email == "jill@stars.example.com"))
    assert str(row.company_id) == first.json()["data"]["id"]
    lead = await db.scalar(select(Lead).where(Lead.email == "jill@stars.example.com"))
    stars = await db.scalar(select(Company).where(Company.domain == "stars.example.com"))
    assert lead.company_id == stars.id  # the lead records what the row said


@pytest.mark.asyncio
async def test_deleted_company_domain_is_not_relinked(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    made = await client.post("/api/v1/companies", json={"name": "Old Co", "website": "https://oldco.com"})
    deleted = await client.delete(f"/api/v1/companies/{made.json()['data']['id']}")
    assert deleted.status_code in (200, 204), deleted.text
    result = await _import(client, "Name,Email,Company,Website\nOld Timer,old@oldco.com,Old Co,oldco.com\n")
    assert result["successful_count"] == 1
    contact = await db.scalar(select(Contact).where(Contact.email == "old@oldco.com"))
    assert contact.company_id is None


@pytest.mark.asyncio
async def test_single_entry_lead_links_company(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    response = await client.post("/api/v1/leads", json={
        "first_name": "Ada", "email": "ada@hooli.example.com", "company_name": "Hooli", "website": "hooli.example.com"})
    assert response.status_code == 201, response.text
    lead = await db.scalar(select(Lead).where(Lead.email == "ada@hooli.example.com"))
    contact = await db.scalar(select(Contact).where(Contact.id == lead.contact_id))
    assert lead.company_id is not None and contact.company_id == lead.company_id


@pytest.mark.asyncio
async def test_shared_email_domain_does_not_merge_named_companies(client: AsyncClient, db: AsyncSession) -> None:
    """An agency or test domain shared by people at different companies: the
    company name wins; only the first company created takes the email domain."""
    await register_user(client)
    await _import(client, (
        "Name,Email,Company,Website\n"
        "Ann One,ann@agency.example.com,Client One,\n"
        "Bo Two,bo@agency.example.com,Client Two,\n"
        "Cy One,cy@agency.example.com,client one,\n"
    ))
    companies = sorted((c.name, c.domain) for c in await db.scalars(select(Company)))
    assert companies == [("Client One", "agency.example.com"), ("Client Two", None)]
    by_email = {c.email: c.company_id for c in await db.scalars(select(Contact))}
    assert by_email["ann@agency.example.com"] == by_email["cy@agency.example.com"] != by_email["bo@agency.example.com"]
