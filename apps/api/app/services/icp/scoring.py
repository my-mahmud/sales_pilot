"""
ICP scoring core: criterion validation, rule evaluation and aggregation.
Pure and deterministic: no I/O. AI-question criteria are answered elsewhere
(app/services/icp/decision) and passed in as `CriterionResult`s.

Score  = Σ(weight × value) ÷ Σ(weight of criteria with a known result) × 100
Coverage = Σ(weight of known criteria) ÷ Σ(all weights)
A failed must-have caps the score at MUST_HAVE_CAP and marks it disqualified.
Coverage below MIN_COVERAGE gives status `insufficient_data` and no band.
"""

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.exceptions.errors import ValidationError
from app.services.icp.titles import DEPARTMENTS, SENIORITY_LEVELS

MUST_HAVE_CAP = 30.0
MIN_COVERAGE = 0.5
LOW_CONFIDENCE = 0.6
MAX_CRITERIA = 20
MAX_AI_QUESTIONS = 5
AI_ANSWERS = {"strong": "Clearly matches", "partial": "Partly matches or unclear", "none": "Does not match"}
AI_VALUES = {"strong": 1.0, "partial": 0.5, "none": 0.0}

CRITERION_TYPES: dict[str, str] = {
    "industry": "Industry",
    "company_size": "Company size (employees)",
    "revenue": "Annual revenue",
    "geography": "Country",
    "seniority": "Seniority",
    "department": "Department",
    "job_title": "Job title keywords",
    "technology": "Technology",
    "email_quality": "Email quality",
    "custom_field": "Custom field",
    "ai_question": "AI question",
}

RESULT_VALUES = {"match": 1.0, "partial": 0.5, "no_match": 0.0}

_SIZE_RANGE_MIDPOINT = {
    "1": 1, "2-10": 6, "11-50": 30, "51-200": 125, "201-1000": 600, "1001-5000": 3000, "5000+": 7500,
}

_COUNTRY_ALIASES = {
    "us": "united states", "usa": "united states", "u.s.": "united states", "u.s.a.": "united states",
    "united states of america": "united states", "america": "united states",
    "uk": "united kingdom", "u.k.": "united kingdom", "gb": "united kingdom", "great britain": "united kingdom",
    "england": "united kingdom", "uae": "united arab emirates", "de": "germany", "deutschland": "germany",
    "fr": "france", "nl": "netherlands", "holland": "netherlands", "the netherlands": "netherlands",
    "es": "spain", "it": "italy", "ca": "canada", "au": "australia", "in": "india", "br": "brazil",
    "bd": "bangladesh", "sg": "singapore", "ie": "ireland", "se": "sweden", "ch": "switzerland",
}


# ─── Subject (what is scored) ────────────────────────────────────────────────


@dataclass
class Subject:
    record_type: str
    record_id: uuid.UUID
    name: str | None = None
    company_name: str | None = None
    industry: str | None = None
    employee_count: int | None = None
    revenue: float | None = None
    country: str | None = None
    job_title: str | None = None
    seniority: str | None = None
    department: str | None = None
    technologies: list[str] = field(default_factory=list)
    email_status: str | None = None
    custom_fields: dict = field(default_factory=dict)
    description: str | None = None
    research: dict = field(default_factory=dict)

    def ai_state(self) -> str:
        """The text an AI question is evaluated against. Stable ordering so the
        cache key only changes when the data does."""
        lines = [
            f"Company: {self.company_name or 'unknown'}",
            f"Industry: {self.industry or 'unknown'}",
            f"Employees: {self.employee_count if self.employee_count is not None else 'unknown'}",
            f"Country: {self.country or 'unknown'}",
            f"Contact title: {self.job_title or 'unknown'}",
            f"Technologies: {', '.join(self.technologies) if self.technologies else 'unknown'}",
        ]
        if self.description:
            lines.append(f"Description: {self.description[:1500]}")
        for key in ("summary", "products_services", "target_customers", "business_model"):
            value = self.research.get(key)
            if value:
                text = value if isinstance(value, str) else ", ".join(map(str, value)) if isinstance(value, list) else str(value)
                lines.append(f"{key.replace('_', ' ').capitalize()}: {text[:1500]}")
        return "\n".join(lines)


@dataclass
class CriterionResult:
    criterion_id: str
    type: str
    label: str
    weight: float
    must_have: bool
    result: str  # match, partial, no_match, unknown, skipped
    value: float | None = None
    evidence: str | None = None
    source: str = "rule"  # rule, jev, llm, cache
    confidence: float | None = None
    probabilities: dict | None = None
    low_confidence: bool = False
    reason: str | None = None  # why unknown/skipped

    def as_dict(self) -> dict[str, Any]:
        return {
            "criterion_id": self.criterion_id, "type": self.type, "label": self.label, "weight": self.weight,
            "must_have": self.must_have, "result": self.result, "value": self.value, "evidence": self.evidence,
            "source": self.source, "confidence": self.confidence, "probabilities": self.probabilities,
            "low_confidence": self.low_confidence, "reason": self.reason,
        }


