import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from app.core.telemetry import setup_logging, setup_telemetry, telemetry_enabled

# Before anything below creates a database engine (app.database.session does it at import).
setup_logging()
setup_telemetry("api")

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from opentelemetry import trace  # noqa: E402

from app.agents.base import bootstrap_checkpoint_tables  # noqa: E402
from app.api.v1.router import router  # noqa: E402
from app.api.v1.ws_ai_jobs import router as ws_ai_jobs_router  # noqa: E402
from app.core.asyncio_compat import ensure_selector_event_loop_policy  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.database.base import Base  # noqa: E402,F401
from app.database.session import engine  # noqa: E402,F401
from app.exceptions.handlers import register_exception_handlers  # noqa: E402

# The AI LangGraph engine's Postgres checkpointer needs a selector-based loop
# on Windows. This only bites when the loop doesn't exist yet at import time —
# i.e. `python -m app` and pytest, which import this module first. Under the
# bare `uvicorn app.main:app` CLI it's a no-op (uvicorn imports the app from
# *inside* its already-running loop), which is why nothing in the API's own
# startup path may depend on the policy — see `bootstrap_checkpoint_tables`.
ensure_selector_event_loop_policy()

settings = get_settings()


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    # Must run once, at true cold start, before this process ever opens a
    # transaction that could conflict with it — see `bootstrap_checkpoint_tables`'s
    # docstring for why this can't happen lazily inside a job execution.
    await bootstrap_checkpoint_tables()
    yield


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    docs_url="/docs" if settings.environment != "production" else None,
    lifespan=_lifespan,
)

# Serves uploaded logos/attachments when storage_backend="local" (see
# app/services/storage_service.py). Not under api_v1_prefix — media is
# static content, not a versioned API. With storage_backend="s3", files are
# served directly from S3 (public logos) or via presigned URLs
# (private attachments), so there's nothing local to mount.
if settings.storage_backend == "local":
    _uploads_dir = Path(settings.upload_dir)
    _uploads_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/media", StaticFiles(directory=str(_uploads_dir)), name="media")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[str(origin) for origin in settings.cors_origins],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
    # traceparent/tracestate: the browser starts the trace (see apps/web/src/lib/telemetry).
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "X-CSRF-Token", "traceparent", "tracestate"],
    # Lets the browser read the trace ID when the API is on another origin.
    expose_headers=["X-Request-ID", "X-Trace-Id"],
)


@app.middleware("http")
async def security_and_request_id(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    # Paste this into Grafana → Explore → Tempo to open the whole request.
    span_context = trace.get_current_span().get_span_context()
    if span_context.is_valid:
        response.headers["X-Trace-Id"] = format(span_context.trace_id, "032x")
    return response


register_exception_handlers(app)
app.include_router(router, prefix=settings.api_v1_prefix)
# WebSocket routes: FastAPI mounts them via include_router the same way as
# HTTP routes, but the CORSMiddleware/@app.middleware("http") above are
# HTTP-only and never run for a WS handshake — ws_ai_jobs.py does its own
# auth (see `_extract_ws_token`) since there's no middleware chain to lean on.
app.include_router(ws_ai_jobs_router, prefix=settings.api_v1_prefix)

# Last, so the OpenTelemetry middleware wraps every middleware above.
if telemetry_enabled():
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

    FastAPIInstrumentor.instrument_app(
        app,
        excluded_urls="api/v1/health/live,api/v1/health/ready",
        exclude_spans=["receive", "send"],  # one span per request, not one per ASGI message
    )
