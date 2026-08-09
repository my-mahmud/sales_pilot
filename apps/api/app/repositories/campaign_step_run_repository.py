"""
Persistence for `CampaignStepRun` — the autonomous campaign engine's job-state
table.

The one method worth reading carefully is `claim`: it is what makes "never
send the same sequence step twice" a database guarantee rather than a hope.
Everything else here is ordinary CRUD/aggregation.
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.campaigns.models import CampaignStepRun, SequenceStep
from app.models.enums import TERMINAL_STEP_RUN_STATUSES, CampaignStepRunStatusEnum

_LOAD_OPTIONS = (
    selectinload(CampaignStepRun.lead),
    selectinload(CampaignStepRun.sequence_step),
    selectinload(CampaignStepRun.email),
)


class CampaignStepRunRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def get_by_id(self, run_id: uuid.UUID, organization_id: uuid.UUID) -> CampaignStepRun | None:
        return await self.db.scalar(
            select(CampaignStepRun)
            .options(*_LOAD_OPTIONS)
            .where(CampaignStepRun.id == run_id, CampaignStepRun.organization_id == organization_id)
        )

    async def get_or_create(
        self,
        *,
        organization_id: uuid.UUID,
        campaign_id: uuid.UUID,
        campaign_lead_id: uuid.UUID,
        lead_id: uuid.UUID,
        step: SequenceStep,
        scheduled_at: datetime | None,
    ) -> CampaignStepRun:
        """Idempotent by `uq_campaign_step_run`. `ON CONFLICT DO NOTHING`
        followed by a re-select rather than a select-then-insert: two workers
        racing on the same (lead, step) both end up with the one row that
        actually exists, instead of one of them raising."""
        values = {
            "organization_id": organization_id,
            "campaign_id": campaign_id,
            "campaign_lead_id": campaign_lead_id,
            "lead_id": lead_id,
            "sequence_step_id": step.id,
            "step_order": step.step_order,
            "step_type": step.step_type,
            "status": CampaignStepRunStatusEnum.SCHEDULED.value,
            "scheduled_at": scheduled_at,
        }
        await self.db.execute(
            pg_insert(CampaignStepRun).values(**values).on_conflict_do_nothing(
                constraint="uq_campaign_step_run"
            )
        )
        await self.db.flush()
        run = await self.db.scalar(
            select(CampaignStepRun).where(
                CampaignStepRun.campaign_lead_id == campaign_lead_id,
                CampaignStepRun.sequence_step_id == step.id,
            )
        )
        assert run is not None  # the INSERT above guarantees the row exists
        return run

    async def claim(self, run: CampaignStepRun) -> bool:
        """Move a run into PROCESSING, returning False if it is already
        terminal or already being processed by someone else.

        The row is re-read `FOR UPDATE` (not trusted from the caller's
        identity map) so the status check and the status write happen inside
        one lock — that is the window a duplicate Celery delivery would
        otherwise slip through."""
        locked = await self.db.scalar(
            select(CampaignStepRun)
            .where(CampaignStepRun.id == run.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if locked is None or locked.status in TERMINAL_STEP_RUN_STATUSES:
            return False
        if locked.status in (
            CampaignStepRunStatusEnum.PROCESSING.value,
            CampaignStepRunStatusEnum.AI_PROCESSING.value,
            CampaignStepRunStatusEnum.SENDING.value,
        ):
            return False  # another worker holds this step
        locked.status = CampaignStepRunStatusEnum.PROCESSING.value
        locked.started_at = datetime.now(timezone.utc)
        locked.error_message = None
        await self.db.flush()
        return True

    async def update(self, run: CampaignStepRun, changes: dict[str, Any]) -> CampaignStepRun:
        for field, value in changes.items():
            setattr(run, field, value)
        await self.db.flush()
        return run

    async def get_by_email_id(self, email_id: uuid.UUID) -> CampaignStepRun | None:
        return await self.db.scalar(select(CampaignStepRun).where(CampaignStepRun.email_id == email_id))

    # ─── Monitoring reads ───────────────────────────────────────────────────────

    async def list_for_campaign(
        self,
        campaign_id: uuid.UUID,
        organization_id: uuid.UUID,
        *,
        status: list[str] | None = None,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[list[CampaignStepRun], int]:
        conditions = [
            CampaignStepRun.campaign_id == campaign_id,
            CampaignStepRun.organization_id == organization_id,
        ]
        if status:
            conditions.append(CampaignStepRun.status.in_(status))
        base = select(CampaignStepRun).where(and_(*conditions))
        total = await self.db.scalar(select(func.count()).select_from(base.subquery())) or 0
        rows = await self.db.scalars(
            base.options(*_LOAD_OPTIONS)
            # Newest activity first, with never-started rows (scheduled_at only)
            # ordered by when they are due — the natural reading order for a
            # live monitor.
            .order_by(
                func.coalesce(
                    CampaignStepRun.sent_at, CampaignStepRun.started_at, CampaignStepRun.scheduled_at,
                    CampaignStepRun.created_at,
                ).desc()
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(rows), total

    async def status_counts(self, campaign_id: uuid.UUID) -> dict[str, int]:
        rows = await self.db.execute(
            select(CampaignStepRun.status, func.count(CampaignStepRun.id))
            .where(CampaignStepRun.campaign_id == campaign_id)
            .group_by(CampaignStepRun.status)
        )
        return {status: count for status, count in rows.all()}

    async def last_activity_at(self, campaign_id: uuid.UUID) -> datetime | None:
        return await self.db.scalar(
            select(
                func.max(
                    func.coalesce(
                        CampaignStepRun.sent_at, CampaignStepRun.started_at, CampaignStepRun.updated_at
                    )
                )
            ).where(CampaignStepRun.campaign_id == campaign_id)
        )

    async def cancel_pending_for_campaign(self, campaign_id: uuid.UUID) -> int:
        """Used by campaign cancellation: everything not yet sent becomes
        CANCELLED, which also permanently blocks it from being re-claimed."""
        runs = await self.db.scalars(
            select(CampaignStepRun).where(
                CampaignStepRun.campaign_id == campaign_id,
                CampaignStepRun.status.not_in(TERMINAL_STEP_RUN_STATUSES),
            )
        )
        count = 0
        for run in runs:
            run.status = CampaignStepRunStatusEnum.CANCELLED.value
            count += 1
        await self.db.flush()
        return count
