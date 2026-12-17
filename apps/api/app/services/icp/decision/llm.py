"""
LLM fallback decision model. Uses the org's `icp_scoring` agent config
(Settings → AI; platform default when none) through `llm_client.get_chat_model`,
the one place provider SDKs are used. The model must pick one of the fixed
options and give a probability per option, as strict JSON; anything else is a
missing answer (scored `unknown`), never a guessed score.
"""

import json
import time
import uuid

from langchain_core.messages import HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.base import parse_json_content
from app.core.config import get_settings
from app.exceptions.errors import LLMProviderError
from app.models.enums import AIAgentTypeEnum, LLMProviderEnum
from app.repositories.ai_agent_repository import AIAgentRepository
from app.services.ai.ai_settings_service import AISettingsService
from app.services.ai.llm_client import get_chat_model
from app.services.ai.pricing import compute_cost_usd
from app.services.icp.decision.base import (
    Answer,
    DecisionAuthError,
    DecisionBadResponse,
    DecisionBatch,
    DecisionQuotaError,
    DecisionRateLimited,
    DecisionTemporaryError,
    DecisionUnavailable,
    Question,
)

SYSTEM_PROMPT = (
    "You are a precise B2B lead-qualification classifier. For every question, choose exactly one of the "
    "allowed options and give a probability for every option (they must sum to 1). Base answers only on "
    "the record text; when the text does not say, spread the probability instead of guessing. Respond with "
    "JSON only, no prose and no markdown."
)


def build_prompt(state: str, questions: list[Question]) -> str:
    spec = {
        q.id: {"question": q.instructions, "options": q.options} for q in questions
    }
    return (
        f"Record:\n{state}\n\nQuestions (id → question and allowed options):\n{json.dumps(spec, ensure_ascii=False)}\n\n"
        'Return {"answers": {"<id>": {"choice": "<option>", "probabilities": {"<option>": <0-1>, ...}}}} '
        "with one entry per question id."
    )


def parse_llm_answers(content: str, questions: list[Question]) -> tuple[dict[str, Answer], list[str]]:
    try:
        parsed = parse_json_content(content)
    except Exception as exc:  # AIOutputParsingError
        raise DecisionBadResponse(f"LLM returned malformed JSON: {exc}") from exc
    raw_answers = parsed.get("answers") if isinstance(parsed, dict) else None
    if not isinstance(raw_answers, dict):
        raise DecisionBadResponse("LLM response has no 'answers' object.")
    answers: dict[str, Answer] = {}
    missing: list[str] = []
    for question in questions:
        raw = raw_answers.get(question.id)
        choice = raw.get("choice") if isinstance(raw, dict) else None
        if choice not in question.options:
            missing.append(question.id)
            continue
        probs_raw = raw.get("probabilities") if isinstance(raw.get("probabilities"), dict) else {}
        probabilities: dict[str, float] = {}
        for option in question.options:
            try:
                probabilities[option] = max(0.0, float(probs_raw.get(option, 0.0)))
            except (TypeError, ValueError):
                probabilities[option] = 0.0
        if sum(probabilities.values()) <= 0:
            probabilities = {k: (1.0 if k == choice else 0.0) for k in question.options}
        answers[question.id] = Answer(choice=choice, probabilities=probabilities)
    return answers, missing


def _classify_provider_error(exc: Exception) -> Exception:
    text = str(exc).lower()
    if any(h in text for h in ("api key", "authentication", "unauthorized", "401", "invalid_api_key")):
        return DecisionAuthError(f"LLM provider rejected the key: {str(exc)[:200]}")
    if any(h in text for h in ("insufficient_quota", "quota", "credit", "billing")):
        return DecisionQuotaError(f"LLM provider quota reached: {str(exc)[:200]}")
    if any(h in text for h in ("rate limit", "rate_limit", "429", "too many requests")):
        return DecisionRateLimited("LLM provider rate limit reached.")
    return DecisionTemporaryError(f"LLM call failed: {type(exc).__name__}: {str(exc)[:200]}")


class LLMDecisionModel:
    name = "llm"

    def __init__(self, chat_model, *, provider: LLMProviderEnum, model_name: str) -> None:
        self.chat_model = chat_model
        self.provider = provider
        self.model_name = model_name

    @classmethod
    async def for_organization(cls, db: AsyncSession, organization_id: uuid.UUID) -> "LLMDecisionModel":
        settings = get_settings()
        agent = await AIAgentRepository(db).get_by_type(organization_id, AIAgentTypeEnum.ICP_SCORING.value)
        if agent is not None and not agent.is_active:
            raise DecisionUnavailable("The 'icp_scoring' AI agent is disabled.")
        provider = agent.provider if agent else LLMProviderEnum(settings.ai_default_provider)
        model_name = agent.model_name if agent else settings.ai_default_model
        max_tokens = min(agent.max_tokens if agent else settings.ai_default_max_tokens, 1024)
        api_key, base_url = await AISettingsService(db).resolve_credentials(organization_id, provider)
        try:
            chat_model = get_chat_model(
                provider, model_name, api_key=api_key, base_url=base_url, temperature=0.0, max_tokens=max_tokens,
            )
        except LLMProviderError as exc:
            raise DecisionUnavailable(str(exc)) from exc
        return cls(chat_model, provider=provider, model_name=model_name)

    async def decide(self, state: str, questions: list[Question]) -> DecisionBatch:
        started = time.monotonic()
        try:
            message = await self.chat_model.ainvoke(
                [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=build_prompt(state, questions))]
            )
        except Exception as exc:  # provider SDK errors vary by provider
            raise _classify_provider_error(exc) from exc
        content = message.content if isinstance(message.content, str) else "".join(
            part.get("text", "") if isinstance(part, dict) else str(part) for part in message.content
        )
        answers, missing = parse_llm_answers(content, questions)
        usage = getattr(message, "usage_metadata", None) or {}
        input_tokens = int(usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("output_tokens") or 0)
        return DecisionBatch(
            answers=answers,
            model=f"llm:{self.provider.value}/{self.model_name}",
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=compute_cost_usd(self.provider, self.model_name, input_tokens, output_tokens),
            latency_ms=int((time.monotonic() - started) * 1000),
            missing=missing,
        )
