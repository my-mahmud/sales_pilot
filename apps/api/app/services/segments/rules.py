"""
Segment rules: validate, compile to SQLAlchemy, summarize in words.

Rule shape (docs/crm/api-contract.md):

    {"op": "and", "conditions": [
        {"field": "company.industry", "operator": "eq", "value": "SaaS"},
        {"op": "or", "conditions": [...]}
    ]}

* Fields and operators come only from fields.FIELDS; anything else raises
  RuleValidationError (422) with the path of the bad node.
* Values are bound parameters; user text never becomes SQL.
* Empty groups add no constraint and are dropped from their parent, so an
  empty OR never turns into "match everyone" next to a real condition. An
  entirely empty rule set matches every visible contact.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import ColumnElement, and_, false, func, not_, or_, true

from app.exceptions.errors import RuleValidationError
from app.services.segments.fields import FIELDS, OPERATOR_LABELS, FieldSpec, lists_exist, tags_exist

MAX_DEPTH = 4
MAX_CONDITIONS = 50
MAX_LIST_VALUES = 500
MAX_STRING = 255
_RELATIVE = re.compile(r"^-(\d{1,4})d$")


@dataclass
class Condition:
    path: str
    spec: FieldSpec
    operator: str
    value: Any


@dataclass
class Group:
    path: str
    op: str
    children: list["Condition | Group"]


Node = Condition | Group


# ─── Validation ────────────────────────────────────────────────────────────────


class _Errors:
    def __init__(self) -> None:
        self.items: dict[str, list[str]] = {}
        self.count = 0

    def add(self, path: str, message: str) -> None:
        self.items.setdefault(path, []).append(message)


def parse_rules(raw: Any) -> Group:
    """Validate rule JSON; raise RuleValidationError (422) listing every problem."""
    errors = _Errors()
    if raw is None:
        raw = {"op": "and", "conditions": []}
    group = _parse_group(raw, "rules", 0, errors)
    if errors.count > MAX_CONDITIONS:
        errors.add("rules", f"Use at most {MAX_CONDITIONS} conditions.")
    if errors.items or group is None:
        raise RuleValidationError(errors=errors.items or {"rules": ["Rules must be a group."]})
    return group


def _parse_group(raw: Any, path: str, depth: int, errors: _Errors) -> Group | None:
    if not isinstance(raw, dict):
        errors.add(path, "Must be a group with op and conditions.")
        return None
    unknown = set(raw) - {"op", "conditions"}
    if unknown:
        errors.add(path, f"Unknown keys: {', '.join(sorted(unknown))}.")
    op = raw.get("op", "and")
    if op not in ("and", "or"):
        errors.add(f"{path}.op", "Must be and or or.")
    conditions = raw.get("conditions", [])
    if not isinstance(conditions, list):
        errors.add(f"{path}.conditions", "Must be a list.")
        return None
    if depth >= MAX_DEPTH:
        errors.add(path, f"Groups can be nested at most {MAX_DEPTH} levels deep.")
        return None
    children: list[Node] = []
    for index, item in enumerate(conditions):
        child_path = f"{path}.conditions[{index}]"
        if isinstance(item, dict) and "conditions" in item:
            child = _parse_group(item, child_path, depth + 1, errors)
        else:
            child = _parse_condition(item, child_path, errors)
        if child is not None:
            children.append(child)
    return Group(path=path, op=op, children=children)


def _parse_condition(raw: Any, path: str, errors: _Errors) -> Condition | None:
    errors.count += 1
    if not isinstance(raw, dict):
        errors.add(path, "Must be a condition with field, operator and value.")
        return None
    unknown = set(raw) - {"field", "operator", "value"}
    if unknown:
        errors.add(path, f"Unknown keys: {', '.join(sorted(unknown))}.")
    spec = FIELDS.get(raw.get("field"))  # type: ignore[arg-type]
    if spec is None:
        errors.add(f"{path}.field", f"Unknown field {raw.get('field')!r}.")
        return None
    operator = raw.get("operator")
    if operator not in spec.operators:
        errors.add(f"{path}.operator", f"{spec.label} can't use operator {operator!r}.")
        return None
    try:
        value = _coerce(spec, operator, raw.get("value"))
    except ValueError as exc:
        errors.add(f"{path}.value", str(exc))
        return None
    return Condition(path=path, spec=spec, operator=operator, value=value)


def _coerce(spec: FieldSpec, operator: str, value: Any) -> Any:
    if operator in ("is_empty", "is_not_empty"):
        return None
    if operator in ("in", "not_in"):
        if not isinstance(value, list) or not value:
            raise ValueError("Pick at least one value.")
        if len(value) > MAX_LIST_VALUES:
            raise ValueError(f"Use at most {MAX_LIST_VALUES} values.")
        return [_scalar(spec, item) for item in value]
    if value is None or value == "":
        raise ValueError("Enter a value.")
    return _scalar(spec, value)


def _scalar(spec: FieldSpec, value: Any) -> Any:
    kind = spec.type
    if kind in ("string", "tags"):
        if not isinstance(value, (str, int, float)) or isinstance(value, bool):
            raise ValueError("Must be text.")
        text = str(value).strip()
        if not text:
            raise ValueError("Enter a value.")
        if len(text) > MAX_STRING:
            raise ValueError(f"Must be at most {MAX_STRING} characters.")
        return text
    if kind == "enum":
        allowed = {key for key, _ in spec.choices}
        if value not in allowed:
            raise ValueError(f"Must be one of: {', '.join(sorted(allowed))}.")
        return value
    if kind == "number":
        if isinstance(value, bool):
            raise ValueError("Must be a number.")
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError("Must be a number.") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError("Must be a number.")
        return number
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValueError("Must be true or false.")
        return value
    if kind in ("user", "lists"):
        try:
            return uuid.UUID(str(value))
        except ValueError:
            raise ValueError("Must be an id.") from None
    if kind == "date":
        return _parse_date(value)
    raise ValueError("Unsupported value.")  # pragma: no cover


def _parse_date(value: Any) -> str:
    """Keep the original text (ISO date/datetime or "-30d" = 30 days ago); checked here, resolved at compile."""
    if not isinstance(value, str):
        raise ValueError("Must be a date (YYYY-MM-DD) or a relative date like -30d.")
    text = value.strip()
    if _RELATIVE.match(text):
        return text
    try:
        if len(text) == 10:
            date.fromisoformat(text)
        else:
            datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Must be a date (YYYY-MM-DD) or a relative date like -30d.") from None
    return text


def resolve_date(text: str, *, now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    if match := _RELATIVE.match(text):
        return now - timedelta(days=int(match.group(1)))
    if len(text) == 10:
        return datetime.combine(date.fromisoformat(text), time.min, tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def field_keys(group: Group) -> set[str]:
    keys: set[str] = set()
    for child in group.children:
        keys |= field_keys(child) if isinstance(child, Group) else {child.spec.key}
    return keys


def iter_conditions(group: Group) -> list[Condition]:
    out: list[Condition] = []
    for child in group.children:
        out.extend(iter_conditions(child) if isinstance(child, Group) else [child])
    return out


# ─── Compilation ───────────────────────────────────────────────────────────────


def compile_group(group: Group, organization_id: uuid.UUID, *, now: datetime | None = None) -> ColumnElement[bool] | None:
    """SQL expression for a group, or None when it constrains nothing."""
    parts = []
    for child in group.children:
        expr = (
            compile_group(child, organization_id, now=now)
            if isinstance(child, Group)
            else compile_condition(child, organization_id, now=now)
        )
        if expr is not None:
            parts.append(expr)
    if not parts:
        return None
    if len(parts) == 1:
        return parts[0]
    return and_(*parts) if group.op == "and" else or_(*parts)


def compile_rules(group: Group, organization_id: uuid.UUID, *, now: datetime | None = None) -> ColumnElement[bool]:
    return compile_group(group, organization_id, now=now) if group.children else true()  # type: ignore[return-value]


def _empty(column: ColumnElement[Any], spec: FieldSpec) -> ColumnElement[bool]:
    if spec.type == "string":
        return or_(column.is_(None), func.trim(column) == "")
    return column.is_(None)


def compile_condition(cond: Condition, organization_id: uuid.UUID, *, now: datetime | None = None) -> ColumnElement[bool]:
    spec, op, value = cond.spec, cond.operator, cond.value

    if spec.type == "tags":
        if op == "is_empty":
            return not_(tags_exist(spec, organization_id, None))
        if op == "is_not_empty":
            return tags_exist(spec, organization_id, None)
        has = tags_exist(spec, organization_id, value)
        return has if op == "in" else not_(has)

    if spec.type == "lists":
        has = lists_exist(organization_id, value)
        return has if op == "in" else not_(has)

    assert spec.column is not None
    column = spec.column()
    if op == "is_empty":
        return _empty(column, spec)
    if op == "is_not_empty":
        return not_(_empty(column, spec))

    if spec.type == "enum" and spec.null_choice:
        return _enum_with_null(column, spec, op, value)

    lower: Callable[[Any], Any] = (
        (lambda c: func.lower(c)) if spec.type == "string" and spec.ci else (lambda c: c)
    )
    norm: Callable[[Any], Any] = (lambda v: v.lower()) if spec.type == "string" and spec.ci else (lambda v: v)

    if op == "eq":
        return lower(column) == norm(value)
    if op == "neq":
        return or_(column.is_(None), lower(column) != norm(value))
    if op == "in":
        return lower(column).in_([norm(v) for v in value])
    if op == "not_in":
        return or_(column.is_(None), lower(column).not_in([norm(v) for v in value]))
    if op == "contains":
        escaped = value.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return func.lower(column).like(f"%{escaped}%", escape="\\")
    if op == "gte":
        return column >= value
    if op == "lte":
        return column <= value
    if op in ("before", "after"):
        moment = resolve_date(value, now=now)
        return column < moment if op == "before" else column >= moment
    raise RuleValidationError(errors={cond.path: [f"Unsupported operator {op}."]})  # pragma: no cover


def _enum_with_null(column: ColumnElement[Any], spec: FieldSpec, op: str, value: Any) -> ColumnElement[bool]:
    """Enums where one choice means NULL (verification "unverified")."""
    values = value if isinstance(value, list) else [value]
    named = [v for v in values if v != spec.null_choice]
    wants_null = spec.null_choice in values
    parts = []
    if named:
        parts.append(column.in_(named))
    if wants_null:
        parts.append(column.is_(None))
    if op in ("eq", "in"):
        return or_(*parts) if parts else false()
    # Negative: "not valid" keeps never-checked (NULL) contacts unless
    # "unverified" itself is excluded.
    if wants_null:
        return and_(column.is_not(None), column.not_in(named)) if named else column.is_not(None)
    return or_(column.is_(None), column.not_in(named))


# ─── Summary ───────────────────────────────────────────────────────────────────


def summarize(group: Group, names: dict[str, str] | None = None) -> str:
    """Readable rule summary, e.g. "Industry is SaaS, Employees is at least 50 and ICP score is at least 70"."""
    text = _summarize_group(group, names or {}, top=True)
    return text or "All contacts"


def _summarize_group(group: Group, names: dict[str, str], *, top: bool = False) -> str:
    parts = [
        _summarize_group(child, names) if isinstance(child, Group) else describe_condition(child, names)
        for child in group.children
    ]
    parts = [p for p in parts if p]
    if not parts:
        return ""
    joiner = " or " if group.op == "or" else " and "
    if len(parts) > 2 and group.op == "and":
        text = ", ".join(parts[:-1]) + " and " + parts[-1]
    else:
        text = joiner.join(parts)
    return text if top or len(parts) == 1 else f"({text})"


def _format_value(cond: Condition, value: Any, names: dict[str, str]) -> str:
    spec = cond.spec
    if spec.type in ("user", "lists"):
        return names.get(str(value), "an unknown " + ("user" if spec.type == "user" else "list"))
    if spec.type == "enum":
        return spec.choice_label(value)
    if spec.type == "boolean":
        return "yes" if value else "no"
    if spec.type == "number":
        return f"{value:g}"
    if spec.type == "date" and isinstance(value, str) and (match := _RELATIVE.match(value)):
        return f"{match.group(1)} days ago"
    return f'"{value}"' if spec.type in ("string", "tags") else str(value)


def describe_condition(cond: Condition, names: dict[str, str] | None = None) -> str:
    names = names or {}
    label = cond.spec.label
    op = cond.operator
    if op in ("is_empty", "is_not_empty"):
        return f"{label} {OPERATOR_LABELS[op]}"
    if isinstance(cond.value, list):
        rendered = [_format_value(cond, v, names) for v in cond.value]
        if len(rendered) == 1:
            return f"{label} {'is' if op == 'in' else 'is not'} {rendered[0]}"
        return f"{label} {OPERATOR_LABELS[op]} {', '.join(rendered)}"
    return f"{label} {OPERATOR_LABELS[op]} {_format_value(cond, cond.value, names)}"


def referenced_ids(group: Group) -> tuple[set[uuid.UUID], set[uuid.UUID]]:
    """(user ids, list ids) the rules mention, for summary names and checks."""
    users: set[uuid.UUID] = set()
    lists: set[uuid.UUID] = set()
    for cond in iter_conditions(group):
        if cond.spec.type not in ("user", "lists"):
            continue
        values = cond.value if isinstance(cond.value, list) else [cond.value]
        (users if cond.spec.type == "user" else lists).update(v for v in values if v is not None)
    return users, lists

