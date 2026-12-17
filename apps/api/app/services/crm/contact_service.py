"""
Contacts module (PRD ACQ-01): create, list, read, update, archive and restore
CRM contacts.

Rules shared with the ingestion pipeline (services/crm/acquisition_service.py):
- Values are cleaned with services/crm/normalization.py; the email is matched
  on its normalized form and the phone keeps an E.164-style match key.
- A contact needs an email, or a first name plus a phone (CRM decision 7).
  The database enforces the same rule (ck_contacts_identity).
- One contact per normalized email per organization, archived ones included,
  so an archived person is restored rather than created twice. A clash is a
  409 that names the existing contact.
- Creating takes the same per-organization lock as imports, so a manual
  create and an import carrying the same email can't race.

Contacts and leads stay independent records (decision 1): editing a contact
never changes a lead.
"""

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.repositories.icp_filters import icp_conditions
from app.services.enrichment.provenance import record_manual_edit
from app.services.icp.triggers import apply_title_rules, records_changed
from app.exceptions.errors import ConflictError, NotFoundError, ValidationError
from app.models.crm.models import Company, Contact, Lead
from app.models.enums import ActivityTypeEnum, AuditActionEnum
from app.models.remaining_domains import AuditLog
from app.repositories.activity_repository import ActivityRepository
from app.services.crm.duplicate_service import DuplicateService
from app.services.crm.relationship_service import RelationshipService
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.schemas.contacts import ContactCreateRequest, ContactUpdateRequest
from app.services.crm.acquisition_service import AcquisitionService
from app.services.crm.normalization import clean_text, is_valid_email, normalize_email, normalize_phone

ContactSort = Literal[
    "created_at", "updated_at", "first_name", "last_name", "email", "lifecycle_status", "icp_score", "last_activity_at",
]

_TEXT_FIELDS = (
    "first_name", "last_name", "phone", "job_title", "department", "linkedin_url",
    "twitter_handle", "country", "timezone", "seniority",
)


