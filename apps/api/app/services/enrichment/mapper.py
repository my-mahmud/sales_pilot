"""Maps the AI research output (`company_research.raw_research`) to company
fields. Everything here is `ai_inferred`: it came from the research model,
grounded on the company website when it could be fetched."""

import re
from typing import Any

from app.services.enrichment.provenance import FieldValue

PROVIDER = "ai_research"

# Asked for in the research context (CompanyResearchService._build_context).
RESEARCH_FIELD_INSTRUCTIONS = (
    "Also include these keys: industry (short label such as 'SaaS', 'Fintech', 'Manufacturing'), "
    "employee_count_estimate (integer, or null if unknown), headquarters_country (country name, or null). "
    "Use null rather than guessing."
)


def _text(value: Any, limit: int = 100) -> str | None:
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned and cleaned.lower() not in {"unknown", "n/a", "none", "null", "not available"}:
            return cleaned[:limit]
    return None


def parse_employee_count(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value) if 0 < value < 10_000_000 else None
    if isinstance(value, str):
        numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", value)]
        numbers = [n for n in numbers if 0 < n < 10_000_000]
        if not numbers:
            return None
        if len(numbers) >= 2:
            return (numbers[0] + numbers[1]) // 2
        return numbers[0]
    return None


def company_values(raw: dict, *, website: str | None, web_enriched: bool) -> list[FieldValue]:
    url = website if web_enriched else None
    confidence = 0.6 if web_enriched else 0.4
    values: list[FieldValue] = []

    def add(field: str, value: Any) -> None:
        if value is not None and value != [] and value != "":
            values.append(FieldValue(field, value, "ai_inferred", PROVIDER, url, confidence))

    add("description", _text(raw.get("summary"), 4000))
    add("industry", _text(raw.get("industry")))
    add("employee_count", parse_employee_count(raw.get("employee_count_estimate") or raw.get("employee_count")))
    add("country", _text(raw.get("headquarters_country") or raw.get("country")))
    technologies = raw.get("technologies")
    if isinstance(technologies, list):
        add("technologies", [str(t).strip()[:60] for t in technologies if str(t).strip()][:50])
    return values
