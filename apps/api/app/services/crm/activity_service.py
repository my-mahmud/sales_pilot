"""
Contact and company activity timeline (PRD 5.7, ACT-01 to ACT-07).

`ActivityService.record` is the single entry point for new events. It writes
through ActivityRepository, which:
- fills `contact_id` from the lead's contact when only a lead is given, so
  every existing email, reply and meeting event reaches the contact timeline;
- drops a second event with the same `idempotency_key` in the organization
  (ACT-07, enforced by a unique index);
- keeps `contacts.last_activity_at` current.

Activities are never updated or deleted here (append-only, ACT-07). Notes are
the one editable thing: the note row changes, its timeline events stay.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.models import Activity, Note
from app.models.enums import ActivityTypeEnum
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.note_repository import NoteRepository
from app.schemas.crm import ActivityCreateRequest, TimelineActivityResponse

_CALL_OUTCOMES = {
    "connected": "Connected", "voicemail": "Left voicemail", "no_answer": "No answer",
    "busy": "Busy", "wrong_number": "Wrong number", "other": "Other",
}


class ActivityService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.repo = ActivityRepository(db)
        self.notes = NoteRepository(db)

    async def record(
        self,
        *,
        organization_id: uuid.UUID,
        activity_type: ActivityTypeEnum,
        actor_id: uuid.UUID | None = None,
        contact_id: uuid.UUID | None = None,
        lead_id: uuid.UUID | None = None,
        company_id: uuid.UUID | None = None,
        summary: str | None = None,
        entity_type: str | None = None,
        entity_id: uuid.UUID | None = None,
        metadata: dict | None = None,
        occurred_at: datetime | None = None,
        idempotency_key: str | None = None,
    ) -> Activity | None:
        return await self.repo.record(
            organization_id=organization_id, actor_id=actor_id, activity_type=activity_type,
            lead_id=lead_id, company_id=company_id, contact_id=contact_id, summary=summary,
            entity_type=entity_type, entity_id=entity_id, metadata=metadata, occurred_at=occurred_at,
            idempotency_key=idempotency_key,
        )

    # ─── Manual notes and calls (ACT-03) ─────────────────────────────────

    async def log_manual(
        self,
        *,
        organization_id: uuid.UUID,
        payload: ActivityCreateRequest,
        actor: User,
        contact_id: uuid.UUID | None = None,
        company_id: uuid.UUID | None = None,
    ) -> Activity:
        """Add a note or a call to a contact's or a company's timeline."""
        key = f"manual:{actor.id}:{payload.idempotency_key}" if payload.idempotency_key else None
        if key is not None:
            existing = await self._by_key(organization_id, key)
            if existing is not None:
                return existing
        if payload.type == "note":
            note = await self.notes.create(
                organization_id=organization_id, author_id=actor.id, content=payload.content,
                is_pinned=payload.is_pinned, contact_id=contact_id, company_id=company_id if contact_id is None else None,
            )
            activity = await self.record(
                organization_id=organization_id, activity_type=ActivityTypeEnum.NOTE_ADDED, actor_id=actor.id,
                contact_id=contact_id, company_id=company_id, summary=f"Note added by {actor.full_name}",
                entity_type="note", entity_id=note.id, idempotency_key=key,
            )
        else:
            call = payload.call
            assert call is not None
            parts = [_CALL_OUTCOMES[call.outcome], "inbound call" if call.direction == "inbound" else "outbound call"]
            if call.duration_minutes:
                parts.append(f"{call.duration_minutes} min")
            activity = await self.record(
                organization_id=organization_id, activity_type=ActivityTypeEnum.CALL_LOGGED, actor_id=actor.id,
                contact_id=contact_id, company_id=company_id, summary=" · ".join(parts),
                metadata={
                    "direction": call.direction, "outcome": call.outcome,
                    "duration_minutes": call.duration_minutes, "notes": payload.content,
                },
                occurred_at=payload.occurred_at or datetime.now(timezone.utc), idempotency_key=key,
            )
        await self.db.commit()
        if activity is None:  # lost a race with the same key
            activity = await self._by_key(organization_id, key)  # type: ignore[arg-type]
        assert activity is not None
        return await self._reload(activity.id)

    # ─── Read ────────────────────────────────────────────────────────────

    async def contact_timeline(
        self, organization_id: uuid.UUID, contact_id: uuid.UUID, *, page: int, page_size: int,
        types: list[str] | None = None,
    ) -> tuple[list[TimelineActivityResponse], int]:
        rows, total = await self.repo.list_for_contact(
            organization_id, contact_id, page=page, page_size=page_size, types=types,
        )
        return await self.serialize(rows), total

    async def company_timeline(
        self, organization_id: uuid.UUID, company_id: uuid.UUID, *, page: int, page_size: int,
        types: list[str] | None = None, include_contacts: bool = False,
    ) -> tuple[list[TimelineActivityResponse], int]:
        rows, total = await self.repo.list_for_company(
            company_id, page=page, page_size=page_size, types=types,
            organization_id=organization_id, include_contacts=include_contacts,
        )
        return await self.serialize(rows), total

    async def serialize(self, rows: list[Activity]) -> list[TimelineActivityResponse]:
        note_ids = [a.entity_id for a in rows if a.entity_type == "note" and a.entity_id]
        notes: dict[uuid.UUID, str] = {}
        if note_ids:
            result = await self.db.execute(select(Note.id, Note.content).where(Note.id.in_(note_ids)))
            notes = {note_id: content for note_id, content in result.all()}
        return [serialize_activity(a, body=_body(a, notes)) for a in rows]

    async def _by_key(self, organization_id: uuid.UUID, key: str) -> Activity | None:
        return await self.db.scalar(
            select(Activity).where(Activity.organization_id == organization_id, Activity.idempotency_key == key)
        )

    async def _reload(self, activity_id: uuid.UUID) -> Activity:
        from sqlalchemy.orm import selectinload

        activity = await self.db.scalar(
            select(Activity).options(selectinload(Activity.actor))
            .where(Activity.id == activity_id).execution_options(populate_existing=True)
        )
        assert activity is not None
        return activity


def _body(activity: Activity, notes: dict[uuid.UUID, str]) -> str | None:
    if activity.entity_type == "note" and activity.entity_id:
        return notes.get(activity.entity_id)
    if activity.activity_type == ActivityTypeEnum.CALL_LOGGED.value:
        return (activity.metadata_ or {}).get("notes")
    return None


def serialize_activity(activity: Activity, *, body: str | None = None) -> TimelineActivityResponse:
    return TimelineActivityResponse(
        id=str(activity.id),
        activity_type=str(activity.activity_type),
        summary=activity.summary,
        actor_id=str(activity.actor_id) if activity.actor_id else None,
        actor_name=activity.actor.full_name if activity.actor_id and activity.actor else None,
        source="user" if activity.actor_id else "system",
        lead_id=str(activity.lead_id) if activity.lead_id else None,
        company_id=str(activity.company_id) if activity.company_id else None,
        contact_id=str(activity.contact_id) if activity.contact_id else None,
        entity_type=activity.entity_type,
        entity_id=str(activity.entity_id) if activity.entity_id else None,
        body=body,
        metadata=activity.metadata_,
        occurred_at=activity.occurred_at,
    )
