"""
Saved dynamic segments (SEG-03..08).

Rules are validated on every write (422 on unknown field/operator). The
stored count is a cache refreshed on save and on preview; membership itself
is always evaluated live (CRM decision 11), so a contact edit shows up on the
next preview with no manual step (SEG-07).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import ConflictError, NotFoundError
from app.models.crm.audiences import ContactList, Segment
from app.models.crm.models import Contact
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.schemas.audiences import SegmentMatchResponse, SegmentResponse, UserRef
from app.services.segments import evaluator
from app.services.segments.rules import Group, parse_rules, referenced_ids, summarize

MAX_SEGMENTS_FOR_CONTACT = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


def canonical(group: Group) -> dict[str, Any]:
    """The validated rules, normalized (stored form)."""
    def node(item: Any) -> dict[str, Any]:
        if isinstance(item, Group):
            return {"op": item.op, "conditions": [node(c) for c in item.children]}
        value = item.value
        if isinstance(value, list):
            value = [str(v) if isinstance(v, uuid.UUID) else v for v in value]
        elif isinstance(value, uuid.UUID):
            value = str(value)
        return {"field": item.spec.key, "operator": item.operator, "value": value}
    return node(group)


class SegmentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def names_for(self, organization_id: uuid.UUID, group: Group) -> dict[str, str]:
        """Display names for the users and lists a rule set mentions."""
        users, lists = referenced_ids(group)
        names: dict[str, str] = {}
        if users:
            for uid, name, email in (await self.db.execute(
                select(User.id, func.concat_ws(" ", User.first_name, User.last_name), User.email).where(User.id.in_(users), User.organization_id == organization_id)
            )).all():
                names[str(uid)] = name or email
        if lists:
            for lid, name in (await self.db.execute(
                select(ContactList.id, ContactList.name).where(
                    ContactList.id.in_(lists), ContactList.organization_id == organization_id,
                )
            )).all():
                names[str(lid)] = name
        return names

    async def summary(self, organization_id: uuid.UUID, group: Group) -> str:
        return summarize(group, await self.names_for(organization_id, group))

    # ─── Read ────────────────────────────────────────────────────────────

    async def get(self, organization_id: uuid.UUID, segment_id: uuid.UUID) -> Segment:
        row = await self.db.scalar(select(Segment).where(
            Segment.id == segment_id, Segment.organization_id == organization_id, Segment.deleted_at.is_(None),
        ))
        if row is None:
            raise NotFoundError("Segment not found.")
        return row

    async def list(
        self, organization_id: uuid.UUID, *, search: str | None = None, include_archived: bool = False,
        page: int = 1, page_size: int = 25,
    ) -> tuple[list[SegmentResponse], int]:
        query = select(Segment).where(Segment.organization_id == organization_id, Segment.deleted_at.is_(None))
        if not include_archived:
            query = query.where(Segment.archived_at.is_(None))
        if search and search.strip():
            query = query.where(func.lower(Segment.name).like(f"%{search.strip().lower()}%"))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = list(await self.db.scalars(
            query.order_by(Segment.created_at.desc(), Segment.id).offset((page - 1) * page_size).limit(page_size)
        ))
        return [await self.serialize(r) for r in rows], total

    async def serialize(self, row: Segment) -> SegmentResponse:
        group = parse_rules(row.rules)
        owner = None
        if row.owner_id:
            user = await self.db.get(User, row.owner_id)
            if user is not None:
                owner = UserRef(id=str(user.id), full_name=user.full_name or user.email)
        return SegmentResponse(
            id=str(row.id), name=row.name, description=row.description, rules=row.rules,
            summary=await self.summary(row.organization_id, group), version=row.version, last_count=row.last_count,
            last_evaluated_at=row.last_evaluated_at, owner=owner, archived_at=row.archived_at,
            created_at=row.created_at, updated_at=row.updated_at,
        )

    # ─── Write ───────────────────────────────────────────────────────────

    async def create(
        self, organization_id: uuid.UUID, *, name: str, description: str | None, rules: dict[str, Any], actor: User,
    ) -> Segment:
        group = parse_rules(rules)
        await self._check_lists(organization_id, group)
        row = Segment(
            organization_id=organization_id, name=name, description=description, rules=canonical(group), version=1,
            owner_id=actor.id, created_by=actor.id, updated_by=actor.id,
        )
        self.db.add(row)
        await self._flush_unique()
        await self._refresh_count(row, group, actor)
        await self._audit(actor, AuditActionEnum.CREATE, row, {"name": name, "rules": row.rules})
        await self.db.commit()
        await self.db.refresh(row)
        return row

    async def update(self, row: Segment, *, values: dict[str, Any], actor: User) -> Segment:
        changes: dict[str, Any] = {}
        if values.get("name") and values["name"] != row.name:
            changes["name"] = {"from": row.name, "to": values["name"]}
            row.name = values["name"]
        if "description" in values and values["description"] != row.description:
            changes["description"] = {"from": row.description, "to": values["description"]}
            row.description = values["description"]
        group: Group | None = None
        if values.get("rules") is not None:
            group = parse_rules(values["rules"])
            await self._check_lists(row.organization_id, group)
            rules = canonical(group)
            if rules != row.rules:
                changes["rules"] = {"from": row.rules, "to": rules}
                row.rules = rules
                row.version += 1
        if values.get("archived") is not None:
            archived = bool(values["archived"])
            if archived != (row.archived_at is not None):
                row.archived_at = _now() if archived else None
                changes["archived"] = {"from": not archived, "to": archived}
        if changes:
            row.updated_by = actor.id
            await self._flush_unique()
            if "rules" in changes and group is not None:
                await self._refresh_count(row, group, actor)
            await self._audit(actor, AuditActionEnum.UPDATE, row, changes)
            await self.db.commit()
            await self.db.refresh(row)
        return row

    async def delete(self, row: Segment, *, actor: User) -> None:
        row.deleted_at = _now()
        row.updated_by = actor.id
        await self._audit(actor, AuditActionEnum.DELETE, row, {"name": row.name})
        await self.db.commit()

    # ─── Evaluate ────────────────────────────────────────────────────────

    async def preview_saved(self, row: Segment, actor: User, *, page: int, page_size: int) -> tuple[evaluator.PreviewResult, str]:
        group = parse_rules(row.rules)
        result = await evaluator.preview(self.db, actor, group, page=page, page_size=page_size)
        row.last_count, row.last_evaluated_at = result.count, _now()
        await self.db.commit()
        await self.db.refresh(row)
        return result, await self.summary(row.organization_id, group)

    async def preview_rules(self, organization_id: uuid.UUID, rules: dict[str, Any], actor: User, *, page: int, page_size: int):
        group = parse_rules(rules)
        await self._check_lists(organization_id, group)
        result = await evaluator.preview(self.db, actor, group, page=page, page_size=page_size)
        return result, await self.summary(organization_id, group)

    async def explain(self, row: Segment, actor: User, contact_id: uuid.UUID) -> dict[str, Any]:
        group = parse_rules(row.rules)
        names = await self.names_for(row.organization_id, group)
        result = await evaluator.explain(self.db, actor, group, contact_id, names)
        return {"segment_id": str(row.id), "segment_version": row.version, **result}

    async def segments_for_contact(self, actor: User, contact_id: uuid.UUID) -> list[SegmentMatchResponse]:
        """Saved, non-archived segments this contact currently matches."""
        contact = await self.db.scalar(select(Contact.id).where(
            Contact.id == contact_id, Contact.organization_id == actor.organization_id, Contact.deleted_at.is_(None),
        ))
        if contact is None:
            raise NotFoundError("Contact not found.")
        rows = list(await self.db.scalars(
            select(Segment).where(
                Segment.organization_id == actor.organization_id, Segment.deleted_at.is_(None),
                Segment.archived_at.is_(None),
            ).order_by(Segment.name).limit(MAX_SEGMENTS_FOR_CONTACT)
        ))
        out: list[SegmentMatchResponse] = []
        for row in rows:
            group = parse_rules(row.rules)
            if await evaluator.matches(self.db, actor, group, contact_id):
                out.append(SegmentMatchResponse(id=str(row.id), name=row.name, summary=await self.summary(row.organization_id, group)))
        return out

    # ─── Helpers ─────────────────────────────────────────────────────────

    async def _refresh_count(self, row: Segment, group: Group, actor: User) -> None:
        result = await evaluator.preview(self.db, actor, group, page=1, page_size=1, kind="save")
        row.last_count, row.last_evaluated_at = result.count, _now()

    async def _check_lists(self, organization_id: uuid.UUID, group: Group) -> None:
        """A rule may only name lists of this organization (no cross-tenant probing)."""
        from app.exceptions.errors import RuleValidationError

        _users, lists = referenced_ids(group)
        if not lists:
            return
        found = set(await self.db.scalars(select(ContactList.id).where(
            ContactList.id.in_(lists), ContactList.organization_id == organization_id, ContactList.deleted_at.is_(None),
        )))
        if missing := lists - found:
            raise RuleValidationError(errors={"rules": [f"Unknown list {m}." for m in sorted(map(str, missing))]})

    async def _flush_unique(self) -> None:
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError("A segment with this name already exists.", errors={"name": ["Pick another name."]}) from exc

    async def _audit(self, actor: User, action: AuditActionEnum, row: Segment, changes: dict[str, Any]) -> None:
        await AuditLogRepository(self.db).record(
            organization_id=row.organization_id, actor_id=actor.id, actor_email=actor.email, action=action,
            resource_type="segment", resource_id=row.id, changes=changes,
        )
