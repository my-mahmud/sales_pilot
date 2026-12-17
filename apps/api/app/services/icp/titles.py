"""Seniority and department from a job title (rules first; the decision model
only sees titles these rules cannot place). Pure and deterministic."""

import re

SENIORITY_LEVELS: dict[str, str] = {
    "owner": "Owner or founder",
    "c_level": "C-level executive (CEO, CTO, CFO, COO, CMO, ...)",
    "vp": "Vice president",
    "head": "Head of a function",
    "director": "Director",
    "manager": "Manager or team lead",
    "senior": "Senior individual contributor",
    "entry": "Individual contributor, junior or associate",
    "intern": "Intern, trainee or student",
}

DEPARTMENTS: dict[str, str] = {
    "executive": "Company leadership",
    "engineering": "Engineering, development, R&D",
    "product": "Product management and design",
    "sales": "Sales and business development",
    "marketing": "Marketing, growth, communications",
    "operations": "Operations, supply chain, logistics",
    "finance": "Finance, accounting",
    "hr": "People, HR, recruiting",
    "it": "IT, security, infrastructure",
    "legal": "Legal and compliance",
    "support": "Customer support and success",
    "other": "Other function",
}

# Ordered: first match wins, so more specific patterns come first.
_SENIORITY_RULES: list[tuple[str, str]] = [
    (r"\b(intern|internship|trainee|working student|werkstudent)\b", "intern"),
    (r"\b(founder|co-?founder|owner|proprietor)\b", "owner"),
    (r"\b(ceo|cto|cfo|coo|cmo|cio|cro|cpo|ciso|cdo|chief\b.*\bofficer|chief)\b", "c_level"),
    (r"\b(president)\b(?!.*\bvice\b)", "c_level"),
    (r"\b(svp|evp|avp|vp|vice[- ]president)\b", "vp"),
    (r"\bhead of\b|\bhead\b", "head"),
    (r"\b(director|directeur|directora?)\b", "director"),
    (r"\b(manager|lead|team ?lead|supervisor|principal)\b", "manager"),
    (r"\b(senior|sr\.?|staff)\b", "senior"),
    (r"\b(junior|jr\.?|associate|assistant|engineer|developer|analyst|specialist|executive|representative|coordinator|consultant|designer)\b", "entry"),
]

_DEPARTMENT_RULES: list[tuple[str, str]] = [
    (r"\b(ceo|founder|co-?founder|owner|president|managing director|general manager|chief executive)\b", "executive"),
    (r"\b(sales|account executive|business development|bdr|sdr|revenue|cro)\b", "sales"),
    (r"\b(marketing|growth|brand|seo|content|communications|pr|cmo|demand gen)\b", "marketing"),
    (r"\b(customer success|support|customer service|cs)\b", "support"),
    (r"\b(security|ciso|it|infrastructure|devops|sre|systems administrator|cio)\b", "it"),
    (r"\b(engineer|engineering|developer|software|cto|r&d|technical|tech lead|architect|data scientist|machine learning)\b", "engineering"),
    (r"\b(product|cpo|ux|ui|design|designer)\b", "product"),
    (r"\b(finance|financial|cfo|accounting|accountant|controller|treasury)\b", "finance"),
    (r"\b(hr|human resources|people|talent|recruit|recruiter|recruiting)\b", "hr"),
    (r"\b(legal|counsel|compliance|attorney|lawyer)\b", "legal"),
    (r"\b(operations|ops|coo|supply chain|logistics|procurement)\b", "operations"),
]


def _first(rules: list[tuple[str, str]], title: str) -> str | None:
    lowered = title.lower()
    for pattern, value in rules:
        if re.search(pattern, lowered):
            return value
    return None


def seniority_from_title(title: str | None) -> str | None:
    """None when the title is empty or the rules cannot place it."""
    if not title or not title.strip():
        return None
    return _first(_SENIORITY_RULES, title)


def department_from_title(title: str | None) -> str | None:
    if not title or not title.strip():
        return None
    return _first(_DEPARTMENT_RULES, title)
