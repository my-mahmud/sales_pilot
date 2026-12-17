"""Scripted decision model for tests. `script` maps a question id (or "*") to a
choice string, a probabilities dict, an exception, or a list consumed per call."""

from app.services.icp.decision.base import Answer, DecisionBatch, Question


class FakeDecisionModel:
    def __init__(self, name: str = "jev", script: dict | None = None, cost_per_call: float = 0.0001) -> None:
        self.name = name
        self.script: dict = script if script is not None else {}
        self.calls: list[tuple[str, list[str]]] = []
        self.cost_per_call = cost_per_call

    def _entry(self, question_id: str):
        entry = self.script.get(question_id, self.script.get("*"))
        if isinstance(entry, list):
            return entry.pop(0) if entry else None
        return entry

    async def decide(self, state: str, questions: list[Question]) -> DecisionBatch:
        self.calls.append((state, [q.id for q in questions]))
        answers: dict[str, Answer] = {}
        missing: list[str] = []
        for question in questions:
            entry = self._entry(question.id)
            if isinstance(entry, BaseException):
                raise entry
            if entry is None:
                missing.append(question.id)
                continue
            if isinstance(entry, dict):
                probabilities = {k: float(entry.get(k, 0.0)) for k in question.options}
                choice = max(probabilities, key=probabilities.get)
            else:
                choice = entry if entry in question.options else next(iter(question.options))
                probabilities = {k: (0.9 if k == choice else 0.1 / max(len(question.options) - 1, 1))
                                 for k in question.options}
            answers[question.id] = Answer(choice=choice, probabilities=probabilities)
        return DecisionBatch(
            answers=answers, model=f"{self.name}:fake", input_tokens=100 * len(questions),
            cost_usd=self.cost_per_call, missing=missing,
        )