@dataclass
class Outcome:
    score: float | None
    band: str | None
    coverage: float
    disqualified: bool
    status: str  # scored, partial, insufficient_data


# ─── Validation ──────────────────────────────────────────────────────────────


def _str_list(rule: dict, key: str, *, required: bool = True, allowed: set[str] | None = None) -> list[str]:
    values = rule.get(key)
    if values is None and not required:
        return []
    if not isinstance(values, list) or not all(isinstance(v, str) and v.strip() for v in values):
        raise ValueError(f"'{key}' must be a list of text values")
    if required and not values:
        raise ValueError(f"'{key}' needs at least one value")
    cleaned = [v.strip() for v in values][:100]
    if allowed is not None:
        unknown = [v for v in cleaned if v not in allowed]
        if unknown:
            raise ValueError(f"unknown value(s) {unknown}; allowed: {sorted(allowed)}")
    return cleaned


def _range(rule: dict) -> dict:
    low, high = rule.get("min"), rule.get("max")
    for name, value in (("min", low), ("max", high)):
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0):
            raise ValueError(f"'{name}' must be a non-negative number")
    if low is None and high is None:
        raise ValueError("set 'min', 'max' or both")
    if low is not None and high is not None and low > high:
        raise ValueError("'min' must not be greater than 'max'")
    return {"min": low, "max": high}


def _mode(rule: dict, allowed: tuple[str, ...]) -> str:
    mode = rule.get("mode", allowed[0])
    if mode not in allowed:
        raise ValueError(f"'mode' must be one of {list(allowed)}")
    return mode


def normalize_rule(kind: str, rule: dict) -> dict:
    """Returns the cleaned rule or raises ValueError with a readable message."""
    if not isinstance(rule, dict):
        raise ValueError("rule must be an object")
    if kind == "industry":
        return {"mode": _mode(rule, ("any", "none")), "values": _str_list(rule, "values")}
    if kind in ("company_size", "revenue"):
        return _range(rule)
    if kind == "geography":
        return {"mode": _mode(rule, ("any", "none")), "values": _str_list(rule, "values")}
    if kind == "seniority":
        return {"values": _str_list(rule, "values", allowed=set(SENIORITY_LEVELS))}
    if kind == "department":
        return {"values": _str_list(rule, "values", allowed=set(DEPARTMENTS))}
    if kind == "job_title":
        return {"mode": _mode(rule, ("any", "none")), "values": _str_list(rule, "values")}
    if kind == "technology":
        return {"mode": _mode(rule, ("any", "all", "none")), "values": _str_list(rule, "values")}
    if kind == "email_quality":
        accept = _str_list(rule, "accept", required=False, allowed={"valid", "catch_all", "risky", "unknown"})
        return {"accept": accept or ["valid"]}
    if kind == "custom_field":
        key = rule.get("key")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("'key' is required")
        op = _mode({"mode": rule.get("op", "any")}, ("any", "range"))
        if op == "range":
            return {"key": key.strip(), "op": op, **_range(rule)}
        return {"key": key.strip(), "op": op, "values": _str_list(rule, "values")}
    if kind == "ai_question":
        question = rule.get("question")
        if not isinstance(question, str) or len(question.strip()) < 5:
            raise ValueError("'question' must be at least 5 characters")
        return {"question": question.strip()[:500]}
    raise ValueError(f"unknown criterion type '{kind}'")


def normalize_criteria(criteria: list[dict]) -> list[dict]:
    """Validates a profile's criteria list; assigns ids to new criteria."""
    if len(criteria) > MAX_CRITERIA:
        raise ValidationError(f"A profile can have at most {MAX_CRITERIA} criteria.")
    if sum(1 for c in criteria if c.get("type") == "ai_question") > MAX_AI_QUESTIONS:
        raise ValidationError(f"A profile can have at most {MAX_AI_QUESTIONS} AI questions.")
    cleaned: list[dict] = []
    errors: dict[str, list[str]] = {}
    seen: set[str] = set()
    for index, criterion in enumerate(criteria):
        kind = criterion.get("type")
        try:
            if kind not in CRITERION_TYPES:
                raise ValueError(f"unknown criterion type '{kind}'")
            weight = criterion.get("weight", 5)
            if not isinstance(weight, (int, float)) or isinstance(weight, bool) or not 0 <= weight <= 10:
                raise ValueError("'weight' must be between 0 and 10")
            rule = normalize_rule(kind, criterion.get("rule") or {})
        except ValueError as exc:
            errors[f"criteria.{index}"] = [str(exc)]
            continue
        criterion_id = str(criterion.get("id") or uuid.uuid4().hex[:12])[:40]
        if criterion_id in seen:
            criterion_id = uuid.uuid4().hex[:12]
        seen.add(criterion_id)
        label = (criterion.get("label") or "").strip()[:120] or CRITERION_TYPES[kind]
        cleaned.append({
            "id": criterion_id, "type": kind, "label": label, "weight": float(weight),
            "must_have": bool(criterion.get("must_have", False)), "rule": rule,
        })
    if errors:
        raise ValidationError("Some criteria are invalid.", errors=errors)
    if cleaned and sum(c["weight"] for c in cleaned) <= 0:
        raise ValidationError("At least one criterion needs a weight above 0.")
    return cleaned


