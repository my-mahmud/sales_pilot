"""
Possible-duplicate detection and the review queue (PRD DQ-04, DQ-07;
CRM decision 8).

Exact normalized email is never a "possible" duplicate: the database refuses
a second live contact with the same email (uq_contacts_org_email_norm), and
ingestion links to the existing one. Every other signal only queues a pair
for a person to review; nothing here merges automatically.

Signals (strongest wins when a pair matches more than one):

| signal              | rule                                                     | score |
|---------------------|----------------------------------------------------------|-------|
| `phone`             | same normalized phone                                     | 0.90  |
| `name_company`      | same first + last name (case-insensitive), same company   | 0.80  |
| `name_email_domain` | same first + last name, same work email domain            | 0.60  |

Pairs are stored once (record_a_id < record_b_id). A dismissed pair is never
reopened by a later scan.
"""

from __future__ import annotations


import uuid
from datetime import datetime, timezone

from sqlalchemy import String, and_, cast, func, literal, or_, select, union_all, update
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.exceptions.errors import ConflictError, NotFoundError
from app.models.crm.models import Activity, Company, Contact, Lead
from app.models.crm.relationships import DuplicateCandidate
from app.models.enums import AuditActionEnum
from app.models.identity.models import User
from app.repositories.audit_log_repository import AuditLogRepository
from app.schemas.crm import DuplicateCandidateResponse, DuplicateContactSummary

FREE_EMAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.uk", "hotmail.com", "outlook.com", "live.com",
    "msn.com", "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "gmx.de",
    "mail.com", "yandex.com", "zoho.com", "qq.com", "163.com",
})

SIGNAL_SCORES = {"phone": 0.9, "name_company": 0.8, "name_email_domain": 0.6}

#: Fields shown side by side and choosable in a merge (same list MergeService uses).
COMPARE_FIELDS = (
    "first_name", "last_name", "email", "phone", "job_title", "department", "seniority", "linkedin_url",
    "twitter_handle", "country", "timezone", "is_decision_maker", "lifecycle_status", "owner_id", "company_id",
)


def candidate_pairs_query(organization_id: uuid.UUID, contact_ids: list[uuid.UUID] | None = None):
    """SELECT (a, b, signal, score, evidence) for every possible pair in the
    org, or only pairs touching `contact_ids`."""
    c1, c2 = aliased(Contact), aliased(Contact)

    def scoped(*conditions):
        base = [
            c1.organization_id == organization_id, c2.organization_id == organization_id,
            c1.id < c2.id, c1.deleted_at.is_(None), c2.deleted_at.is_(None), *conditions,
        ]
        if contact_ids:
            base.append(or_(c1.id.in_(contact_ids), c2.id.in_(contact_ids)))
        return and_(*base)

    same_name = and_(
        c1.first_name.is_not(None), c1.last_name.is_not(None),
        func.lower(c1.first_name) == func.lower(c2.first_name),
        func.lower(c1.last_name) == func.lower(c2.last_name),
    )
    domain1 = func.split_part(c1.email_normalized, "@", 2)
    domain2 = func.split_part(c2.email_normalized, "@", 2)

    phone = select(
        c1.id.label("a"), c2.id.label("b"), literal("phone").label("signal"),
        literal(SIGNAL_SCORES["phone"]).label("score"),
        func.jsonb_build_object("phone", c1.normalized_phone).label("evidence"),
    ).select_from(c1).join(c2, scoped(c1.normalized_phone.is_not(None), c1.normalized_phone == c2.normalized_phone))

    name_company = select(
        c1.id, c2.id, literal("name_company"), literal(SIGNAL_SCORES["name_company"]),
        func.jsonb_build_object("name", func.concat_ws(" ", c1.first_name, c1.last_name), "company_id", cast(c1.company_id, String)),
    ).select_from(c1).join(c2, scoped(same_name, c1.company_id.is_not(None), c1.company_id == c2.company_id))

    name_domain = select(
        c1.id, c2.id, literal("name_email_domain"), literal(SIGNAL_SCORES["name_email_domain"]),
        func.jsonb_build_object("name", func.concat_ws(" ", c1.first_name, c1.last_name), "email_domain", domain1),
    ).select_from(c1).join(c2, scoped(
        same_name, c1.email_normalized.is_not(None), c2.email_normalized.is_not(None),
        domain1 == domain2, domain1.not_in(FREE_EMAIL_DOMAINS),
    ))
    return union_all(phone, name_company, name_domain)


