"""Decision-model interface: fixed-option questions in, one answer plus a
probability per option out. Implemented by Jev (TypeSafe System One), the
org's LLM (fallback) and a scripted fake (tests)."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Question:
    """`options` maps option name → description (the only allowed answers)."""

    id: str
    instructions: str
    options: dict[str, str]


@dataclass
class Answer:
    choice: str
    probabilities: dict[str, float]


@dataclass
class DecisionBatch:
    answers: dict[str, Answer]
    model: str  # e.g. "jev:jev-1.14.0" or "llm:groq/llama-3.1-8b-instant"
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    missing: list[str] = field(default_factory=list)  # question ids without a valid answer


class DecisionModel(Protocol):
    name: str  # "jev" or "llm" or "fake"

    async def decide(self, state: str, questions: list[Question]) -> DecisionBatch: ...


class DecisionError(Exception):
    """Base class. `block` = stop using this model for the rest of the job."""

    block = False

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class DecisionUnavailable(DecisionError):
    """Not configured (no key / no model)."""

    block = True


class DecisionAuthError(DecisionError):
    block = True


class DecisionQuotaError(DecisionError):
    block = True


class DecisionRateLimited(DecisionError):
    pass


class DecisionTemporaryError(DecisionError):
    pass


class DecisionBadResponse(DecisionError):
    pass