def normalize_bands(bands: dict) -> dict:
    try:
        a, b, c = (float(bands[k]) for k in ("A", "B", "C"))
    except (KeyError, TypeError, ValueError):
        raise ValidationError("Bands need numeric A, B and C thresholds.") from None
    if not 100 >= a > b > c >= 0:
        raise ValidationError("Band thresholds must satisfy 100 ≥ A > B > C ≥ 0.")
    return {"A": a, "B": b, "C": c}


# ─── Rule evaluation ─────────────────────────────────────────────────────────


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().lower())


def _country(text: str) -> str:
    value = _norm(text)
    return _COUNTRY_ALIASES.get(value, value)


def _contains_any(haystack: str, needles: list[str]) -> str | None:
    hay = _norm(haystack)
    for needle in needles:
        n = _norm(needle)
        if n and (n in hay or hay in n):
            return needle
    return None


def _range_result(value: float, rule: dict) -> str:
    low, high = rule.get("min"), rule.get("max")
    if (low is None or value >= low) and (high is None or value <= high):
        return "match"
    # Up to 25% outside the range earns partial credit.
    if low is not None and value < low and value >= low * 0.75:
        return "partial"
    if high is not None and value > high and value <= high * 1.25:
        return "partial"
    return "no_match"


def _fmt_range(rule: dict) -> str:
    low, high = rule.get("min"), rule.get("max")
    if low is not None and high is not None:
        return f"{low:g}-{high:g}"
    return f"≥ {low:g}" if low is not None else f"≤ {high:g}"


def employee_count_of(subject_count: int | None, size_range: str | None) -> int | None:
    if subject_count is not None:
        return subject_count
    return _SIZE_RANGE_MIDPOINT.get(str(size_range)) if size_range else None


def evaluate_rule(criterion: dict, subject: Subject) -> tuple[str, str | None]:
    """(result, evidence) for a non-AI criterion."""
    kind, rule = criterion["type"], criterion["rule"]

    if kind == "industry":
        if not subject.industry:
            return "unknown", None
        hit = _contains_any(subject.industry, rule["values"])
        matched = hit is not None if rule["mode"] == "any" else hit is None
        return ("match" if matched else "no_match"), subject.industry

    if kind == "company_size":
        if subject.employee_count is None:
            return "unknown", None
        return _range_result(subject.employee_count, rule), f"{subject.employee_count} employees (wanted {_fmt_range(rule)})"

    if kind == "revenue":
        if subject.revenue is None:
            return "unknown", None
        return _range_result(subject.revenue, rule), f"{subject.revenue:,.0f} (wanted {_fmt_range(rule)})"

    if kind == "geography":
        if not subject.country:
            return "unknown", None
        wanted = {_country(v) for v in rule["values"]}
        inside = _country(subject.country) in wanted
        matched = inside if rule["mode"] == "any" else not inside
        return ("match" if matched else "no_match"), subject.country

    if kind == "seniority":
        if not subject.seniority:
            return "unknown", None
        source = f" ← \"{subject.job_title}\"" if subject.job_title else ""
        return ("match" if subject.seniority in rule["values"] else "no_match"), f"{subject.seniority}{source}"

    if kind == "department":
        if not subject.department:
            return "unknown", None
        return ("match" if subject.department in rule["values"] else "no_match"), subject.department

    if kind == "job_title":
        if not subject.job_title:
            return "unknown", None
        hit = _contains_any(subject.job_title, rule["values"]) if rule["mode"] == "any" else None
        if rule["mode"] == "any":
            return ("match" if hit else "no_match"), subject.job_title
        excluded = any(_norm(v) in _norm(subject.job_title) for v in rule["values"])
        return ("no_match" if excluded else "match"), subject.job_title

    if kind == "technology":
        if not subject.technologies:
            return "unknown", None
        have = {_norm(t) for t in subject.technologies}
        wanted = [_norm(v) for v in rule["values"]]
        hits = [w for w in wanted if any(w in h or h in w for h in have)]
        evidence = ", ".join(subject.technologies[:8])
        if rule["mode"] == "none":
            return ("no_match" if hits else "match"), evidence
        if rule["mode"] == "all":
            if len(hits) == len(wanted):
                return "match", evidence
            return ("partial" if hits else "no_match"), evidence
        return ("match" if hits else "no_match"), evidence

    if kind == "email_quality":
        status = subject.email_status
        if not status:
            return "unknown", None
        if status in rule["accept"]:
            return "match", status
        if status in ("invalid", "error"):
            return "no_match", status
        return "partial", status

    if kind == "custom_field":
        raw = subject.custom_fields.get(rule["key"]) if subject.custom_fields else None
        if raw is None or raw == "":
            return "unknown", None
        if rule["op"] == "range":
            try:
                number = float(raw)
            except (TypeError, ValueError):
                return "no_match", str(raw)
            return _range_result(number, rule), str(raw)
        values = raw if isinstance(raw, list) else [raw]
        matched = any(_norm(str(v)) == _norm(w) for v in values for w in rule["values"])
        return ("match" if matched else "no_match"), str(raw)[:200]

    raise ValueError(f"evaluate_rule does not handle '{kind}'")


def rule_result(criterion: dict, subject: Subject) -> CriterionResult:
    result, evidence = evaluate_rule(criterion, subject)
    return CriterionResult(
        criterion_id=criterion["id"], type=criterion["type"], label=criterion["label"],
        weight=criterion["weight"], must_have=criterion["must_have"], result=result,
        value=RESULT_VALUES.get(result), evidence=evidence, source="rule",
        reason="no_data" if result == "unknown" else None,
    )


def ai_result(criterion: dict, answer: str, probabilities: dict, source: str) -> CriterionResult:
    """Expected value from the probabilities; the answer is the most likely option."""
    probs = {k: float(probabilities.get(k, 0.0)) for k in AI_ANSWERS}
    total = sum(probs.values())
    if total > 0:
        probs = {k: v / total for k, v in probs.items()}
    else:
        probs = {k: (1.0 if k == answer else 0.0) for k in AI_ANSWERS}
    value = sum(AI_VALUES[k] * p for k, p in probs.items())
    top = max(probs.values())
    result = "match" if value >= 0.75 else "partial" if value >= 0.25 else "no_match"
    return CriterionResult(
        criterion_id=criterion["id"], type="ai_question", label=criterion["label"], weight=criterion["weight"],
        must_have=criterion["must_have"], result=result, value=round(value, 4),
        evidence=f"{answer} · {round(top * 100)}%", source=source, confidence=round(top, 4),
        probabilities={k: round(v, 4) for k, v in probs.items()}, low_confidence=top < LOW_CONFIDENCE,
    )


def unknown_result(criterion: dict, reason: str, *, skipped: bool = False) -> CriterionResult:
    return CriterionResult(
        criterion_id=criterion["id"], type=criterion["type"], label=criterion["label"],
        weight=criterion["weight"], must_have=criterion["must_have"],
        result="skipped" if skipped else "unknown", source="none", reason=reason,
    )


# ─── Aggregation ─────────────────────────────────────────────────────────────


def band_for(score: float, bands: dict) -> str:
    if score >= bands["A"]:
        return "A"
    if score >= bands["B"]:
        return "B"
    if score >= bands["C"]:
        return "C"
    return "D"


def aggregate(results: list[CriterionResult], bands: dict) -> Outcome:
    total_weight = sum(r.weight for r in results)
    known = [r for r in results if r.value is not None]
    known_weight = sum(r.weight for r in known)
    coverage = (known_weight / total_weight) if total_weight > 0 else 0.0
    disqualified = any(r.must_have and r.result == "no_match" for r in results)

    score: float | None = None
    if known_weight > 0:
        score = sum(r.weight * (r.value or 0.0) for r in known) / known_weight * 100
        if disqualified:
            score = min(score, MUST_HAVE_CAP)
        score = round(score, 1)
    elif disqualified:
        score = 0.0

    if disqualified:
        return Outcome(score=score, band="D", coverage=round(coverage, 4), disqualified=True, status="scored")
    if score is None or coverage < MIN_COVERAGE:
        return Outcome(score=score, band=None, coverage=round(coverage, 4), disqualified=False,
                       status="insufficient_data")
    has_unasked_ai = any(r.type == "ai_question" and r.result == "unknown" for r in results)
    return Outcome(
        score=score, band=band_for(score, bands), coverage=round(coverage, 4), disqualified=False,
        status="partial" if has_unasked_ai else "scored",
    )
