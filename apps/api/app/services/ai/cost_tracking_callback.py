"""
LangChain callback handler that accumulates token usage across every LLM call
made during a single LangGraph run — a graph can call the model more than
once per run (e.g. Email Generation's `self_critique` regeneration pass), so
this sums across all calls in that run rather than overwriting on each one.

One instance is attached per graph invocation (`graph.ainvoke(..., config={
"callbacks": [handler]})`), never shared globally — cost must stay scoped to
the single AIJob that invocation belongs to. Reuses the exact pricing table
already built in module 04 (`app/services/ai/pricing.py`); this file does not
duplicate a second one.

It also emits the live telemetry for each call: one span (with the LangGraph
node as `salespilot.step`) and the llm.* metrics in llm_metrics.py.
"""

import time
import uuid

from langchain_core.callbacks import AsyncCallbackHandler
from langchain_core.outputs import LLMResult
from opentelemetry import trace
from opentelemetry.trace import Span, Status, StatusCode

from app.models.enums import LLMProviderEnum
from app.services.ai.llm_metrics import LLM_COST, LLM_DURATION, LLM_ERRORS, LLM_TOKENS
from app.services.ai.pricing import compute_cost_usd

_tracer = trace.get_tracer("salespilot.llm")


class CostTrackingCallbackHandler(AsyncCallbackHandler):
    def __init__(
        self,
        *,
        organization_id: str = "unknown",
        agent_type: str = "unknown",
        provider: LLMProviderEnum | None = None,
        model_name: str = "",
    ) -> None:
        self.input_tokens = 0
        self.output_tokens = 0
        self.call_count = 0
        self._org = organization_id
        self._agent = agent_type
        self._provider = provider
        self._model = model_name
        self._calls: dict[uuid.UUID, tuple[Span, float, str]] = {}

    # ── LangChain callbacks ────────────────────────────────────────────────

    async def on_chat_model_start(self, serialized, messages, *, run_id, metadata=None, **kwargs) -> None:
        # LangGraph puts the node name (the agent step) into each call's metadata.
        step = str((metadata or {}).get("langgraph_node", "unknown"))
        span = _tracer.start_span(
            f"chat {self._model or 'unknown'}",
            attributes={
                "gen_ai.system": self._provider_name,
                "gen_ai.request.model": self._model,
                "salespilot.organization_id": self._org,
                "salespilot.agent": self._agent,
                "salespilot.step": step,
            },
        )
        self._calls[run_id] = (span, time.perf_counter(), step)

    async def on_llm_end(self, response: LLMResult, *, run_id=None, **kwargs: object) -> None:
        self.call_count += 1
        input_tokens, output_tokens = _extract_usage(response)
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens

        span, started, step = self._calls.pop(run_id, (None, None, "unknown"))
        attrs = self._attrs(step)
        if started is not None:
            LLM_DURATION.record(time.perf_counter() - started, attrs)
        LLM_TOKENS.add(input_tokens, {**attrs, "direction": "input"})
        LLM_TOKENS.add(output_tokens, {**attrs, "direction": "output"})
        if self._provider is not None:
            LLM_COST.add(compute_cost_usd(self._provider, self._model, input_tokens, output_tokens), attrs)
        if span is not None:
            span.set_attribute("gen_ai.usage.input_tokens", input_tokens)
            span.set_attribute("gen_ai.usage.output_tokens", output_tokens)
            span.end()

    async def on_llm_error(self, error: BaseException, *, run_id=None, **kwargs: object) -> None:
        span, _started, step = self._calls.pop(run_id, (None, None, "unknown"))
        LLM_ERRORS.add(1, {**self._attrs(step), "error_type": type(error).__name__})
        if span is not None:
            span.record_exception(error)
            span.set_status(Status(StatusCode.ERROR, str(error)[:200]))
            span.end()

    # ── Used by AIJobService ───────────────────────────────────────────────

    def cost_usd(self, provider: LLMProviderEnum, model_name: str) -> float:
        return compute_cost_usd(provider, model_name, self.input_tokens, self.output_tokens)

    # ── Helpers ────────────────────────────────────────────────────────────

    @property
    def _provider_name(self) -> str:
        return self._provider.value if self._provider is not None else "unknown"

    def _attrs(self, step: str) -> dict[str, str]:
        return {
            "organization_id": self._org,
            "agent": self._agent,
            "step": step,
            "provider": self._provider_name,
            "model": self._model or "unknown",
        }


def _extract_usage(response: LLMResult) -> tuple[int, int]:
    """Chat models populate `AIMessage.usage_metadata` (LangChain's
    standardized shape: `{"input_tokens", "output_tokens", "total_tokens"}`)
    on every generation — this is the primary source. `llm_output["token_usage"]`
    is kept as a fallback for any provider integration that only fills the
    provider-specific free-form field."""
    for generation_list in response.generations:
        for generation in generation_list:
            message = getattr(generation, "message", None)
            usage = getattr(message, "usage_metadata", None) if message is not None else None
            if usage:
                return int(usage.get("input_tokens", 0) or 0), int(usage.get("output_tokens", 0) or 0)

    llm_output = response.llm_output or {}
    token_usage = llm_output.get("token_usage") or llm_output.get("usage") or {}
    input_tokens = token_usage.get("prompt_tokens") or token_usage.get("input_tokens") or 0
    output_tokens = token_usage.get("completion_tokens") or token_usage.get("output_tokens") or 0
    return int(input_tokens), int(output_tokens)
