"""OpenTelemetry tracing/metrics and structured logging for every SalesPilot
process: the API, Celery workers and Celery beat.

`setup_telemetry()` does nothing unless OTEL_EXPORTER_OTLP_ENDPOINT is set, so
local development and the test suite run without a collector.
`setup_logging()` always runs: JSON in staging/production (or LOG_FORMAT=json),
readable console output in development.
"""

import logging
import os

import structlog
from opentelemetry import metrics, trace

_telemetry_configured = False


def telemetry_enabled() -> bool:
    return bool(os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"))


def setup_telemetry(service_name: str) -> None:
    """Call once per process, before any SQLAlchemy engine is created."""
    global _telemetry_configured
    if _telemetry_configured or not telemetry_enabled():
        return
    _telemetry_configured = True

    from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.celery import CeleryInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.instrumentation.redis import RedisInstrumentor
    from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

    # service.name must equal the Docker Compose service name (api, worker, beat, web):
    # Grafana uses it to jump from a span to that container's logs. Resource.create()
    # also merges OTEL_RESOURCE_ATTRIBUTES (environment, version).
    resource = Resource.create({"service.name": service_name})

    ratio = float(os.getenv("OTEL_TRACES_SAMPLE_RATIO", "1.0"))
    tracer_provider = TracerProvider(resource=resource, sampler=ParentBased(TraceIdRatioBased(ratio)))
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=15_000)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))

    # Wraps create_engine/create_async_engine, so it also covers the fresh
    # engine that app/workers/session_utils.py builds for every Celery task.
    SQLAlchemyInstrumentor().instrument(enable_commenter=False)
    # API: adds the trace context to each task message. Worker: continues it.
    CeleryInstrumentor().instrument()
    RedisInstrumentor().instrument()
    # The LLM SDKs (OpenAI, Anthropic, Groq) all use httpx.
    HTTPXClientInstrumentor().instrument()


def _add_trace_ids(_logger, _method_name, event_dict):
    ctx = trace.get_current_span().get_span_context()
    if ctx.is_valid:
        event_dict["trace_id"] = format(ctx.trace_id, "032x")
        event_dict["span_id"] = format(ctx.span_id, "016x")
    return event_dict


def setup_logging() -> None:
    from app.core.config import get_settings

    level = os.getenv("LOG_LEVEL", "INFO").upper()
    as_json = os.getenv("LOG_FORMAT", "").lower() == "json" or get_settings().environment != "development"

    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _add_trace_ids,
    ]
    if as_json:
        processors += [structlog.processors.format_exc_info, structlog.processors.JSONRenderer()]
    else:
        processors += [structlog.dev.ConsoleRenderer()]

    # force=True replaces handlers a library (uvicorn, celery) installed first.
    logging.basicConfig(format="%(message)s", level=level, force=True)
    structlog.configure(
        processors=processors,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )
