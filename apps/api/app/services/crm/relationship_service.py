"""
Contact <-> company relationships (CRM-04, CRM-05, CRM-06; CRM decision 3).

A contact can work with many companies over time. Rules:
- At most one *current* (ended_at IS NULL) relationship per contact/company
  pair, and at most one current primary per contact. Both are enforced by
  partial unique indexes, so two requests racing still cannot break them.
- `contacts.company_id` is the current-primary pointer that older code reads.
  This service is the only place that changes it together with the
  relationships, and `sync_pointer` repairs a contact whose pointer was set
  elsewhere (an import, the enrichment company match, an older client).
- Ending a relationship keeps it as history; nothing here hard-deletes.
- A contact without a company is fine (B2C, CRM-03).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.exceptions.errors import ConflictError, NotFoundError, ValidationError
from app.models.crm.models import Company, Contact
from app.models.crm.relationships import ContactCompanyRelationship as Rel
from app.models.enums import ActivityTypeEnum, AuditActionEnum
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.schemas.crm import (
    RelationshipCompanyRef,
    RelationshipContactRef,
    RelationshipCreateRequest,
    RelationshipResponse,
    RelationshipUpdateRequest,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _current():
    return (Rel.ended_at.is_(None), Rel.deleted_at.is_(None))


class RelationshipService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.activities = ActivityRepository(db)
        self.audit = AuditLogRepository(db)

    # ─── Read ───────────────────────────────────────────────────────────

    async def list_for_contact(self, organization_id: uuid.UUID, contact: Contact) -> list[Rel]:
        await self.sync_pointer(contact)
        rows = await self.db.scalars(
            select(Rel).options(selectinload(Rel.company))
            .where(Rel.organization_id == organization_id, Rel.contact_id == contact.id, Rel.deleted_at.is_(None))
            .order_by(Rel.ended_at.is_not(None), Rel.is_primary.desc(), Rel.started_at.desc().nulls_last(), Rel.created_at.desc())
        )
        return list(rows)

    async def list_for_company(
        self, organization_id: uuid.UUID, company_id: uuid.UUID, *, include_ended: bool = False,
        search: str | None = None, page: int = 1, page_size: int = 25,
    ) -> tuple[list[Rel], int]:
        await self.sync_company_pointers(organization_id, company_id)
        query = (
            select(Rel).join(Contact, Contact.id == Rel.contact_id)
            .where(
                Rel.organization_id == organization_id, Rel.company_id == company_id,
                Rel.deleted_at.is_(None), Contact.deleted_at.is_(None),
            )
        )
        if not include_ended:
            query = query.where(Rel.ended_at.is_(None))
        if search and search.strip():
            pattern = f"%{search.strip().lower()}%"
            query = query.where(
                func.lower(func.concat_ws(" ", Contact.first_name, Contact.last_name, Contact.email, Contact.job_title)).like(pattern)
            )
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await self.db.scalars(
            query.options(selectinload(Rel.contact))
            .order_by(Rel.ended_at.is_not(None), Rel.is_primary.desc(), Contact.first_name, Rel.id)
            .offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    async def get(self, organization_id: uuid.UUID, relationship_id: uuid.UUID) -> Rel:
        rel = await self.db.scalar(
            select(Rel).options(selectinload(Rel.company), selectinload(Rel.contact))
            .where(Rel.id == relationship_id, Rel.organization_id == organization_id, Rel.deleted_at.is_(None))
            .execution_options(populate_existing=True)
        )
        if rel is None:
            raise NotFoundError("Relationship not found.")
        return rel

    # ─── Write ──────────────────────────────────────────────────────────

    async def add(
        self, organization_id: uuid.UUID, *, contact_id: uuid.UUID, company_id: uuid.UUID,
        payload: RelationshipCreateRequest, actor: User,
    ) -> Rel:
        contact = await self._contact(organization_id, contact_id)
        company = await self._company(organization_id, company_id)
        await self._lock(contact.id)
        await self.sync_pointer(contact)
        existing = await self.db.scalar(select(Rel).where(Rel.contact_id == contact.id, Rel.company_id == company.id, *_current()))
        if existing is not None:
            raise ConflictError(
                f"{contact.full_name} is already linked to {company.name}.",
                meta={"existing_relationship_id": str(existing.id)},
            )
        has_primary = await self._current_primary(contact.id) is not None
        make_primary = payload.is_primary if payload.is_primary is not None else not has_primary
        if make_primary:
            await self._demote_primary(contact.id)
        rel = Rel(
            organization_id=organization_id, contact_id=contact.id, company_id=company.id,
            relationship_type=payload.relationship_type, title=(payload.title or contact.job_title),
            is_primary=make_primary, started_at=payload.started_at or _now(),
            created_by=actor.id, updated_by=actor.id,
        )
        self.db.add(rel)
        await self.db.flush()
        if make_primary:
            contact.company_id = company.id
        await self.activities.record(
            organization_id=organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_LINKED,
            contact_id=contact.id, company_id=company.id,
            summary=f"{contact.full_name} linked to {company.name}" + (" (primary)" if make_primary else ""),
            entity_type="contact_company_relationship", entity_id=rel.id,
            metadata={"relationship_type": rel.relationship_type, "is_primary": make_primary},
        )
        await self.audit.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.CREATE, resource_type="contact_company_relationship", resource_id=rel.id,
            changes={"contact_id": str(contact.id), "company_id": str(company.id), "is_primary": make_primary},
        )
        await self.db.commit()
        await self._rescore(organization_id, contact.id)
        return await self.get(organization_id, rel.id)

    async def update(
        self, organization_id: uuid.UUID, relationship_id: uuid.UUID, *, payload: RelationshipUpdateRequest, actor: User,
    ) -> Rel:
        rel = await self.get(organization_id, relationship_id)
        await self._lock(rel.contact_id)
        sent = payload.model_dump(exclude_unset=True)
        changes: dict = {}
        if sent.get("relationship_type") and sent["relationship_type"] != rel.relationship_type:
            changes["relationship_type"] = {"from": rel.relationship_type, "to": sent["relationship_type"]}
            rel.relationship_type = sent["relationship_type"]
        if "title" in sent and sent["title"] != rel.title:
            changes["title"] = {"from": rel.title, "to": sent["title"]}
            rel.title = sent["title"]
        if "started_at" in sent and sent["started_at"] != rel.started_at:
            changes["started_at"] = {"from": _iso(rel.started_at), "to": _iso(sent["started_at"])}
            rel.started_at = sent["started_at"]
        if sent.get("ended_at") is not None and rel.ended_at is None:
            return await self.end(organization_id, relationship_id, actor=actor, ended_at=sent["ended_at"])
        if sent.get("is_primary") is True and not rel.is_primary:
            if rel.ended_at is not None:
                raise ValidationError(errors={"is_primary": ["An ended relationship can't be primary."]})
            await self._demote_primary(rel.contact_id)
            rel.is_primary = True
            await self.db.flush()
            await self._set_pointer(rel.contact_id, rel.company_id)
            changes["is_primary"] = {"from": False, "to": True}
        elif sent.get("is_primary") is False and rel.is_primary:
            rel.is_primary = False
            await self.db.flush()
            await self._set_pointer(rel.contact_id, await self._promote_next(rel.contact_id))
            changes["is_primary"] = {"from": True, "to": False}
        if changes:
            rel.updated_by = actor.id
            await self.activities.record(
                organization_id=organization_id, actor_id=actor.id,
                activity_type=ActivityTypeEnum.COMPANY_RELATIONSHIP_UPDATED,
                contact_id=rel.contact_id, company_id=rel.company_id,
                summary=f"Relationship with {rel.company.name} updated",
                entity_type="contact_company_relationship", entity_id=rel.id, metadata={"changes": changes},
            )
            await self.audit.record(
                organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="contact_company_relationship", resource_id=rel.id,
                changes=changes,
            )
            await self.db.commit()
            if "is_primary" in changes:
                await self._rescore(organization_id, rel.contact_id)
        return await self.get(organization_id, rel.id)

    async def end(
        self, organization_id: uuid.UUID, relationship_id: uuid.UUID, *, actor: User, ended_at: datetime | None = None,
    ) -> Rel:
        """End a current relationship (kept as history). If it was primary, the
        newest other current relationship becomes primary, or none."""
        rel = await self.get(organization_id, relationship_id)
        if rel.ended_at is not None:
            return rel
        await self._lock(rel.contact_id)
        was_primary = rel.is_primary
        rel.ended_at = ended_at or _now()
        rel.is_primary = False
        rel.updated_by = actor.id
        await self.db.flush()
        if was_primary:
            await self._set_pointer(rel.contact_id, await self._promote_next(rel.contact_id))
        await self.activities.record(
            organization_id=organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_UNLINKED,
            contact_id=rel.contact_id, company_id=rel.company_id,
            summary=f"{rel.contact.full_name} no longer linked to {rel.company.name}",
            entity_type="contact_company_relationship", entity_id=rel.id,
        )
        await self.audit.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="contact_company_relationship", resource_id=rel.id,
            changes={"ended_at": _iso(rel.ended_at), "was_primary": was_primary},
        )
        await self.db.commit()
        if was_primary:
            await self._rescore(organization_id, rel.contact_id)
        return await self.get(organization_id, rel.id)

    async def apply_pointer_change(self, contact: Contact, new_company_id: uuid.UUID | None, *, actor_id: uuid.UUID | None) -> None:
        """The contact form changed `company_id` (no commit here). The new
        company becomes the current primary; the previous primary stays a
        current, non-primary relationship. Clearing the company ends the
        primary relationship."""
        await self._lock(contact.id)
        primary = await self._current_primary(contact.id)
        if new_company_id is None:
            if primary is not None:
                primary.is_primary = False
                primary.ended_at = _now()
                primary.updated_by = actor_id
            await self.db.flush()
            return
        if primary is not None and primary.company_id == new_company_id:
            return
        await self._demote_primary(contact.id)
        existing = await self.db.scalar(select(Rel).where(Rel.contact_id == contact.id, Rel.company_id == new_company_id, *_current()))
        if existing is not None:
            existing.is_primary = True
            existing.updated_by = actor_id
        else:
            self.db.add(Rel(
                organization_id=contact.organization_id, contact_id=contact.id, company_id=new_company_id,
                relationship_type="employee", title=contact.job_title, is_primary=True, started_at=_now(),
                created_by=actor_id, updated_by=actor_id,
            ))
        await self.db.flush()

    async def sync_pointer(self, contact: Contact) -> None:
        """Make the relationships agree with `contacts.company_id` when another
        code path set the pointer without a relationship."""
        if contact.company_id is None:
            return
        primary = await self._current_primary(contact.id)
        if primary is not None and primary.company_id == contact.company_id:
            return
        await self.apply_pointer_change(contact, contact.company_id, actor_id=None)
        await self.db.commit()

    async def sync_company_pointers(self, organization_id: uuid.UUID, company_id: uuid.UUID) -> None:
        contacts = list(await self.db.scalars(
            select(Contact).where(
                Contact.organization_id == organization_id, Contact.company_id == company_id,
                Contact.deleted_at.is_(None),
                ~select(Rel.id).where(Rel.contact_id == Contact.id, Rel.company_id == company_id, Rel.is_primary, *_current()).exists(),
            ).limit(500)
        ))
        for contact in contacts:
            await self.sync_pointer(contact)

    # ─── Helpers ────────────────────────────────────────────────────────

    async def _lock(self, contact_id: uuid.UUID) -> None:
        """Serialize relationship changes per contact (primary swaps)."""
        await self.db.execute(select(Contact.id).where(Contact.id == contact_id).with_for_update())

    async def _current_primary(self, contact_id: uuid.UUID) -> Rel | None:
        return await self.db.scalar(select(Rel).where(Rel.contact_id == contact_id, Rel.is_primary, *_current()))

    async def _demote_primary(self, contact_id: uuid.UUID) -> None:
        await self.db.execute(
            update(Rel).where(Rel.contact_id == contact_id, Rel.is_primary, *_current())
            .values(is_primary=False).execution_options(synchronize_session="fetch")
        )

    async def _promote_next(self, contact_id: uuid.UUID) -> uuid.UUID | None:
        nxt = await self.db.scalar(
            select(Rel).where(Rel.contact_id == contact_id, *_current())
            .order_by(Rel.started_at.desc().nulls_last(), Rel.created_at.desc()).limit(1)
        )
        if nxt is None:
            return None
        nxt.is_primary = True
        await self.db.flush()
        return nxt.company_id

    async def _set_pointer(self, contact_id: uuid.UUID, company_id: uuid.UUID | None) -> None:
        await self.db.execute(
            update(Contact).where(Contact.id == contact_id).values(company_id=company_id)
            .execution_options(synchronize_session="fetch")
        )

    async def _contact(self, organization_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
        contact = await self.db.scalar(select(Contact).where(
            Contact.id == contact_id, Contact.organization_id == organization_id, Contact.deleted_at.is_(None),
        ))
        if contact is None:
            raise NotFoundError("Contact not found.")
        return contact

    async def _company(self, organization_id: uuid.UUID, company_id: uuid.UUID) -> Company:
        company = await self.db.scalar(select(Company).where(
            Company.id == company_id, Company.organization_id == organization_id, Company.deleted_at.is_(None),
        ))
        if company is None:
            raise NotFoundError("Company not found.")
        return company

    async def _rescore(self, organization_id: uuid.UUID, contact_id: uuid.UUID) -> None:
        from app.services.icp.triggers import records_changed

        await records_changed(self.db, organization_id, "contact", [contact_id], {"company_id"})


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def serialize_relationship(rel: Rel, *, with_company: bool = True, with_contact: bool = False) -> RelationshipResponse:
    company = rel.__dict__.get("company") if with_company else None
    contact = rel.__dict__.get("contact") if with_contact else None
    return RelationshipResponse(
        id=str(rel.id), contact_id=str(rel.contact_id), company_id=str(rel.company_id),
        relationship_type=rel.relationship_type, title=rel.title, is_primary=rel.is_primary,
        is_current=rel.ended_at is None, started_at=rel.started_at, ended_at=rel.ended_at, created_at=rel.created_at,
        company=RelationshipCompanyRef(id=str(company.id), name=company.name, domain=company.domain, industry=company.industry)
        if company is not None else None,
        contact=RelationshipContactRef(
            id=str(contact.id), full_name=contact.full_name, email=contact.email, job_title=contact.job_title,
            lifecycle_status=contact.lifecycle_status, email_verification_status=contact.email_verification_status,
            archived_at=contact.archived_at,
        ) if contact is not None else None,
    )
