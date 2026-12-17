"""
Jev (TypeSafe System One) adapter. API contract from docs.typesafe.ai:

POST {base}/v1/systemone   Authorization: Bearer <key>
  {"model": "jev-latest", "state": "<text>",
   "questions": {"<id>": {"type": "choice", "instructions": "...",
                          "criteria": {"<option>": "<description>", ...}}}}
200 {"model": "jev-1.14.0",
     "answers": {"<id>": {"type": "choice", "choice": "<option>", "confidence": 0.7,
                          "probabilities": {"<option>": 0.8, ...}}},
     "usage": {"input_tokens": 120, "output_tokens": 12}}
Errors: 400 bad request / context too long, 401 bad key, 422 validation,
429 rate limit, 529 overloaded. Billing: input tokens only, $0.042 per million
(output free). The docs do not name a quota/credits status; 402 and 403 are
treated as quota.
"""

import time

import httpx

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

JEV_INPUT_USD_PER_MTOK = 0.042
DEFAULT_BASE_URL = "https://api.typesafe.ai"
TIMEOUT_SECONDS = 30.0


class JevModel:
    name = "jev"

    def __init__(self, api_key: str | None, *, base_url: str | None, model: str, client: httpx.AsyncClient) -> None:
        if not api_key:
            raise DecisionUnavailable("No Jev API key configured.")
        self.api_key = api_key
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or "jev-latest"
        self.client = client

    def _body(self, state: str, questions: list[Question]) -> dict:
        return {
            "model": self.model,
            "state": state,
            "questions": {
                q.id: {"type": "choice", "instructions": q.instructions, "criteria": dict(q.options)}
                for q in questions
            },
        }

    async def decide(self, state: str, questions: list[Question]) -> DecisionBatch:
        started = time.monotonic()
        try:
            response = await self.client.post(
                f"{self.base_url}/v1/systemone",
                json=self._body(state, questions),
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.TimeoutException as exc:
            raise DecisionTemporaryError("Jev timed out.") from exc
        except httpx.HTTPError as exc:
            raise DecisionTemporaryError(f"Could not reach Jev: {type(exc).__name__}.") from exc
        latency = int((time.monotonic() - started) * 1000)
        return map_jev_response(response.status_code, _json(response), questions, latency)


def _json(response: httpx.Response) -> dict:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _detail(body: dict) -> str:
    detail = body.get("detail")
    if isinstance(detail, str):
        return detail[:300]
    if isinstance(detail, list) and detail and isinstance(detail[0], dict):
        return str(detail[0].get("msg", ""))[:300]
    return ""


def map_jev_response(status: int, body: dict, questions: list[Question], latency_ms: int = 0) -> DecisionBatch:
    if status == 401:
        raise DecisionAuthError("Jev rejected the API key.")
    if status in (402, 403):
        raise DecisionQuotaError(f"Jev refused the request ({status}): {_detail(body) or 'no credits or access'}.")
    if status == 429:
        raise DecisionRateLimited("Jev rate limit reached.")
    if status == 529 or status >= 500:
        raise DecisionTemporaryError(f"Jev is temporarily unavailable ({status}).")
    if status != 200:
        raise DecisionBadResponse(f"Jev returned {status}: {_detail(body) or 'bad request'}.")

    answers_raw = body.get("answers")
    if not isinstance(answers_raw, dict):
        raise DecisionBadResponse("Jev response has no answers.")
    answers: dict[str, Answer] = {}
    missing: list[str] = []
    for question in questions:
        raw = answers_raw.get(question.id)
        choice = raw.get("choice") if isinstance(raw, dict) else None
        probabilities = raw.get("probabilities") if isinstance(raw, dict) else None
        if choice not in question.options or not isinstance(probabilities, dict):
            missing.append(question.id)
            continue
        answers[question.id] = Answer(
            choice=choice,
            probabilities={k: float(probabilities.get(k, 0.0)) for k in question.options},
        )
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    return DecisionBatch(
        answers=answers,
        model=f"jev:{body.get('model') or 'jev'}",
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=round(input_tokens / 1_000_000 * JEV_INPUT_USD_PER_MTOK, 8),
        latency_ms=latency_ms,
        missing=missing,
    )


async def test_connection(model: JevModel) -> DecisionBatch:
    """One tiny question; used by Settings → Test connection."""
    question = Question(
        id="ping", instructions="Is this text a greeting?",
        options={"yes": "It is a greeting", "no": "It is not a greeting"},
    )
    return await model.decide("Hello there!", [question])
