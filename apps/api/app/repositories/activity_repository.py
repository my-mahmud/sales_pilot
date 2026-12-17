import uuid
from datetime import datetime, timezone

from sqlalchemy import Select, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.crm.models import Activity, select_contact_for_lead, touch_last_activity_statement
from app.models.crm.relationships import ContactCompanyRelationship
from app.models.enums import ActivityTypeEnum


class ActivityRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def record(
        self,
        *,
        organization_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        activity_type: ActivityTypeEnum,
        lead_id: uuid.UUID | None = None,
        company_id: uuid.UUID | None = None,
        contact_id: uuid.UUID | None = None,
        summary: str | None = None,
        entity_type: str | None = None,
        entity_id: uuid.UUID | None = None,
        metadata: dict | None = None,
        occurred_at: datetime | None = None,
        idempotency_key: str | None = None,
    ) -> Activity | None:
        """Insert one timeline event. With an `idempotency_key`, a second event
        with the same key in the organization is dropped and None is returned
        (ACT-07). `contact_id` defaults to the lead's contact."""
        value = activity_type.value if isinstance(activity_type, ActivityTypeEnum) else str(activity_type)
        if idempotency_key is None:
            activity = Activity(
                organization_id=organization_id, lead_id=lead_id, company_id=company_id, contact_id=contact_id,
                actor_id=actor_id, activity_type=value, summary=summary[:512] if summary else summary,
                entity_type=entity_type, entity_id=entity_id, metadata_=metadata, occurred_at=occurred_at,
            )
            self.db.add(activity)
            await self.db.flush()
            return activity

        # Core insert (ON CONFLICT DO NOTHING) skips the ORM insert hooks, so do
        # their two jobs here.
        if contact_id is None and lead_id is not None:
            contact_id = await self.db.scalar(select_contact_for_lead(lead_id))
        occurred = occurred_at or datetime.now(timezone.utc)
        statement = (
            pg_insert(Activity.__table__)
            .values(
                id=uuid.uuid4(), organization_id=organization_id, lead_id=lead_id, company_id=company_id,
                contact_id=contact_id, actor_id=actor_id, activity_type=value,
                summary=summary[:512] if summary else summary, entity_type=entity_type, entity_id=entity_id,
                metadata=metadata, occurred_at=occurred, idempotency_key=idempotency_key[:200],
            )
            .on_conflict_do_nothing(
                index_elements=["organization_id", "idempotency_key"],
                index_where=text("idempotency_key IS NOT NULL"),
            )
            .returning(Activity.__table__.c.id)
        )
        new_id = (await self.db.execute(statement)).scalar_one_or_none()
        if new_id is None:
            return None
        if contact_id is not None:
            await self.db.execute(touch_last_activity_statement([contact_id], occurred))
        return await self.db.get(Activity, new_id)

    # ─── Timelines ─────────────────────────────────────────────────────────

    async def _page(
        self, query: Select, *, page: int, page_size: int, types: list[str] | None = None
    ) -> tuple[list[Activity], int]:
        if types:
            query = query.where(Activity.activity_type.in_(types))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        result = await self.db.scalars(
            query.options(selectinload(Activity.actor))
            .order_by(Activity.occurred_at.desc(), Activity.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(result), total

    async def list_for_lead(
        self, lead_id: uuid.UUID, *, page: int = 1, page_size: int = 50
    ) -> tuple[list[Activity], int]:
        return await self._page(select(Activity).where(Activity.lead_id == lead_id), page=page, page_size=page_size)

    async def list_for_contact(
        self, organization_id: uuid.UUID, contact_id: uuid.UUID, *, page: int = 1, page_size: int = 50,
        types: list[str] | None = None,
    ) -> tuple[list[Activity], int]:
        query = select(Activity).where(Activity.organization_id == organization_id, Activity.contact_id == contact_id)
        return await self._page(query, page=page, page_size=page_size, types=types)

    async def list_for_company(
        self, company_id: uuid.UUID, *, page: int = 1, page_size: int = 50,
        types: list[str] | None = None, organization_id: uuid.UUID | None = None, include_contacts: bool = False,
    ) -> tuple[list[Activity], int]:
        """Company timeline. With `include_contacts`, events of contacts that
        currently work with the company are included too (B2B view)."""
        condition = Activity.company_id == company_id
        if include_contacts and organization_id is not None:
            current_contacts = select(ContactCompanyRelationship.contact_id).where(
                ContactCompanyRelationship.organization_id == organization_id,
                ContactCompanyRelationship.company_id == company_id,
                ContactCompanyRelationship.ended_at.is_(None),
                ContactCompanyRelationship.deleted_at.is_(None),
            )
            condition = or_(condition, Activity.contact_id.in_(current_contacts))
        query = select(Activity).where(condition)
        if organization_id is not None:
            query = query.where(Activity.organization_id == organization_id)
        return await self._page(query, page=page, page_size=page_size, types=types)

    async def list_for_organization(
        self, organization_id: uuid.UUID, *, page: int = 1, page_size: int = 20
    ) -> tuple[list[Activity], int]:
        """Org-wide activity feed for the module 12 dashboard's "Recent
        activity" widget — a small, indexed, LIMIT-bounded read (not a
        cross-table aggregate scan), so it's fine to read live rather than
        through the Metric pre-aggregation layer."""
        return await self._page(
            select(Activity).where(Activity.organization_id == organization_id), page=page, page_size=page_size,
        )
