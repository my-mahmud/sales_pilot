"""
Lead sources (scheduled Google Sheet sync) and import history.

All routes need `leads.import` — configuring an automatic source is the same
capability as uploading a CSV.
"""

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_permission
from app.database.session import get_db
from app.models.identity.models import User
from app.schemas.common import ApiResponse
from app.schemas.lead_sources import (
    ImportJobResponse,
    ImportRowResponse,
    LeadSourceCreateRequest,
    LeadSourceResponse,
    LeadSourceUpdateRequest,
    SheetPreviewRequest,
    SheetPreviewResponse,
    serialize_import_job,
    serialize_import_row,
    serialize_lead_source,
)
from app.services.crm.csv_import_service import CsvImportService
from app.services.crm.lead_source_service import LeadSourceService

router = APIRouter(tags=["lead-sources"])


def _dispatch_import(job_id: uuid.UUID) -> None:
    """Hand a queued CSV import to the worker. Module-level so tests can replace it."""
    from app.workers.import_tasks import enqueue_import

    enqueue_import(job_id)


def _dispatch_sync(job_id: uuid.UUID) -> None:
    """Hand a queued job to the worker. Module-level so tests can replace it."""
    from app.workers.lead_source_tasks import enqueue_sync

    enqueue_sync(job_id)


@router.get("/lead-sources", response_model=ApiResponse[list[LeadSourceResponse]])
async def list_lead_sources(
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[LeadSourceResponse]]:
    sources = await LeadSourceService(db).list_sources(user.organization_id)
    return ApiResponse(data=[serialize_lead_source(s) for s in sources])


@router.post("/lead-sources/preview", response_model=ApiResponse[SheetPreviewResponse])
async def preview_sheet(
    payload: SheetPreviewRequest,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[SheetPreviewResponse]:
    preview = await LeadSourceService(db).preview(payload.sheet_url)
    return ApiResponse(data=SheetPreviewResponse(**preview))


@router.post(
    "/lead-sources", response_model=ApiResponse[LeadSourceResponse], status_code=status.HTTP_201_CREATED
)
async def create_lead_source(
    payload: LeadSourceCreateRequest,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LeadSourceResponse]:
    source = await LeadSourceService(db).create(
        organization_id=user.organization_id, actor=user, name=payload.name,
        sheet_url=payload.sheet_url, column_mapping=payload.column_mapping,
        schedule_time=payload.schedule_time, timezone_name=payload.timezone, is_active=payload.is_active,
    )
    return ApiResponse(data=serialize_lead_source(source), message="Lead source created.")


@router.get("/lead-sources/{source_id}", response_model=ApiResponse[LeadSourceResponse])
async def get_lead_source(
    source_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LeadSourceResponse]:
    source = await LeadSourceService(db).get(user.organization_id, source_id)
    return ApiResponse(data=serialize_lead_source(source))


@router.patch("/lead-sources/{source_id}", response_model=ApiResponse[LeadSourceResponse])
async def update_lead_source(
    source_id: uuid.UUID,
    payload: LeadSourceUpdateRequest,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[LeadSourceResponse]:
    service = LeadSourceService(db)
    source = await service.get(user.organization_id, source_id)
    source = await service.update(source, actor=user, changes=payload.model_dump(exclude_unset=True))
    return ApiResponse(data=serialize_lead_source(source), message="Lead source updated.")


@router.delete("/lead-sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lead_source(
    source_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    service = LeadSourceService(db)
    source = await service.get(user.organization_id, source_id)
    await service.delete(source, actor=user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/lead-sources/{source_id}/run",
    response_model=ApiResponse[ImportJobResponse],
    status_code=status.HTTP_202_ACCEPTED,
)
async def run_lead_source_now(
    source_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ImportJobResponse]:
    service = LeadSourceService(db)
    source = await service.get(user.organization_id, source_id)
    job = await service.queue_run(source, trigger="run_now", actor_id=user.id)
    await db.commit()
    _dispatch_sync(job.id)
    return ApiResponse(data=serialize_import_job(job), message="Sync started.")


@router.get("/imports", response_model=ApiResponse[list[ImportJobResponse]])
async def list_imports(
    lead_source_id: uuid.UUID | None = Query(default=None),
    job_type: Literal["csv_import", "google_sheet_sync"] | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ImportJobResponse]]:
    jobs, total = await LeadSourceService(db).list_jobs(
        user.organization_id, source_id=lead_source_id, job_type=job_type, page=page, page_size=page_size
    )
    return ApiResponse(
        data=[serialize_import_job(j) for j in jobs],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.get("/imports/{job_id}", response_model=ApiResponse[ImportJobResponse])
async def get_import(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ImportJobResponse]:
    job = await LeadSourceService(db).get_job(user.organization_id, job_id)
    return ApiResponse(data=serialize_import_job(job))


@router.get("/imports/{job_id}/rows", response_model=ApiResponse[list[ImportRowResponse]])
async def list_import_rows(
    job_id: uuid.UUID,
    outcome: Literal["created", "skipped_duplicate", "failed"] | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[list[ImportRowResponse]]:
    service = LeadSourceService(db)
    job = await service.get_job(user.organization_id, job_id)
    rows, total = await service.list_rows(job, outcome=outcome, page=page, page_size=page_size)
    return ApiResponse(
        data=[serialize_import_row(r) for r in rows],
        meta={"page": page, "page_size": page_size, "total": total},
    )


@router.get("/imports/{job_id}/errors")
async def download_import_problems(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Failed and duplicate rows as CSV: reason first, then the original columns."""
    job = await LeadSourceService(db).get_job(user.organization_id, job_id)
    content = await CsvImportService(db).problem_rows_csv(job)
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="import-{job.id}-problems.csv"'},
    )


@router.post(
    "/imports/{job_id}/retry", response_model=ApiResponse[ImportJobResponse], status_code=status.HTTP_202_ACCEPTED
)
async def retry_import(
    job_id: uuid.UUID,
    user: User = Depends(require_permission("leads", "import")),
    db: AsyncSession = Depends(get_db),
) -> ApiResponse[ImportJobResponse]:
    """Continue a failed CSV import from the first row it didn't finish."""
    job = await LeadSourceService(db).get_job(user.organization_id, job_id)
    job = await CsvImportService(db).retry(job)
    _dispatch_import(job.id)
    return ApiResponse(data=serialize_import_job(job), message="Import queued again.")