class DuplicateService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditLogRepository(db)

    async def detect(self, organization_id: uuid.UUID, contact_ids: list[uuid.UUID] | None = None) -> int:
        """Queue possible duplicates; returns how many pairs are new or got a
        stronger signal. No commit."""
        pairs = candidate_pairs_query(organization_id, contact_ids).subquery()
        # One row per pair: the strongest signal.
        best = (
            select(pairs.c.a, pairs.c.b, pairs.c.signal, pairs.c.score, pairs.c.evidence)
            .distinct(pairs.c.a, pairs.c.b)
            .order_by(pairs.c.a, pairs.c.b, pairs.c.score.desc())
        ).subquery()
        source = select(
            func.gen_random_uuid(), literal(organization_id, PG_UUID(as_uuid=True)), literal("contact"), best.c.a, best.c.b,
            best.c.signal, best.c.score, best.c.evidence, literal("open"),
        )
        insert = pg_insert(DuplicateCandidate.__table__).from_select(
            ["id", "organization_id", "entity_type", "record_a_id", "record_b_id", "signal", "score", "evidence", "status"],
            source,
        )
        statement = insert.on_conflict_do_update(
            index_elements=["organization_id", "entity_type", "record_a_id", "record_b_id"],
            set_={"signal": insert.excluded.signal, "score": insert.excluded.score,
                  "evidence": insert.excluded.evidence, "updated_at": func.now()},
            where=and_(
                DuplicateCandidate.__table__.c.status == "open",
                DuplicateCandidate.__table__.c.score < insert.excluded.score,
            ),
        )
        result = await self.db.execute(statement)
        return result.rowcount or 0

    async def detect_and_commit(self, organization_id: uuid.UUID, contact_ids: list[uuid.UUID]) -> None:
        """Best effort after a contact create/edit: a failure here must never
        fail the user's save."""
        try:
            await self.detect(organization_id, contact_ids)
            await self.db.commit()
        except Exception:  # noqa: BLE001
            await self.db.rollback()

    # ─── Review queue ───────────────────────────────────────────────────

    async def list(
        self, organization_id: uuid.UUID, *, status: str = "open", contact_id: uuid.UUID | None = None,
        page: int = 1, page_size: int = 25,
    ) -> tuple[list[DuplicateCandidateResponse], int]:
        a, b = aliased(Contact), aliased(Contact)
        query = (
            select(DuplicateCandidate)
            .join(a, a.id == DuplicateCandidate.record_a_id)
            .join(b, b.id == DuplicateCandidate.record_b_id)
            .where(DuplicateCandidate.organization_id == organization_id, DuplicateCandidate.status == status)
        )
        if status == "open":
            # A pair whose contact was merged or deleted is no longer reviewable.
            query = query.where(a.deleted_at.is_(None), b.deleted_at.is_(None))
        if contact_id is not None:
            query = query.where(or_(DuplicateCandidate.record_a_id == contact_id, DuplicateCandidate.record_b_id == contact_id))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = list(await self.db.scalars(
            query.order_by(DuplicateCandidate.score.desc(), DuplicateCandidate.created_at.desc(), DuplicateCandidate.id)
            .offset((page - 1) * page_size).limit(page_size)
        ))
        return await self._serialize(organization_id, rows), total

    async def get(self, organization_id: uuid.UUID, candidate_id: uuid.UUID) -> DuplicateCandidate:
        row = await self.db.scalar(select(DuplicateCandidate).where(
            DuplicateCandidate.id == candidate_id, DuplicateCandidate.organization_id == organization_id,
        ))
        if row is None:
            raise NotFoundError("Possible duplicate not found.")
        return row

    async def get_response(self, organization_id: uuid.UUID, candidate_id: uuid.UUID) -> DuplicateCandidateResponse:
        return (await self._serialize(organization_id, [await self.get(organization_id, candidate_id)]))[0]

    async def dismiss(self, organization_id: uuid.UUID, candidate_id: uuid.UUID, *, actor: User) -> DuplicateCandidateResponse:
        row = await self.get(organization_id, candidate_id)
        if row.status == "merged":
            raise ConflictError("These contacts were already merged.")
        if row.status != "dismissed":
            row.status = "dismissed"
            row.resolved_by = actor.id
            row.resolved_at = datetime.now(timezone.utc)
            await self.audit.record(
                organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
                action=AuditActionEnum.UPDATE, resource_type="duplicate_candidate", resource_id=row.id,
                changes={"status": {"from": "open", "to": "dismissed"}},
            )
            await self.db.commit()
        return await self.get_response(organization_id, candidate_id)

    async def resolve_merged(
        self, organization_id: uuid.UUID, survivor_id: uuid.UUID, merged_id: uuid.UUID, actor_id: uuid.UUID | None,
    ) -> None:
        """After a merge: the merged pair is closed, and every other open pair
        that pointed at the merged-away contact is closed too (the survivor is
        re-checked by the caller). No commit."""
        now = datetime.now(timezone.utc)
        await self.db.execute(
            update(DuplicateCandidate)
            .where(
                DuplicateCandidate.organization_id == organization_id, DuplicateCandidate.status == "open",
                or_(DuplicateCandidate.record_a_id == merged_id, DuplicateCandidate.record_b_id == merged_id),
            )
            .values(status="merged", resolved_by=actor_id, resolved_at=now)
        )

    async def open_count(self, organization_id: uuid.UUID) -> int:
        a, b = aliased(Contact), aliased(Contact)
        return await self.db.scalar(
            select(func.count()).select_from(DuplicateCandidate)
            .join(a, a.id == DuplicateCandidate.record_a_id).join(b, b.id == DuplicateCandidate.record_b_id)
            .where(DuplicateCandidate.organization_id == organization_id, DuplicateCandidate.status == "open",
                   a.deleted_at.is_(None), b.deleted_at.is_(None))
        ) or 0

    async def _serialize(self, organization_id: uuid.UUID, rows: list[DuplicateCandidate]) -> list[DuplicateCandidateResponse]:
        ids = {r.record_a_id for r in rows} | {r.record_b_id for r in rows}
        summaries = await contact_summaries(self.db, organization_id, list(ids))
        return [
            DuplicateCandidateResponse(
                id=str(r.id), signal=r.signal, score=r.score, evidence=r.evidence, status=r.status,
                resolved_at=r.resolved_at, created_at=r.created_at,
                record_a=summaries.get(r.record_a_id), record_b=summaries.get(r.record_b_id),
            )
            for r in rows
        ]


