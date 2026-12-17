"""
The audience contract (docs/crm/audience-contract.md, SEG-09): how another
module (campaigns, Phase 6) reads the contacts of a list or a segment.

    ref = AudienceRef("segment", segment_id)
    cursor = None
    while True:
        page = await audience_page(db, org_id, ref, after=cursor, limit=1000, actor=user)
        ...use page.contact_ids...
        if page.next_cursor is None:
            break
        cursor = page.next_cursor

* Pages are keyset-ordered by contact id, so a long read never skips or
  repeats a contact because of inserts elsewhere.
* Each call is live: a segment is evaluated against current data, a list
  reads its current members. A consumer that needs a frozen audience
  (snapshot campaigns) stores the ids it read.
* `actor` given: that user's visibility (SEG-10). `actor=None` is for system
  jobs with no user (ongoing enrollment): organization-wide visibility.
* Archived and deleted contacts are never part of an audience; neither is
  anything from another organization.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import ColumnElement, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import NotFoundError
from app.models.crm.audiences import ContactList, ContactListMembership, Segment
from app.models.crm.models import Contact
from app.models.identity.models import User
from app.services.segments.evaluator import audience_query, visible_contacts
from app.services.segments.rules import parse_rules

MAX_PAGE = 5000


@dataclass(frozen=True)
class AudienceRef:
    kind: Literal["list", "segment"]
    id: uuid.UUID


@dataclass
class AudiencePage:
    contact_ids: list[uuid.UUID]
    next_cursor: uuid.UUID | None
    #: Segment rules version read (None for lists); store it with a snapshot.
    segment_version: int | None


def _system_visibility(organization_id: uuid.UUID) -> ColumnElement[bool]:
    return and_(Contact.organization_id == organization_id, Contact.deleted_at.is_(None), Contact.archived_at.is_(None))


async def _ids_query(db: AsyncSession, organization_id: uuid.UUID, ref: AudienceRef, actor: User | None):
    visible = await visible_contacts(db, actor) if actor is not None else _system_visibility(organization_id)
    if ref.kind == "list":
        row = await db.scalar(select(ContactList).where(
            ContactList.id == ref.id, ContactList.organization_id == organization_id, ContactList.deleted_at.is_(None),
        ))
        if row is None:
            raise NotFoundError("List not found.")
        query = (
            select(Contact.id)
            .join(ContactListMembership, ContactListMembership.contact_id == Contact.id)
            .where(ContactListMembership.list_id == row.id, Contact.organization_id == organization_id, visible)
        )
        return query, None
    segment = await db.scalar(select(Segment).where(
        Segment.id == ref.id, Segment.organization_id == organization_id, Segment.deleted_at.is_(None),
    ))
    if segment is None:
        raise NotFoundError("Segment not found.")
    return audience_query(organization_id, parse_rules(segment.rules), visible, Contact.id), segment.version


async def audience_page(
    db: AsyncSession, organization_id: uuid.UUID, ref: AudienceRef, *, after: uuid.UUID | None = None,
    limit: int = 1000, actor: User | None = None,
) -> AudiencePage:
    limit = max(1, min(limit, MAX_PAGE))
    query, version = await _ids_query(db, organization_id, ref, actor)
    if after is not None:
        query = query.where(Contact.id > after)
    ids = list(await db.scalars(query.order_by(Contact.id).limit(limit + 1)))
    more = len(ids) > limit
    ids = ids[:limit]
    return AudiencePage(contact_ids=ids, next_cursor=ids[-1] if more else None, segment_version=version)


async def audience_count(
    db: AsyncSession, organization_id: uuid.UUID, ref: AudienceRef, *, actor: User | None = None,
) -> int:
    query, _version = await _ids_query(db, organization_id, ref, actor)
    return await db.scalar(select(func.count()).select_from(query.subquery())) or 0


async def contains(
    db: AsyncSession, organization_id: uuid.UUID, ref: AudienceRef, contact_id: uuid.UUID, *, actor: User | None = None,
) -> bool:
    """Is this contact in the audience right now? (send-time re-check for ongoing campaigns)."""
    query, _version = await _ids_query(db, organization_id, ref, actor)
    return await db.scalar(query.where(Contact.id == contact_id)) is not None