class ContactService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit_log = AuditLogRepository(db)

    # ─── Read ───────────────────────────────────────────────────────────────

    async def get(self, contact_id: uuid.UUID, organization_id: uuid.UUID) -> Contact:
        contact = await self.db.scalar(
            select(Contact)
            .options(selectinload(Contact.company))
            .where(
                Contact.id == contact_id,
                Contact.organization_id == organization_id,
                Contact.deleted_at.is_(None),
            )
        )
        if contact is None:
            raise NotFoundError("Contact not found.")
        return contact

    async def list_contacts(
        self,
        organization_id: uuid.UUID,
        *,
        search: str | None = None,
        lifecycle_status: list[str] | None = None,
        company_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
        source: list[str] | None = None,
        verification_status: list[str] | None = None,
        icp_profile_id: uuid.UUID | None = None,
        icp_score_min: float | None = None,
        icp_score_max: float | None = None,
        icp_band: list[str] | None = None,
        seniority: list[str] | None = None,
        department: list[str] | None = None,
        enrichment_status: list[str] | None = None,
        job_title: str | None = None,
        has_company: bool | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        last_activity_after: datetime | None = None,
        last_activity_before: datetime | None = None,
        ids: list[uuid.UUID] | None = None,
        list_id: uuid.UUID | None = None,
        archived: bool = False,
        sort_by: ContactSort = "created_at",
        sort_desc: bool = True,
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[Contact], int]:
        query = self.filtered_query(
            organization_id, search=search, lifecycle_status=lifecycle_status, company_id=company_id,
            owner_id=owner_id, source=source, verification_status=verification_status,
            icp_profile_id=icp_profile_id, icp_score_min=icp_score_min, icp_score_max=icp_score_max,
            icp_band=icp_band, seniority=seniority, department=department, enrichment_status=enrichment_status,
            job_title=job_title, has_company=has_company, created_after=created_after, created_before=created_before,
            last_activity_after=last_activity_after, last_activity_before=last_activity_before, ids=ids,
            list_id=list_id, archived=archived,
        )
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        column = getattr(Contact, sort_by)
        order = column.desc().nulls_last() if sort_desc else column.asc().nulls_last()
        rows = await self.db.scalars(
            query.options(selectinload(Contact.company))
            .order_by(order, Contact.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows), total

    def filtered_query(
        self,
        organization_id: uuid.UUID,
        *,
        search: str | None = None,
        lifecycle_status: list[str] | None = None,
        company_id: uuid.UUID | None = None,
        owner_id: uuid.UUID | None = None,
        source: list[str] | None = None,
        verification_status: list[str] | None = None,
        icp_profile_id: uuid.UUID | None = None,
        icp_score_min: float | None = None,
        icp_score_max: float | None = None,
        icp_band: list[str] | None = None,
        seniority: list[str] | None = None,
        department: list[str] | None = None,
        enrichment_status: list[str] | None = None,
        job_title: str | None = None,
        has_company: bool | None = None,
        created_after: datetime | None = None,
        created_before: datetime | None = None,
        last_activity_after: datetime | None = None,
        last_activity_before: datetime | None = None,
        ids: list[uuid.UUID] | None = None,
        list_id: uuid.UUID | None = None,
        archived: bool = False,
    ) -> Select:
        """The contacts list query (CRM-07); export and bulk actions reuse it."""
        query: Select = select(Contact).where(
            Contact.organization_id == organization_id, Contact.deleted_at.is_(None)
        )
        query = query.where(Contact.archived_at.is_not(None) if archived else Contact.archived_at.is_(None))
        if search := clean_text(search):
            pattern = f"%{search.lower()}%"
            company_match = select(Company.id).where(
                Company.organization_id == organization_id, func.lower(Company.name).like(pattern)
            )
            query = query.where(
                or_(
                    func.lower(func.concat_ws(" ", Contact.first_name, Contact.last_name)).like(pattern),
                    Contact.email_normalized.like(pattern),
                    Contact.phone.like(f"%{search}%"),
                    func.lower(Contact.job_title).like(pattern),
                    Contact.company_id.in_(company_match),
                )
            )
        if lifecycle_status:
            query = query.where(Contact.lifecycle_status.in_(lifecycle_status))
        if company_id is not None:
            query = query.where(Contact.company_id == company_id)
        if owner_id is not None:
            query = query.where(Contact.owner_id == owner_id)
        if source:
            query = query.where(Contact.source.in_(source))
        if verification_status:
            # "unverified" = never checked (NULL).
            named = [s for s in verification_status if s != "unverified"]
            verification_conditions = [Contact.email_verification_status.in_(named)] if named else []
            if "unverified" in verification_status:
                verification_conditions.append(Contact.email_verification_status.is_(None))
            query = query.where(or_(*verification_conditions))
        for condition in icp_conditions(
            Contact, "contact", icp_profile_id=icp_profile_id, score_min=icp_score_min, score_max=icp_score_max,
            bands=icp_band, seniority=seniority, department=department, enrichment_status=enrichment_status,
        ):
            query = query.where(condition)
        if title := clean_text(job_title):
            query = query.where(func.lower(Contact.job_title).like(f"%{title.lower()}%"))
        if has_company is not None:
            query = query.where(Contact.company_id.is_not(None) if has_company else Contact.company_id.is_(None))
        if created_after is not None:
            query = query.where(Contact.created_at >= created_after)
        if created_before is not None:
            query = query.where(Contact.created_at < created_before)
        if last_activity_after is not None:
            query = query.where(Contact.last_activity_at >= last_activity_after)
        if last_activity_before is not None:
            query = query.where(Contact.last_activity_at < last_activity_before)
        if ids:
            query = query.where(Contact.id.in_(ids))
        if list_id is not None:
            from app.models.crm.audiences import ContactListMembership

            query = query.where(Contact.id.in_(
                select(ContactListMembership.contact_id).where(
                    ContactListMembership.list_id == list_id,
                    ContactListMembership.organization_id == organization_id,
                )
            ))
        return query

    async def lead_counts(self, contact_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not contact_ids:
            return {}
        rows = await self.db.execute(
            select(Lead.contact_id, func.count())
            .where(Lead.contact_id.in_(contact_ids), Lead.deleted_at.is_(None))
            .group_by(Lead.contact_id)
        )
        return {contact_id: count for contact_id, count in rows.all()}

    async def owners(self, contacts: list[Contact]) -> dict[uuid.UUID, User]:
        owner_ids = {c.owner_id for c in contacts if c.owner_id}
        if not owner_ids:
            return {}
        users = await self.db.scalars(select(User).where(User.id.in_(owner_ids)))
        return {user.id: user for user in users}

    # ─── Write ──────────────────────────────────────────────────────────────

    async def create(self, *, organization_id: uuid.UUID, payload: ContactCreateRequest, actor: User) -> Contact:
        values = await self._clean(organization_id, payload.model_dump())
        self._check_identity(values)
        if values.get("email_normalized"):
            # Same lock as imports: a manual create can't race an import of the same email.
            await AcquisitionService(self.db).lock_organization(organization_id)
            await self._ensure_email_free(organization_id, values["email_normalized"])
        contact = Contact(
            organization_id=organization_id,
            status="active",
            source="manual",
            created_by=actor.id,
            updated_by=actor.id,
            **values,
        )
        # Seniority/department a person picked on create win over the title rules.
        picked = {f for f in ("seniority", "department") if getattr(contact, f, None)}
        apply_title_rules(contact, {"job_title"} | picked)
        if picked:
            await self.db.flush()
            await record_manual_edit(
                self.db, organization_id=contact.organization_id, record_type="contact", record_id=contact.id,
                values={f: getattr(contact, f) for f in picked}, actor_id=actor.id,
            )
        self.db.add(contact)
        await self.db.flush()
        if contact.company_id is not None:
            await RelationshipService(self.db).apply_pointer_change(contact, contact.company_id, actor_id=actor.id)
        await self.audit_log.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="contact", resource_id=contact.id,
        )
        await ActivityRepository(self.db).record(
            organization_id=organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_CREATED,
            contact_id=contact.id, company_id=contact.company_id, summary=f"Contact created by {actor.full_name}",
        )
        await self.db.commit()
        await records_changed(self.db, organization_id, "contact", [contact.id], {"company_id"})
        await DuplicateService(self.db).detect_and_commit(organization_id, [contact.id])
        return await self.get(contact.id, organization_id)

    async def update(self, contact: Contact, *, payload: ContactUpdateRequest, actor: User) -> Contact:
        sent = payload.model_dump(exclude_unset=True)
        if "lifecycle_status" in sent and sent["lifecycle_status"] is None:
            raise ValidationError(errors={"lifecycle_status": ["Lifecycle status can't be empty."]})
        values = await self._clean(contact.organization_id, sent)
        merged = {
            "email_normalized": contact.email_normalized,
            "first_name": contact.first_name,
            "normalized_phone": contact.normalized_phone,
            **values,
        }
        self._check_identity(merged)
        new_email = values.get("email_normalized")
        if "email_normalized" in values and new_email and new_email != contact.email_normalized:
            await AcquisitionService(self.db).lock_organization(contact.organization_id)
            await self._ensure_email_free(contact.organization_id, new_email, exclude_id=contact.id)

        changes: dict[str, Any] = {}
        for key, value in values.items():
            if getattr(contact, key) != value:
                if key not in ("email_normalized", "normalized_phone"):
                    changes[key] = {"from": _jsonable(getattr(contact, key)), "to": _jsonable(value)}
                if key == "company_id":
                    await RelationshipService(self.db).apply_pointer_change(contact, value, actor_id=actor.id)
                setattr(contact, key, value)
        if changes:
            contact.updated_by = actor.id
            await self._record_update_activities(contact, changes, actor)
            apply_title_rules(contact, set(changes))
            await record_manual_edit(
                self.db, organization_id=contact.organization_id, record_type="contact", record_id=contact.id,
                values={k: getattr(contact, k) for k in changes}, actor_id=actor.id,
            )
            await self.audit_log.record(
                organization_id=contact.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="contact", resource_id=contact.id,
                changes=changes,
            )
            await self.db.commit()
            await records_changed(self.db, contact.organization_id, "contact", [contact.id], set(changes))
            if changes.keys() & {"first_name", "last_name", "phone", "email", "company_id"}:
                await DuplicateService(self.db).detect_and_commit(contact.organization_id, [contact.id])
        return await self.get(contact.id, contact.organization_id)

    async def archive(self, contact: Contact, *, actor: User) -> Contact:
        if contact.archived_at is None:
            contact.archived_at = datetime.now(timezone.utc)
            contact.updated_by = actor.id
            await self.audit_log.record(
                organization_id=contact.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.DELETE, resource_type="contact", resource_id=contact.id,
                changes={"archived": True},
            )
            await ActivityRepository(self.db).record(
                organization_id=contact.organization_id, actor_id=actor.id,
                activity_type=ActivityTypeEnum.CONTACT_ARCHIVED, contact_id=contact.id,
                summary=f"Archived by {actor.full_name}",
            )
            await self.db.commit()
        return await self.get(contact.id, contact.organization_id)

    async def restore(self, contact: Contact, *, actor: User) -> Contact:
        if contact.archived_at is not None:
            contact.archived_at = None
            contact.updated_by = actor.id
            await self.audit_log.record(
                organization_id=contact.organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.RESTORE, resource_type="contact", resource_id=contact.id,
            )
            await ActivityRepository(self.db).record(
                organization_id=contact.organization_id, actor_id=actor.id,
                activity_type=ActivityTypeEnum.CONTACT_RESTORED, contact_id=contact.id,
                summary=f"Restored by {actor.full_name}",
            )
            await self.db.commit()
        return await self.get(contact.id, contact.organization_id)

    async def export_csv(self, query: Select, *, actor: User, limit: int = 50_000) -> str:
        """CSV of the contacts `query` selects (CRM list export, decision 14:
        the route requires contacts.export). Cells that a spreadsheet would run
        as a formula are prefixed with a quote."""
        import csv
        import io

        columns = [
            "first_name", "last_name", "email", "phone", "job_title", "department", "seniority", "company",
            "lifecycle_status", "email_verification_status", "icp_score", "icp_band", "country", "linkedin_url",
            "owner_email", "source", "last_activity_at", "created_at",
        ]
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=columns)
        writer.writeheader()
        contacts = list(await self.db.scalars(
            query.options(selectinload(Contact.company)).order_by(Contact.created_at.desc(), Contact.id).limit(limit)
        ))
        owners = await self.owners(contacts)
        for c in contacts:
            owner = owners.get(c.owner_id) if c.owner_id else None
            row = {
                "first_name": c.first_name, "last_name": c.last_name, "email": c.email, "phone": c.phone,
                "job_title": c.job_title, "department": c.department, "seniority": c.seniority,
                "company": c.company.name if c.company else None, "lifecycle_status": c.lifecycle_status,
                "email_verification_status": c.email_verification_status, "icp_score": c.icp_score,
                "icp_band": c.icp_band, "country": c.country, "linkedin_url": c.linkedin_url,
                "owner_email": owner.email if owner else None, "source": c.source,
                "last_activity_at": c.last_activity_at.isoformat() if c.last_activity_at else None,
                "created_at": c.created_at.isoformat(),
            }
            writer.writerow({k: _csv_safe(v) for k, v in row.items()})
        if contacts:
            await self.audit_log.record(
                organization_id=contacts[0].organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.EXPORT, resource_type="contact", changes={"count": len(contacts)},
            )
            await self.db.commit()
        return buffer.getvalue()

    async def audit_history(
        self, contact: Contact, *, page: int = 1, page_size: int = 50,
    ) -> tuple[list[AuditLog], int]:
        """Audit entries for this contact and its company relationships."""
        from app.models.crm.relationships import ContactCompanyRelationship

        rel_ids = select(ContactCompanyRelationship.id).where(ContactCompanyRelationship.contact_id == contact.id)
        query = select(AuditLog).where(
            AuditLog.organization_id == contact.organization_id,
            or_(
                (AuditLog.resource_type == "contact") & (AuditLog.resource_id == contact.id),
                (AuditLog.resource_type == "contact_company_relationship") & (AuditLog.resource_id.in_(rel_ids)),
            ),
        )
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await self.db.scalars(
            query.order_by(AuditLog.created_at.desc(), AuditLog.id).offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    async def _record_update_activities(self, contact: Contact, changes: dict[str, Any], actor: User) -> None:
        activities = ActivityRepository(self.db)
        if "owner_id" in changes:
            owner = await self.db.get(User, contact.owner_id) if contact.owner_id else None
            owner_name = owner.full_name if owner else None
            await activities.record(
                organization_id=contact.organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.OWNER_CHANGED,
                contact_id=contact.id, summary=f"Owner changed to {owner_name}" if owner_name else "Owner removed",
                metadata={"from": changes["owner_id"]["from"], "to": changes["owner_id"]["to"]},
            )
        if "lifecycle_status" in changes:
            await activities.record(
                organization_id=contact.organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.STATUS_CHANGED,
                contact_id=contact.id,
                summary=f"Lifecycle {changes['lifecycle_status']['from']} → {changes['lifecycle_status']['to']}",
                metadata=changes["lifecycle_status"],
            )
        other = [k for k in changes if k not in ("owner_id", "lifecycle_status")]
        if other:
            await activities.record(
                organization_id=contact.organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_UPDATED,
                contact_id=contact.id, summary=f"Updated {', '.join(f.replace('_', ' ') for f in other)}",
                metadata={"fields": other},
            )

    # ─── Helpers ────────────────────────────────────────────────────────────

    async def _clean(self, organization_id: uuid.UUID, data: dict[str, Any]) -> dict[str, Any]:
        """Normalize the fields present in `data`; fields absent stay absent."""
        values: dict[str, Any] = {}
        for key in _TEXT_FIELDS:
            if key in data:
                values[key] = clean_text(data[key])
        if "phone" in values:
            values["normalized_phone"] = normalize_phone(values["phone"])
        if "email" in data:
            email = normalize_email(data["email"])
            if email is not None and not is_valid_email(email):
                raise ValidationError(errors={"email": ["Enter a valid email address."]})
            values["email"] = email
            values["email_normalized"] = email
        if "is_decision_maker" in data:
            values["is_decision_maker"] = data["is_decision_maker"]
        if "lifecycle_status" in data and data["lifecycle_status"] is not None:
            values["lifecycle_status"] = data["lifecycle_status"]
        if "company_id" in data:
            values["company_id"] = await self._org_company(organization_id, data["company_id"])
        if "owner_id" in data:
            values["owner_id"] = await self._org_user(organization_id, data["owner_id"])
        return values

    @staticmethod
    def _check_identity(values: dict[str, Any]) -> None:
        if values.get("email_normalized"):
            return
        if values.get("first_name") and values.get("normalized_phone"):
            return
        message = "A contact needs an email, or a first name and a phone number."
        errors = {"email": [message]}
        if values.get("phone") and not values.get("normalized_phone"):
            errors["phone"] = ["Enter a phone number with 7 to 15 digits."]
        raise ValidationError(message, errors=errors)

    async def _ensure_email_free(
        self, organization_id: uuid.UUID, email: str, *, exclude_id: uuid.UUID | None = None
    ) -> None:
        query = select(Contact.id, Contact.archived_at).where(
            Contact.organization_id == organization_id,
            Contact.email_normalized == email,
            Contact.deleted_at.is_(None),
        )
        if exclude_id is not None:
            query = query.where(Contact.id != exclude_id)
        existing = (await self.db.execute(query)).first()
        if existing is None:
            return
        archived = existing.archived_at is not None
        message = (
            "An archived contact has this email. Restore it instead."
            if archived else "A contact with this email already exists."
        )
        raise ConflictError(
            message,
            errors={"email": [message]},
            meta={"existing_contact_id": str(existing.id), "existing_contact_archived": archived},
        )

    async def _org_company(self, organization_id: uuid.UUID, raw: str | None) -> uuid.UUID | None:
        if not raw:
            return None
        company_id = _parse_uuid(raw, "company_id")
        found = await self.db.scalar(
            select(Company.id).where(
                Company.id == company_id, Company.organization_id == organization_id,
                Company.deleted_at.is_(None),
            )
        )
        if found is None:
            raise ValidationError(errors={"company_id": ["Company not found in this organization."]})
        return found

    async def _org_user(self, organization_id: uuid.UUID, raw: str | None) -> uuid.UUID | None:
        if not raw:
            return None
        user_id = _parse_uuid(raw, "owner_id")
        found = await self.db.scalar(
            select(User.id).where(User.id == user_id, User.organization_id == organization_id)
        )
        if found is None:
            raise ValidationError(errors={"owner_id": ["User not found in this organization."]})
        return found


def _parse_uuid(raw: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise ValidationError(errors={field: ["Not a valid id."]}) from None


def _csv_safe(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _jsonable(value: Any) -> Any:
    return str(value) if isinstance(value, uuid.UUID) else value
