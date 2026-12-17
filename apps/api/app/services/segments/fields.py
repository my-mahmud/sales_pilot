"""
The segment field allow-list (PRD 5.6 "Initial filter fields").

Every field a rule may name is declared here with its type, the operators it
accepts and, for enumerations, the allowed values. Nothing else reaches SQL:
rules.py looks the field up here and builds the expression from the column
objects below, never from user text.

Company fields read the contact's *primary* company (`contacts.company_id`,
CRM decision 3). Tag fields match tags on any of the contact's leads, or on
its primary company.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Literal

from sqlalchemy import ColumnElement, and_, exists, func, select
from sqlalchemy.orm import aliased

from app.models.crm.audiences import ContactList, ContactListMembership
from app.models.crm.models import Company, CompanyTag, Contact, Lead, LeadTag, Tag

FieldType = Literal["string", "enum", "number", "date", "boolean", "user", "tags", "lists"]

#: Operators per field type. Negative operators (neq, not_in) also match
#: contacts where the field is empty: "industry is not SaaS" includes
#: contacts with no industry.
OPERATORS: dict[FieldType, tuple[str, ...]] = {
    "string": ("eq", "neq", "in", "not_in", "contains", "is_empty", "is_not_empty"),
    "enum": ("eq", "neq", "in", "not_in", "is_empty", "is_not_empty"),
    "number": ("eq", "neq", "gte", "lte", "is_empty", "is_not_empty"),
    "date": ("before", "after", "is_empty", "is_not_empty"),
    "boolean": ("eq", "is_empty", "is_not_empty"),
    "user": ("eq", "neq", "in", "not_in", "is_empty", "is_not_empty"),
    "tags": ("in", "not_in", "is_empty", "is_not_empty"),
    "lists": ("in", "not_in"),
}

OPERATOR_LABELS: dict[str, str] = {
    "eq": "is",
    "neq": "is not",
    "in": "is any of",
    "not_in": "is none of",
    "contains": "contains",
    "gte": "is at least",
    "lte": "is at most",
    "before": "is before",
    "after": "is after",
    "is_empty": "is empty",
    "is_not_empty": "is not empty",
}

#: The company joined for company.* fields (the contact's primary company).
PrimaryCompany = aliased(Company, name="primary_company")


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    type: FieldType
    group: Literal["contact", "company", "activity", "membership"]
    #: Column expression for scalar fields; None for tags/lists (custom SQL).
    column: Callable[[], ColumnElement[Any]] | None = None
    choices: tuple[tuple[str, str], ...] = ()
    #: Value meaning "no value" in an enum (e.g. "unverified" = NULL status).
    null_choice: str | None = None
    #: Case-insensitive string compare (lower() both sides).
    ci: bool = True
    description: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def operators(self) -> tuple[str, ...]:
        return OPERATORS[self.type]

    def choice_label(self, value: Any) -> str:
        for key, label in self.choices:
            if key == value:
                return label
        return str(value)


_VERIFICATION = (
    ("valid", "Valid"), ("invalid", "Invalid"), ("risky", "Risky"), ("catch_all", "Catch-all"),
    ("unknown", "Unknown"), ("error", "Error"), ("unverified", "Not verified"),
)
_SENIORITY = (
    ("owner", "Owner"), ("c_level", "C-level"), ("vp", "VP"), ("head", "Head"), ("director", "Director"),
    ("manager", "Manager"), ("senior", "Senior"), ("entry", "Entry"), ("intern", "Intern"),
)
_LIFECYCLE = (
    ("new", "New"), ("active", "Active"), ("qualified", "Qualified"), ("disqualified", "Disqualified"),
    ("customer", "Customer"),
)
_SOURCE = (
    ("manual", "Manual"), ("csv_import", "CSV import"), ("google_sheet", "Google Sheet"), ("api", "API"),
    ("lead_backfill", "From leads"),
)
_BANDS = (("A", "A"), ("B", "B"), ("C", "C"), ("D", "D"))
_SIZE = (
    ("1", "1"), ("2-10", "2-10"), ("11-50", "11-50"), ("51-200", "51-200"), ("201-1000", "201-1000"),
    ("1001-5000", "1001-5000"), ("5000+", "5000+"),
)


def _full_name() -> ColumnElement[Any]:
    return func.nullif(func.concat_ws(" ", Contact.first_name, Contact.last_name), "")


FIELDS: dict[str, FieldSpec] = {
    spec.key: spec
    for spec in (
        FieldSpec("contact.name", "Name", "string", "contact", _full_name),
        FieldSpec("contact.email", "Email", "string", "contact", lambda: Contact.email_normalized),
        FieldSpec(
            "contact.email_domain", "Email domain", "string", "contact",
            lambda: func.nullif(func.split_part(Contact.email_normalized, "@", 2), ""),
            description="The part after @, e.g. acme.com",
        ),
        FieldSpec(
            "contact.verification_status", "Email verification", "enum", "contact",
            lambda: Contact.email_verification_status, choices=_VERIFICATION, null_choice="unverified", ci=False,
        ),
        FieldSpec("contact.job_title", "Job title", "string", "contact", lambda: Contact.job_title),
        FieldSpec("contact.seniority", "Seniority", "enum", "contact", lambda: Contact.seniority, choices=_SENIORITY, ci=False),
        FieldSpec("contact.department", "Department", "string", "contact", lambda: Contact.department),
        FieldSpec("contact.country", "Country", "string", "contact", lambda: Contact.country),
        FieldSpec("contact.source", "Source", "enum", "contact", lambda: Contact.source, choices=_SOURCE, ci=False),
        FieldSpec("contact.owner", "Owner", "user", "contact", lambda: Contact.owner_id),
        FieldSpec(
            "contact.lifecycle_status", "Lifecycle", "enum", "contact", lambda: Contact.lifecycle_status,
            choices=_LIFECYCLE, ci=False,
        ),
        FieldSpec("contact.icp_score", "ICP score", "number", "contact", lambda: Contact.icp_score, extra={"min": 0, "max": 100}),
        FieldSpec("contact.icp_band", "ICP band", "enum", "contact", lambda: Contact.icp_band, choices=_BANDS, ci=False),
        FieldSpec("contact.is_decision_maker", "Decision maker", "boolean", "contact", lambda: Contact.is_decision_maker),
        FieldSpec("contact.tags", "Tags", "tags", "contact", description="Tags on the contact's leads"),
        FieldSpec("contact.created_at", "Created", "date", "activity", lambda: Contact.created_at),
        FieldSpec("contact.last_activity_at", "Last activity", "date", "activity", lambda: Contact.last_activity_at),
        FieldSpec("company.name", "Company name", "string", "company", lambda: PrimaryCompany.name),
        FieldSpec("company.domain", "Company domain", "string", "company", lambda: PrimaryCompany.domain),
        FieldSpec("company.industry", "Industry", "string", "company", lambda: PrimaryCompany.industry),
        FieldSpec("company.employee_count", "Employees", "number", "company", lambda: PrimaryCompany.employee_count),
        FieldSpec("company.size_range", "Company size", "enum", "company", lambda: PrimaryCompany.size_range, choices=_SIZE, ci=False),
        FieldSpec("company.country", "Company country", "string", "company", lambda: PrimaryCompany.country),
        FieldSpec("company.tags", "Company tags", "tags", "company", description="Tags on the primary company"),
        FieldSpec("membership.list", "In list", "lists", "membership", description="Member of a static list"),
    )
}


def uses_company(field_keys: set[str]) -> bool:
    return any(key.startswith("company.") and FIELDS[key].type != "tags" for key in field_keys)


def tags_exist(spec: FieldSpec, organization_id: uuid.UUID, names: list[str] | None) -> ColumnElement[bool]:
    """EXISTS a tag (optionally one of `names`, case-insensitive) on the contact's leads or primary company."""
    if spec.key == "contact.tags":
        query = (
            select(LeadTag.lead_id)
            .join(Lead, Lead.id == LeadTag.lead_id)
            .join(Tag, Tag.id == LeadTag.tag_id)
            .where(Lead.contact_id == Contact.id, Lead.deleted_at.is_(None), Tag.organization_id == organization_id)
        )
    else:
        query = (
            select(CompanyTag.company_id)
            .join(Tag, Tag.id == CompanyTag.tag_id)
            .where(CompanyTag.company_id == Contact.company_id, Tag.organization_id == organization_id)
        )
    if names is not None:
        query = query.where(func.lower(Tag.name).in_([n.lower() for n in names]))
    return exists(query)


def lists_exist(organization_id: uuid.UUID, list_ids: list[uuid.UUID]) -> ColumnElement[bool]:
    """Member of any of these lists. A deleted list has no members as far as
    rules go (its membership rows are kept for history); an archived list
    still counts, since archiving only hides it."""
    return exists(
        select(ContactListMembership.id)
        .join(ContactList, ContactList.id == ContactListMembership.list_id)
        .where(
            and_(
                ContactListMembership.contact_id == Contact.id,
                ContactListMembership.organization_id == organization_id,
                ContactListMembership.list_id.in_(list_ids),
                ContactList.deleted_at.is_(None),
            )
        )
    )


def describe_fields() -> list[dict[str, Any]]:
    """What the builder UI needs: fields, operators, choices."""
    return [
        {
            "key": spec.key,
            "label": spec.label,
            "type": spec.type,
            "group": spec.group,
            "operators": [{"key": op, "label": OPERATOR_LABELS[op]} for op in spec.operators],
            "choices": [{"value": v, "label": label} for v, label in spec.choices],
            "description": spec.description or None,
            **({"min": spec.extra["min"], "max": spec.extra["max"]} if "min" in spec.extra else {}),
        }
        for spec in FIELDS.values()
    ]
