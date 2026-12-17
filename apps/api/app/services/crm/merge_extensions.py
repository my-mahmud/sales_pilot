"""Rows owned by later phases that a contact merge must move (and an undo
must move back). Kept apart from merge_service.py so each phase adds its own
table here without touching the merge flow."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession


async def move_extra(
    db: AsyncSession, organization_id: uuid.UUID, survivor_id: uuid.UUID, merged_id: uuid.UUID,
) -> dict[str, list[str]]:
    from app.services.segments.lists import move_memberships

    return await move_memberships(db, organization_id, survivor_id, merged_id)


async def revert_extra(db: AsyncSession, organization_id: uuid.UUID, record, survivor_id: uuid.UUID, merged_id: uuid.UUID) -> dict[str, int]:
    from app.services.segments.lists import restore_memberships

    return await restore_memberships(db, organization_id, record, survivor_id, merged_id)
