"""
One ingestion pipeline for every way a lead enters SalesPilot (PRD 5.1/5.2):
single entry, CSV upload, scheduled Google Sheet sync.

For each record:
1. Normalize (`normalization.py`). Email is required (Phase 1 decision).
2. Duplicate check on the normalized email against live leads in the org
   and against earlier rows of the same batch. Duplicates are skipped and
   reported — the existing lead is never modified.
3. Find-or-create the row's company (`company_matching.py`: website domain,
   work-email domain, then name) unless the row has no company columns.
4. Create the lead with status `new`, then find-or-create the matching CRM
   contact and link it (`leads.contact_id`). Leads and contacts stay
   independent records afterwards (docs/crm/decisions.md, decision 1).
   A new contact gets the company as its primary relationship; an existing
   contact's company is never changed by an import.

Concurrency: a per-organization Postgres advisory lock (transaction-scoped)
serializes ingestion so two imports carrying the same email can't both pass
the duplicate check (DQ-06). Contacts additionally have a unique index on the
normalized email and are inserted with ON CONFLICT DO NOTHING.

The caller owns the transaction: `ingest()` flushes but never commits.
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.models import Activity, Contact, Lead
from app.models.crm.relationships import ContactCompanyRelationship
from app.models.enums import ActivityTypeEnum, LeadStatusEnum
from app.repositories.lead_repository import LeadRepository
from app.repositories.tag_repository import TagRepository
from app.services.crm.company_matching import CompanyMatcher
from app.services.crm.normalization import clean_text, is_valid_email, normalize_email, normalize_phone

Outcome = Literal["created", "skipped_duplicate", "failed"]

_CONTACT_FIELDS = ("first_name", "last_name", "phone", "job_title", "linkedin_url", "country")


@dataclass
class IngestRecord:
    row_number: int
    fields: dict[str, Any]
    raw: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)  # mapping/type errors found upstream
    warnings: list[str] = field(default_factory=list)  # non-fatal; reported on the created row


@dataclass
class IngestResult:
    row_number: int
    outcome: Outcome
    reasons: list[str]
    email: str | None = None
    lead_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None
    duplicate_of_lead_id: uuid.UUID | None = None


class AcquisitionService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.leads = LeadRepository(db)
        self.tags = TagRepository(db)

    async def lock_organization(self, organization_id: uuid.UUID) -> None:
        """Serialize ingestion per org until the current transaction ends."""
        await self.db.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"crm_ingest:{organization_id}"},
        )

    async def existing_lead_ids_by_email(
        self, organization_id: uuid.UUID, emails: list[str]
    ) -> dict[str, uuid.UUID]:
        found: dict[str, uuid.UUID] = {}
        unique = sorted(set(emails))
        for start in range(0, len(unique), 1000):
            chunk = unique[start:start + 1000]
            rows = await self.db.execute(
                select(func.lower(Lead.email), Lead.id).where(
                    Lead.organization_id == organization_id,
                    Lead.deleted_at.is_(None),
                    func.lower(Lead.email).in_(chunk),
                )
            )
            for email, lead_id in rows.all():
                found.setdefault(email, lead_id)
        return found

    def validate_email_field(self, raw_email: Any) -> tuple[str | None, str | None]:
        """(normalized_email, error_message)."""
        email = normalize_email(raw_email)
        if email is None:
            return None, "Email is required."
        if not is_valid_email(email):
            return None, f"'{clean_text(raw_email)}' is not a valid email address."
        return email, None

    async def count_new_lead_candidates(
        self, organization_id: uuid.UUID, records: list["IngestRecord"]
    ) -> int:
        """How many of `records` would create a lead: valid, not already a
        lead, counted once per email. Used for the plan-limit check."""
        emails: set[str] = set()
        for record in records:
            if record.errors:
                continue
            email, error = self.validate_email_field(record.fields.get("email"))
            if email and not error:
                emails.add(email)
        existing = await self.existing_lead_ids_by_email(organization_id, list(emails))
        return len(emails - set(existing))

    async def ingest(
        self,
        *,
        organization_id: uuid.UUID,
        records: list[IngestRecord],
        source: str,
        actor_id: uuid.UUID | None,
        activity_summary: str,
        import_job_id: uuid.UUID | None = None,
        source_ref: str | None = None,
    ) -> list[IngestResult]:
        await self.lock_organization(organization_id)

        normalized: dict[int, str] = {}
        results: dict[int, IngestResult] = {}
        for index, record in enumerate(records):
            if record.errors:
                results[index] = IngestResult(record.row_number, "failed", list(record.errors))
                continue
            email, error = self.validate_email_field(record.fields.get("email"))
            if error:
                results[index] = IngestResult(record.row_number, "failed", [error])
                continue
            normalized[index] = email  # type: ignore[assignment]

        existing = await self.existing_lead_ids_by_email(organization_id, list(normalized.values()))
        first_row_for_email: dict[str, int] = {}
        created_lead_ids: list[uuid.UUID] = []
        companies = CompanyMatcher(self.db, organization_id, actor_id)

        for index, record in enumerate(records):
            if index in results:
                continue
            email = normalized[index]
            if email in existing:
                results[index] = IngestResult(
                    record.row_number, "skipped_duplicate",
                    ["A lead with this email already exists."],
                    email=email, duplicate_of_lead_id=existing[email],
                )
                continue
            if email in first_row_for_email:
                results[index] = IngestResult(
                    record.row_number, "skipped_duplicate",
                    [f"Same email as row {first_row_for_email[email]} in this import."],
                    email=email,
                )
                continue
            first_row_for_email[email] = record.row_number

            lead, contact_id = await self.create_lead_with_contact(
                organization_id=organization_id,
                fields=record.fields,
                email=email,
                source=source,
                actor_id=actor_id,
                import_job_id=import_job_id,
                source_ref=source_ref,
                companies=companies,
            )
            created_lead_ids.append(lead.id)
            results[index] = IngestResult(
                record.row_number, "created", list(record.warnings),
                email=email, lead_id=lead.id, contact_id=contact_id,
            )

        if created_lead_ids:
            await self._record_activities(
                organization_id, created_lead_ids, actor_id, activity_summary, ActivityTypeEnum.LEAD_IMPORTED
            )
        await self.db.flush()
        return [results[i] for i in range(len(records))]

    async def create_lead_with_contact(
        self,
        *,
        organization_id: uuid.UUID,
        fields: dict[str, Any],
        email: str,
        source: str,
        actor_id: uuid.UUID | None,
        import_job_id: uuid.UUID | None = None,
        source_ref: str | None = None,
        companies: CompanyMatcher | None = None,
    ) -> tuple[Lead, uuid.UUID]:
        lead_fields = {k: v for k, v in fields.items() if k != "tags"}
        lead_fields["email"] = email
        lead_fields["status"] = LeadStatusEnum.NEW.value
        lead_fields.setdefault("source", source)
        tags = fields.get("tags") or []

        if lead_fields.get("company_id") is None:
            matcher = companies or CompanyMatcher(self.db, organization_id, actor_id)
            company_id = await matcher.resolve(lead_fields, email)
            if company_id is not None:
                lead_fields["company_id"] = company_id

        contact_id = await self.find_or_create_contact(
            organization_id=organization_id, email=email, fields=lead_fields, source=source,
            actor_id=actor_id, import_job_id=import_job_id, source_ref=source_ref,
        )
        lead = await self.leads.create(
            organization_id=organization_id, created_by=actor_id, contact_id=contact_id, **lead_fields
        )
        if tags:
            tag_rows = await self.tags.get_or_create_many(organization_id, tags)
            await self.tags.set_tags_for_lead(lead, tag_rows)
        return lead, contact_id

    async def find_or_create_contact(
        self,
        *,
        organization_id: uuid.UUID,
        email: str,
        fields: dict[str, Any],
        source: str,
        actor_id: uuid.UUID | None,
        import_job_id: uuid.UUID | None = None,
        source_ref: str | None = None,
    ) -> uuid.UUID:
        """Insert the contact, or return the live one with this email. A new
        contact takes `fields["company_id"]` as its primary company (with the
        matching relationship row); an existing contact is left as it is."""
        company_id = fields.get("company_id")
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "organization_id": organization_id,
            "email": email,
            "email_normalized": email,
            "source": source,
            "source_ref": source_ref,
            "import_job_id": import_job_id,
            "lifecycle_status": "new",
            "status": "active",
            "created_by": actor_id,
            "updated_by": actor_id,
        }
        for key in _CONTACT_FIELDS:
            value = fields.get(key)
            if value not in (None, ""):
                values[key] = str(value)[: Contact.__table__.c[key].type.length]
        values["normalized_phone"] = normalize_phone(values.get("phone"))
        if company_id is not None:
            values["company_id"] = company_id
        statement = (
            pg_insert(Contact)
            .values(**values)
            .on_conflict_do_nothing(
                index_elements=["organization_id", "email_normalized"],
                index_where=text("deleted_at IS NULL"),
            )
            .returning(Contact.id)
        )
        created_id = (await self.db.execute(statement)).scalar_one_or_none()
        if created_id is not None:
            if company_id is not None:
                self.db.add(ContactCompanyRelationship(
                    organization_id=organization_id, contact_id=created_id, company_id=company_id,
                    relationship_type="employee", title=values.get("job_title"), is_primary=True,
                    started_at=datetime.now(timezone.utc), created_by=actor_id, updated_by=actor_id,
                ))
            return created_id
        existing_id = await self.db.scalar(
            select(Contact.id).where(
                Contact.organization_id == organization_id,
                Contact.email_normalized == email,
                Contact.deleted_at.is_(None),
            )
        )
        assert existing_id is not None  # the conflicting row must exist
        return existing_id

    async def _record_activities(
        self,
        organization_id: uuid.UUID,
        lead_ids: list[uuid.UUID],
        actor_id: uuid.UUID | None,
        summary: str,
        activity_type: ActivityTypeEnum,
    ) -> None:
        for lead_id in lead_ids:
            self.db.add(Activity(
                organization_id=organization_id, lead_id=lead_id, actor_id=actor_id,
                activity_type=activity_type.value, summary=summary,
            ))
