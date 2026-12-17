"""
Static contact lists (SEG-01, SEG-02).

* Add by ids runs in the request (up to 5,000 ids). Add from a segment is a
  `list_add_segment` CrmJob (202), evaluated with the requester's visibility.
* Adding is idempotent: an existing member is left alone (ON CONFLICT DO
  NOTHING) and counted as `already_members`.
* Every add/remove writes a `list_member_added` / `list_member_removed`
  activity on the contact's timeline. These are bookkeeping, so they are
  inserted without bumping `contacts.last_activity_at` (a segment on "last
  activity" should not change because someone tidied a list).

Importing this module registers the job handler (workers/crm_tasks.py).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import delete, func, insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import ConflictError, NotFoundError
from app.models.crm.audiences import ContactList, ContactListMembership, Segment
from app.models.crm.models import Activity, Contact
from app.models.crm.relationships import CrmJob
from app.models.enums import ActivityTypeEnum, AuditActionEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.schemas.audiences import ContactListMembershipResponse, ContactListResponse, ListAddResult, UserRef
from app.services.crm.crm_jobs import CrmJobService, register
from app.services.segments.evaluator import SEGMENT_DURATION, SEGMENT_EVALUATED, audience_query, visible_contacts
from app.services.segments.rules import parse_rules

_CHUNK = 1000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _chunks(items: list[Any], size: int = _CHUNK) -> Iterable[list[Any]]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


async def record_membership_activities(
    db: AsyncSession, organization_id: uuid.UUID, contact_ids: list[uuid.UUID], *, contact_list: ContactList,
    added: bool, actor_id: uuid.UUID | None, source: str = "manual",
) -> None:
    if not contact_ids:
        return
    now = _now()
    kind = ActivityTypeEnum.LIST_MEMBER_ADDED if added else ActivityTypeEnum.LIST_MEMBER_REMOVED
    summary = f"{'Added to' if added else 'Removed from'} list {contact_list.name}"[:512]
    for chunk in _chunks(contact_ids):
        await db.execute(insert(Activity.__table__), [
            {
                "id": uuid.uuid4(), "organization_id": organization_id, "contact_id": cid, "actor_id": actor_id,
                "activity_type": kind.value, "summary": summary, "entity_type": "contact_list",
                "entity_id": contact_list.id, "occurred_at": now, "created_at": now, "updated_at": now,
                "metadata": {"list_id": str(contact_list.id), "list_name": contact_list.name, "source": source},
            }
            for cid in chunk
        ])


class ContactListService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ─── Read ────────────────────────────────────────────────────────────

    async def get(self, organization_id: uuid.UUID, list_id: uuid.UUID) -> ContactList:
        row = await self.db.scalar(select(ContactList).where(
            ContactList.id == list_id, ContactList.organization_id == organization_id, ContactList.deleted_at.is_(None),
        ))
        if row is None:
            raise NotFoundError("List not found.")
        return row

    async def list(
        self, organization_id: uuid.UUID, *, search: str | None = None, include_archived: bool = False,
        page: int = 1, page_size: int = 25,
    ) -> tuple[list[ContactListResponse], int]:
        query = select(ContactList).where(ContactList.organization_id == organization_id, ContactList.deleted_at.is_(None))
        if not include_archived:
            query = query.where(ContactList.archived_at.is_(None))
        if search and search.strip():
            query = query.where(func.lower(ContactList.name).like(f"%{search.strip().lower()}%"))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = list(await self.db.scalars(
            query.order_by(ContactList.created_at.desc(), ContactList.id).offset((page - 1) * page_size).limit(page_size)
        ))
        return await self.serialize_many(rows), total

    async def member_counts(self, list_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        """Members that are live contacts (archived contacts still count; deleted ones do not)."""
        if not list_ids:
            return {}
        rows = await self.db.execute(
            select(ContactListMembership.list_id, func.count())
            .join(Contact, Contact.id == ContactListMembership.contact_id)
            .where(ContactListMembership.list_id.in_(list_ids), Contact.deleted_at.is_(None))
            .group_by(ContactListMembership.list_id)
        )
        return dict(rows.all())

    async def serialize_many(self, rows: list[ContactList]) -> list[ContactListResponse]:
        counts = await self.member_counts([r.id for r in rows])
        owners = await _users(self.db, {r.owner_id for r in rows if r.owner_id})
        return [
            ContactListResponse(
                id=str(r.id), name=r.name, description=r.description,
                owner=owners.get(r.owner_id) if r.owner_id else None, member_count=counts.get(r.id, 0),
                archived_at=r.archived_at, created_at=r.created_at, updated_at=r.updated_at,
            )
            for r in rows
        ]

    async def serialize(self, row: ContactList) -> ContactListResponse:
        return (await self.serialize_many([row]))[0]

    async def lists_for_contact(self, organization_id: uuid.UUID, contact_id: uuid.UUID) -> list[ContactListMembershipResponse]:
        rows = (await self.db.execute(
            select(ContactListMembership, ContactList)
            .join(ContactList, ContactList.id == ContactListMembership.list_id)
            .where(
                ContactListMembership.organization_id == organization_id,
                ContactListMembership.contact_id == contact_id,
                ContactList.deleted_at.is_(None),
            )
            .order_by(ContactListMembership.added_at.desc())
        )).all()
        users = await _users(self.db, {m.added_by for m, _ in rows if m.added_by})
        return [
            ContactListMembershipResponse(
                list_id=str(lst.id), list_name=lst.name, archived=lst.archived_at is not None, added_at=m.added_at,
                source=m.source, added_by=users.get(m.added_by) if m.added_by else None,
            )
            for m, lst in rows
        ]

    # ─── Write ───────────────────────────────────────────────────────────

    async def create(self, organization_id: uuid.UUID, *, name: str, description: str | None, actor: User) -> ContactList:
        row = ContactList(
            organization_id=organization_id, name=name, description=description, owner_id=actor.id,
            created_by=actor.id, updated_by=actor.id,
        )
        self.db.add(row)
        await self._flush_unique()
        await self._audit(actor, AuditActionEnum.CREATE, row, {"name": name})
        await self.db.commit()
        await self.db.refresh(row)
        return row

    async def update(self, row: ContactList, *, values: dict[str, Any], actor: User) -> ContactList:
        changes: dict[str, Any] = {}
        if "name" in values and values["name"] and values["name"] != row.name:
            changes["name"] = {"from": row.name, "to": values["name"]}
            row.name = values["name"]
        if "description" in values and values["description"] != row.description:
            changes["description"] = {"from": row.description, "to": values["description"]}
            row.description = values["description"]
        if values.get("archived") is not None:
            archived = bool(values["archived"])
            if archived != (row.archived_at is not None):
                row.archived_at = _now() if archived else None
                changes["archived"] = {"from": not archived, "to": archived}
        if changes:
            row.updated_by = actor.id
            await self._flush_unique()
            await self._audit(actor, AuditActionEnum.UPDATE, row, changes)
            await self.db.commit()
            await self.db.refresh(row)
        return row

    async def delete(self, row: ContactList, *, actor: User) -> None:
        row.deleted_at = _now()
        row.updated_by = actor.id
        await self._audit(actor, AuditActionEnum.DELETE, row, {"name": row.name})
        await self.db.commit()

    async def add_contacts(self, row: ContactList, contact_ids: list[uuid.UUID], *, actor: User) -> ListAddResult:
        unique = list(dict.fromkeys(contact_ids))
        visible = await visible_contacts(self.db, actor)
        allowed = list(await self.db.scalars(select(Contact.id).where(
            Contact.organization_id == row.organization_id, visible, Contact.id.in_(unique),
        ))) if unique else []
        added = await self._insert(row, allowed, actor_id=actor.id, source="manual")
        await record_membership_activities(
            self.db, row.organization_id, added, contact_list=row, added=True, actor_id=actor.id,
        )
        if added:
            await self._audit(actor, AuditActionEnum.UPDATE, row, {"members_added": len(added)})
        await self.db.commit()
        return ListAddResult(added=len(added), already_members=len(allowed) - len(added), skipped=len(unique) - len(allowed))

    async def start_add_segment(
        self, row: ContactList, segment: Segment, *, actor: User, idempotency_key: str | None,
    ) -> CrmJob:
        jobs = CrmJobService(self.db)
        job = await jobs.create(
            row.organization_id, "list_add_segment",
            params={"list_id": str(row.id), "segment_id": str(segment.id), "segment_version": segment.version},
            actor=actor, idempotency_key=f"list_add_segment:{row.id}:{idempotency_key}" if idempotency_key else None,
            total=segment.last_count or 0,
        )
        return job

    async def remove_contact(self, row: ContactList, contact_id: uuid.UUID, *, actor: User) -> None:
        removed = await self.db.scalar(
            delete(ContactListMembership)
            .where(ContactListMembership.list_id == row.id, ContactListMembership.contact_id == contact_id)
            .returning(ContactListMembership.contact_id)
        )
        if removed is None:
            raise NotFoundError("This contact is not in the list.")
        await record_membership_activities(
            self.db, row.organization_id, [contact_id], contact_list=row, added=False, actor_id=actor.id,
        )
        await self._audit(actor, AuditActionEnum.UPDATE, row, {"member_removed": str(contact_id)})
        await self.db.commit()

    async def _insert(
        self, row: ContactList, contact_ids: list[uuid.UUID], *, actor_id: uuid.UUID | None, source: str,
        source_ref: str | None = None,
    ) -> list[uuid.UUID]:
        added: list[uuid.UUID] = []
        for chunk in _chunks(contact_ids):
            result = await self.db.execute(
                pg_insert(ContactListMembership)
                .values([
                    {
                        "organization_id": row.organization_id, "list_id": row.id, "contact_id": cid,
                        "added_by": actor_id, "source": source, "source_ref": source_ref,
                    }
                    for cid in chunk
                ])
                .on_conflict_do_nothing(index_elements=["list_id", "contact_id"])
                .returning(ContactListMembership.contact_id)
            )
            added.extend(result.scalars().all())
        return added

    async def _flush_unique(self) -> None:
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError("A list with this name already exists.", errors={"name": ["Pick another name."]}) from exc

    async def _audit(self, actor: User, action: AuditActionEnum, row: ContactList, changes: dict[str, Any]) -> None:
        await AuditLogRepository(self.db).record(
            organization_id=row.organization_id, actor_id=actor.id, actor_email=actor.email, action=action,
            resource_type="contact_list", resource_id=row.id, changes=changes,
        )


async def _users(db: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, UserRef]:
    if not ids:
        return {}
    rows = await db.execute(select(User.id, func.concat_ws(" ", User.first_name, User.last_name)).where(User.id.in_(ids)))
    return {uid: UserRef(id=str(uid), full_name=name or "") for uid, name in rows.all()}


# ─── Merge support (merge_extensions.py) ──────────────────────────────────────


async def move_memberships(
    db: AsyncSession, organization_id: uuid.UUID, survivor_id: uuid.UUID, merged_id: uuid.UUID,
) -> dict[str, list[str]]:
    """Move the merged contact's memberships to the survivor. Where the survivor
    is already in the list the merged contact's row is dropped (its list id is
    kept so an undo can put it back)."""
    shared = select(ContactListMembership.list_id).where(ContactListMembership.contact_id == survivor_id)
    dropped = list((await db.execute(
        delete(ContactListMembership)
        .where(
            ContactListMembership.organization_id == organization_id,
            ContactListMembership.contact_id == merged_id,
            ContactListMembership.list_id.in_(shared),
        )
        .returning(ContactListMembership.list_id)
    )).scalars())
    moved = list((await db.execute(
        ContactListMembership.__table__.update()
        .where(
            ContactListMembership.__table__.c.organization_id == organization_id,
            ContactListMembership.__table__.c.contact_id == merged_id,
        )
        .values(contact_id=survivor_id)
        .returning(ContactListMembership.__table__.c.id)
    )).scalars())
    return {"list_memberships": [str(i) for i in moved], "list_memberships_dropped": [str(i) for i in dropped]}


async def restore_memberships(db: AsyncSession, organization_id: uuid.UUID, record, survivor_id: uuid.UUID, merged_id: uuid.UUID) -> dict[str, int]:
    ids = record.moved_ids or {}
    moved = [uuid.UUID(i) for i in ids.get("list_memberships", [])]
    restored = 0
    if moved:
        result = await db.execute(
            ContactListMembership.__table__.update()
            .where(
                ContactListMembership.__table__.c.organization_id == organization_id,
                ContactListMembership.__table__.c.id.in_(moved),
                ContactListMembership.__table__.c.contact_id == survivor_id,
            )
            .values(contact_id=merged_id)
        )
        restored += result.rowcount or 0
    dropped = [uuid.UUID(i) for i in ids.get("list_memberships_dropped", [])]
    live = list(await db.scalars(select(ContactList.id).where(
        ContactList.organization_id == organization_id, ContactList.id.in_(dropped),
    ))) if dropped else []
    if live:
        result = await db.execute(
            pg_insert(ContactListMembership)
            .values([
                {"organization_id": organization_id, "list_id": lid, "contact_id": merged_id, "source": "merge"}
                for lid in live
            ])
            .on_conflict_do_nothing(index_elements=["list_id", "contact_id"])
        )
        restored += result.rowcount or 0
    return {"list_memberships": restored}


# ─── Job: add a segment's contacts to a list ──────────────────────────────────


@register("list_add_segment")
async def _list_add_segment(db: AsyncSession, job: CrmJob) -> dict:
    import time

    started = time.perf_counter()
    params = job.params or {}
    service = ContactListService(db)
    row = await service.get(job.organization_id, uuid.UUID(params["list_id"]))
    segment = await db.scalar(select(Segment).where(
        Segment.id == uuid.UUID(params["segment_id"]), Segment.organization_id == job.organization_id,
        Segment.deleted_at.is_(None),
    ))
    if segment is None:
        raise NotFoundError("Segment not found.")
    actor = await db.get(User, job.requested_by) if job.requested_by else None
    if actor is None:
        raise NotFoundError("The person who started this job no longer exists.")

    group = parse_rules(segment.rules)
    visible = await visible_contacts(db, actor)
    cap = get_settings().segment_max_rows
    ids = list(await db.scalars(
        audience_query(job.organization_id, group, visible, Contact.id).order_by(Contact.id).limit(cap + 1)
    ))
    capped = len(ids) > cap
    ids = ids[:cap]
    job.total = len(ids)
    await CrmJobService(db).heartbeat(job, processed=0)

    added: list[uuid.UUID] = []
    for index, chunk in enumerate(_chunks(ids, 5000)):
        new = await service._insert(row, chunk, actor_id=actor.id, source="segment", source_ref=str(segment.id))
        await record_membership_activities(
            db, job.organization_id, new, contact_list=row, added=True, actor_id=actor.id, source="segment",
        )
        added.extend(new)
        await CrmJobService(db).heartbeat(job, processed=min((index + 1) * 5000, len(ids)))

    await service._audit(actor, AuditActionEnum.UPDATE, row, {"members_added": len(added), "segment_id": str(segment.id)})
    await db.commit()
    SEGMENT_EVALUATED.add(1, {"kind": "list_add"})
    SEGMENT_DURATION.record((time.perf_counter() - started) * 1000, {"kind": "list_add"})
    return {
        "matched": len(ids), "added": len(added), "already_members": len(ids) - len(added), "capped": capped,
        "segment_version": segment.version,
    }