async def contact_summaries(
    db: AsyncSession, organization_id: uuid.UUID, ids: list[uuid.UUID],
) -> dict[uuid.UUID, DuplicateContactSummary]:
    if not ids:
        return {}
    contacts = list(await db.scalars(select(Contact).where(Contact.organization_id == organization_id, Contact.id.in_(ids))))
    company_ids = {c.company_id for c in contacts if c.company_id}
    companies = {
        cid: name for cid, name in (await db.execute(select(Company.id, Company.name).where(Company.id.in_(company_ids)))).all()
    } if company_ids else {}
    owner_ids = {c.owner_id for c in contacts if c.owner_id}
    owners = {
        uid: name for uid, name in (await db.execute(select(User.id, func.concat_ws(" ", User.first_name, User.last_name)).where(User.id.in_(owner_ids)))).all()
    } if owner_ids else {}
    leads = dict((await db.execute(
        select(Lead.contact_id, func.count()).where(Lead.contact_id.in_(ids), Lead.deleted_at.is_(None)).group_by(Lead.contact_id)
    )).all())
    activities = dict((await db.execute(
        select(Activity.contact_id, func.count()).where(Activity.organization_id == organization_id, Activity.contact_id.in_(ids))
        .group_by(Activity.contact_id)
    )).all())
    out: dict[uuid.UUID, DuplicateContactSummary] = {}
    for c in contacts:
        fields = {}
        for f in COMPARE_FIELDS:
            value = getattr(c, f)
            fields[f] = str(value) if isinstance(value, uuid.UUID) else value
        fields["company_name"] = companies.get(c.company_id) if c.company_id else None
        fields["owner_name"] = owners.get(c.owner_id) if c.owner_id else None
        out[c.id] = DuplicateContactSummary(
            id=str(c.id), full_name=c.full_name, first_name=c.first_name, last_name=c.last_name, email=c.email,
            phone=c.phone, job_title=c.job_title, company_name=companies.get(c.company_id) if c.company_id else None,
            lifecycle_status=c.lifecycle_status, source=c.source, lead_count=leads.get(c.id, 0),
            activity_count=activities.get(c.id, 0), created_at=c.created_at, archived_at=c.archived_at, fields=fields,
        )
    return out
