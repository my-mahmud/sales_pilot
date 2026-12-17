"""
Find-or-create the company a lead/contact belongs to during ingestion
(PRD 5.1/5.2, Phase 1 "companies deduplicated by domain").

Only rows that name a company or give a website get one; a B2C row (no
company columns) stays a contact without a company.

Matching order:
1. Website domain (`https://www.acme.com/about` -> `acme.com`): strong evidence.
2. Company name, case-insensitive. When the row has a website domain that
   matched nothing, only a company without a domain qualifies ("Acme" at
   acme.co.uk is not "Acme" at acme.com).
3. Otherwise a new company. Its domain is the website domain, or else the
   work-email domain if no other company holds it. Free mail domains
   (gmail.com, ...) never become a company domain. The email domain is never
   used to *match*: people at different companies can share one (agencies,
   hosting providers, test data), and the company name the row gives wins.

New companies are inserted with ON CONFLICT DO NOTHING on (organization_id,
domain), so two imports racing on the same domain end up on one row.
Existing companies are never modified by an import; values from the row are
only used when the company is created. A soft-deleted company is not revived
or linked.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.models import Activity, Company
from app.models.enums import ActivityTypeEnum, CompanySizeEnum
from app.services.crm.duplicate_service import FREE_EMAIL_DOMAINS
from app.services.crm.normalization import clean_text, normalize_company_size, normalize_domain

_SIZES = {size.value for size in CompanySizeEnum}
_TEXT_COLUMNS = ("industry", "country", "state", "city")


def company_domain(website: Any, email: str | None, *, has_company_hint: bool) -> str | None:
    """Domain that identifies the row's company, or None."""
    domain = normalize_domain(website)
    if domain:
        return domain
    if not has_company_hint or not email or "@" not in email:
        return None
    email_domain = email.rsplit("@", 1)[1].lower()
    if email_domain in FREE_EMAIL_DOMAINS:
        return None
    return normalize_domain(email_domain)


class CompanyMatcher:
    """One instance per ingest batch: caches lookups so a 10,000-row file
    with a few hundred companies issues a few hundred queries, not 10,000."""

    def __init__(self, db: AsyncSession, organization_id: uuid.UUID, actor_id: uuid.UUID | None) -> None:
        self.db = db
        self.organization_id = organization_id
        self.actor_id = actor_id
        self._by_domain: dict[str, uuid.UUID | None] = {}
        self._by_name: dict[str, uuid.UUID | None] = {}
        self._deleted_domains: set[str] = set()
        self.created_ids: list[uuid.UUID] = []

    async def resolve(self, fields: dict[str, Any], email: str | None) -> uuid.UUID | None:
        name = clean_text(fields.get("company_name"))
        website = clean_text(fields.get("website"))
        if name is None and website is None:
            return None
        domain = normalize_domain(website)

        if domain is not None:
            if domain not in self._by_domain:
                self._by_domain[domain] = await self._lookup_domain(domain)
            found = self._by_domain[domain]
            if found is not None or domain in self._deleted_domains:
                return found

        name_key = f"{name.lower()}|{'domainless' if domain else 'any'}" if name else None
        if name is not None and name_key is not None:
            if name_key not in self._by_name:
                self._by_name[name_key] = await self._lookup_name(name.lower(), domainless_only=domain is not None)
            if self._by_name[name_key] is not None:
                return self._by_name[name_key]

        if domain is None:
            domain = await self._free_email_domain(email)
        company_id = await self._create(name=name, domain=domain, website=website, fields=fields)
        if domain is not None:
            self._by_domain[domain] = company_id
        if name and company_id is not None:
            self._by_name[f"{name.lower()}|any"] = company_id
            if domain is None:
                self._by_name[f"{name.lower()}|domainless"] = company_id
        return company_id

    async def _free_email_domain(self, email: str | None) -> str | None:
        """The work-email domain, if no company (live or deleted) holds it yet."""
        domain = company_domain(None, email, has_company_hint=True)
        if domain is None:
            return None
        if domain not in self._by_domain:
            self._by_domain[domain] = await self._lookup_domain(domain)
        if self._by_domain[domain] is not None or domain in self._deleted_domains:
            return None
        return domain

    # ─── Internals ──────────────────────────────────────────────────────

    async def _lookup_domain(self, domain: str) -> uuid.UUID | None:
        row = (await self.db.execute(
            select(Company.id, Company.deleted_at).where(
                Company.organization_id == self.organization_id, Company.domain == domain,
            )
        )).first()
        if row is None:
            return None
        if row.deleted_at is not None:
            # The unique (org, domain) index still holds the deleted row, so a
            # new company can't take the domain; leave the record unlinked.
            self._deleted_domains.add(domain)
            return None
        return row.id

    async def _lookup_name(self, name_lower: str, *, domainless_only: bool) -> uuid.UUID | None:
        query = select(Company.id).where(
            Company.organization_id == self.organization_id,
            func.lower(Company.name) == name_lower,
            Company.deleted_at.is_(None),
        )
        if domainless_only:
            query = query.where(Company.domain.is_(None))
        return await self.db.scalar(query.order_by(Company.created_at).limit(1))

    async def _create(
        self, *, name: str | None, domain: str | None, website: str | None, fields: dict[str, Any],
    ) -> uuid.UUID | None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "organization_id": self.organization_id,
            "name": (name or domain or "Unknown")[:255],
            "domain": domain,
            "website": (website or (f"https://{domain}" if domain else None)),
            "created_by": self.actor_id,
            "updated_by": self.actor_id,
        }
        for key in _TEXT_COLUMNS:
            value = clean_text(fields.get(key))
            if value:
                values[key] = value[: Company.__table__.c[key].type.length]
        size = normalize_company_size(fields.get("company_size"))
        if size in _SIZES:
            values["size_range"] = size
        if isinstance(fields.get("employee_count"), int) and fields["employee_count"] >= 0:
            values["employee_count"] = fields["employee_count"]
        if values["website"]:
            values["website"] = values["website"][: Company.__table__.c["website"].type.length]

        statement = pg_insert(Company).values(**values)
        if domain is not None:
            statement = statement.on_conflict_do_nothing(index_elements=["organization_id", "domain"])
        created_id = (await self.db.execute(statement.returning(Company.id))).scalar_one_or_none()
        if created_id is None:
            # Lost a race with another import for this domain: use the winner.
            return await self._lookup_domain(domain) if domain else None
        self.created_ids.append(created_id)
        self.db.add(Activity(
            organization_id=self.organization_id, company_id=created_id, actor_id=self.actor_id,
            activity_type=ActivityTypeEnum.COMPANY_CREATED.value, summary="Company created from an import",
        ))
        return created_id
