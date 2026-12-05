from app.core import telemetry


def test_setup_telemetry_is_a_noop_without_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setattr(telemetry, "_telemetry_configured", False)
    telemetry.setup_telemetry("api")
    assert telemetry._telemetry_configured is False


def test_job_error_class_separates_user_and_system_errors():
    from app.exceptions.errors import LLMProviderError, ValidationError
    from app.services.ai.ai_job_service import job_error_class

    assert job_error_class(ValidationError("bad input")) == "user"
    assert job_error_class(LLMProviderError("Groq API key not configured")) == "user"
    assert job_error_class(TimeoutError("read timeout")) == "system"
