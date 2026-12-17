"""
Contact merge with a recovery path (PRD 5.2 merge rules, DQ-07, DQ-08, CRM-11).

Merging contact B ("merged") into A ("survivor"):
1. Both rows are locked (FOR UPDATE, in id order), so two people merging the
   same pair at once get one merge and one 409.
2. Field values: for each field in COMPARE_FIELDS, `field_choices[field]`
   names the contact whose value wins. Fields not chosen keep the survivor's
   value, or take the merged contact's when the survivor has none
   ("retain non-conflicting useful values").
3. Every related row moves to the survivor with set-based UPDATEs (thousands
   of activities move in one statement): leads, activities, notes, company
   relationships, verification runs, import rows (source references) and —
   from Phase 5 — list memberships. The ids moved are recorded.
4. B is soft-deleted (deleted_at) with `metadata.merged_into`; its row and
   everything about it stays in the database.
5. A `contact_merges` row keeps B's full snapshot, the survivor's old values
   and the moved ids; an audit entry and a timeline event are written.

`revert` puts B back, restores A's old values and moves the recorded rows
back. Rows created after the merge stay with the survivor.
"""

from __future__ import annotations


import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import ConflictError, NotFoundError, ValidationError
from app.models.crm.acquisition import ImportRow
from app.models.crm.models import Activity, Contact, Lead, Note
from app.models.crm.relationships import ContactCompanyRelationship as Rel
from app.models.crm.relationships import ContactMerge
from app.models.crm.verification import EmailVerificationRun
from app.models.enums import ActivityTypeEnum, AuditActionEnum
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.audit_log_repository import AuditLogRepository
from app.services.crm.duplicate_service import COMPARE_FIELDS, DuplicateService

#: Copied together with `email` so the verdict always describes the address.
_EMAIL_COMPANIONS = ("email_verification_status", "email_verified_at", "email_verified_by", "email_valid")

#: table key -> (model, contact column). Simple re-pointing moves.
_SIMPLE_MOVES: dict[str, tuple[Any, Any]] = {
    "leads": (Lead, Lead.contact_id),
    "activities": (Activity, Activity.contact_id),
    "notes": (Note, Note.contact_id),
    "verification_runs": (EmailVerificationRun, EmailVerificationRun.contact_id),
    "import_rows": (ImportRow, ImportRow.contact_id),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _json(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def snapshot(contact: Contact) -> dict[str, Any]:
    return {attr.key: _json(getattr(contact, attr.key)) for attr in inspect(Contact).column_attrs}


def resolve_fields(
    survivor: Contact, merged: list[Contact], choices: dict[str, uuid.UUID],
) -> dict[str, Any]:
    """Pure: the survivor's new values for the fields that change."""
    by_id = {c.id: c for c in [survivor, *merged]}
    out: dict[str, Any] = {}
    for field in COMPARE_FIELDS:
        current = getattr(survivor, field)
        chosen = choices.get(field)
        if chosen is not None:
            value = getattr(by_id[chosen], field)
        elif current in (None, ""):
            value = next((getattr(c, field) for c in merged if getattr(c, field) not in (None, "")), current)
        else:
            value = current
        if value != current:
            out[field] = value
    if "email" in out:
        source = by_id[choices["email"]] if "email" in choices else next(c for c in merged if c.email == out["email"])
        for companion in _EMAIL_COMPANIONS:
            out[companion] = getattr(source, companion)
    return out


class MergeService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.audit = AuditLogRepository(db)
        self.activities = ActivityRepository(db)
        self.duplicates = DuplicateService(db)

    async def merge(
        self, organization_id: uuid.UUID, survivor_id: uuid.UUID, *, merge_ids: list[uuid.UUID],
        field_choices: dict[str, str], actor: User, duplicate_candidate_id: uuid.UUID | None = None,
    ) -> list[ContactMerge]:
        merge_ids = list(dict.fromkeys(merge_ids))
        if survivor_id in merge_ids:
            raise ValidationError(errors={"merge_ids": ["A contact can't be merged into itself."]})
        all_ids = sorted([survivor_id, *merge_ids])
        rows = {c.id: c for c in await self.db.scalars(
            select(Contact).where(Contact.id.in_(all_ids), Contact.organization_id == organization_id)
            .order_by(Contact.id).with_for_update().execution_options(populate_existing=True)
        )}
        survivor = rows.get(survivor_id)
        if survivor is None or survivor.deleted_at is not None:
            raise NotFoundError("Contact not found.")
        merged: list[Contact] = []
        for merge_id in merge_ids:
            contact = rows.get(merge_id)
            if contact is None:
                raise NotFoundError("Contact to merge not found.")
            if contact.deleted_at is not None:
                raise ConflictError("That contact was already merged or deleted.", meta={"contact_id": str(merge_id)})
            merged.append(contact)

        choices = self._parse_choices(field_choices, {survivor_id, *merge_ids})
        new_values = resolve_fields(survivor, merged, choices)
        survivor_before = {k: _json(getattr(survivor, k)) for k in new_values}

        records: list[ContactMerge] = []
        for contact in merged:
            records.append(await self._merge_one(organization_id, survivor, contact, actor, choices, duplicate_candidate_id))

        # Merged contacts are soft-deleted now, so their email is free to move.
        await self.db.flush()
        for key, value in new_values.items():
            if key == "company_id":
                continue
            setattr(survivor, key, value)
        survivor.updated_by = actor.id
        if "company_id" in new_values:
            from app.services.crm.relationship_service import RelationshipService

            await RelationshipService(self.db).apply_pointer_change(survivor, new_values["company_id"], actor_id=actor.id)
            survivor.company_id = new_values["company_id"]
        for record in records:
            record.survivor_before = survivor_before
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError("These contacts changed while merging. Reload and try again.") from exc

        await self.audit.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.MERGE, resource_type="contact", resource_id=survivor.id,
            changes={
                "merged_ids": [str(c.id) for c in merged],
                "fields": {k: {"from": survivor_before[k], "to": _json(v)} for k, v in new_values.items()},
                "moved": [r.moved_counts for r in records],
            },
        )
        await self.db.commit()
        await self.duplicates.detect_and_commit(organization_id, [survivor.id])
        from app.services.icp.triggers import records_changed

        await records_changed(self.db, organization_id, "contact", [survivor.id], set(new_values) | {"company_id"})
        return records

    async def _merge_one(
        self, organization_id: uuid.UUID, survivor: Contact, merged: Contact, actor: User,
        choices: dict[str, uuid.UUID], duplicate_candidate_id: uuid.UUID | None,
    ) -> ContactMerge:
        moved_ids: dict[str, list[str]] = {}
        counts: dict[str, int] = {}
        for key, (model, column) in _SIMPLE_MOVES.items():
            ids = list(await self.db.scalars(select(model.id).where(column == merged.id)))
            if ids:
                await self.db.execute(
                    update(model).where(model.id.in_(ids)).values({column.key: survivor.id})
                    .execution_options(synchronize_session=False)
                )
            moved_ids[key] = [str(i) for i in ids]
            counts[key] = len(ids)
        moved_ids["relationships"], rel_states = await self._move_relationships(survivor, merged)
        counts["relationships"] = len(moved_ids["relationships"])
        for key, ids in (await self._move_extra(organization_id, survivor, merged)).items():
            moved_ids[key] = ids
            counts[key] = len(ids)

        merged_snapshot = snapshot(merged)
        merged_snapshot["_relationship_states"] = rel_states
        merged.deleted_at = _now()
        merged.updated_by = actor.id
        merged.metadata_ = {**(merged.metadata_ or {}), "merged_into": str(survivor.id)}
        if merged.last_activity_at and (survivor.last_activity_at is None or survivor.last_activity_at < merged.last_activity_at):
            survivor.last_activity_at = merged.last_activity_at

        record = ContactMerge(
            organization_id=organization_id, survivor_id=survivor.id, merged_id=merged.id,
            duplicate_candidate_id=duplicate_candidate_id, merged_snapshot=merged_snapshot, survivor_before={},
            field_choices={k: str(v) for k, v in choices.items()} or None,
            moved_counts=counts, moved_ids=moved_ids, merged_by=actor.id, merged_at=_now(),
            created_by=actor.id, updated_by=actor.id,
        )
        self.db.add(record)
        await self.db.flush()
        await self.duplicates.resolve_merged(organization_id, survivor.id, merged.id, actor.id)
        await self.activities.record(
            organization_id=organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_MERGED,
            contact_id=survivor.id, summary=f"{merged.full_name or 'A contact'} merged into this contact",
            entity_type="contact_merge", entity_id=record.id,
            metadata={"merged_id": str(merged.id), "moved": counts}, idempotency_key=f"merge:{record.id}",
        )
        return record

    async def _move_relationships(self, survivor: Contact, merged: Contact) -> tuple[list[str], dict[str, dict]]:
        """Move B's company relationships to A. A keeps its own primary; a
        current B relationship to a company A already works with is ended
        (kept as history) instead of duplicated."""
        rels = list(await self.db.scalars(select(Rel).where(Rel.contact_id == merged.id, Rel.deleted_at.is_(None))))
        if not rels:
            return [], {}
        survivor_current = set(await self.db.scalars(
            select(Rel.company_id).where(Rel.contact_id == survivor.id, Rel.ended_at.is_(None), Rel.deleted_at.is_(None))
        ))
        survivor_has_primary = await self.db.scalar(
            select(func.count()).select_from(Rel)
            .where(Rel.contact_id == survivor.id, Rel.is_primary, Rel.ended_at.is_(None), Rel.deleted_at.is_(None))
        )
        states: dict[str, dict] = {}
        for rel in rels:
            states[str(rel.id)] = {"is_primary": rel.is_primary, "ended_at": _json(rel.ended_at)}
            if rel.ended_at is None and rel.company_id in survivor_current:
                rel.ended_at = _now()
                rel.is_primary = False
            elif rel.is_primary and survivor_has_primary:
                rel.is_primary = False
        # Clear B's primary flags before re-pointing so the one-primary index holds.
        await self.db.flush()
        await self.db.execute(
            update(Rel).where(Rel.id.in_([r.id for r in rels])).values(contact_id=survivor.id)
            .execution_options(synchronize_session=False)
        )
        if not survivor_has_primary:
            primary = next((r for r in rels if r.is_primary and r.ended_at is None), None)
            if primary is not None:
                survivor.company_id = primary.company_id
        return [str(r.id) for r in rels], states

    async def _move_extra(self, organization_id: uuid.UUID, survivor: Contact, merged: Contact) -> dict[str, list[str]]:
        """Extension point for tables added by later phases (list memberships)."""
        from app.services.crm.merge_extensions import move_extra

        return await move_extra(self.db, organization_id, survivor.id, merged.id)

    # ─── Recovery ───────────────────────────────────────────────────────

    async def revert(self, organization_id: uuid.UUID, merge_id: uuid.UUID, *, actor: User) -> ContactMerge:
        record = await self.get(organization_id, merge_id)
        if record.reverted_at is not None:
            raise ConflictError("This merge was already undone.")
        later = await self.db.scalar(select(func.count()).select_from(ContactMerge).where(
            ContactMerge.organization_id == organization_id, ContactMerge.merged_id == record.survivor_id,
            ContactMerge.reverted_at.is_(None),
        ))
        if later:
            raise ConflictError("The surviving contact was itself merged later. Undo that merge first.")
        ids = sorted([record.survivor_id, record.merged_id])
        rows = {c.id: c for c in await self.db.scalars(
            select(Contact).where(Contact.id.in_(ids), Contact.organization_id == organization_id)
            .order_by(Contact.id).with_for_update().execution_options(populate_existing=True)
        )}
        survivor, merged = rows.get(record.survivor_id), rows.get(record.merged_id)
        if survivor is None or merged is None or survivor.deleted_at is not None:
            raise ConflictError("The contacts in this merge no longer exist, so it can't be undone.")

        # 1. Survivor gets its old values back (frees the merged contact's email).
        for key, value in (record.survivor_before or {}).items():
            if key == "company_id":
                continue
            setattr(survivor, key, _parse(Contact, key, value))
        survivor.updated_by = actor.id
        await self.db.flush()
        # 2. Merged contact comes back.
        merged.deleted_at = None
        merged.updated_by = actor.id
        meta = dict(merged.metadata_ or {})
        meta.pop("merged_into", None)
        merged.metadata_ = meta or None
        try:
            await self.db.flush()
        except IntegrityError as exc:
            await self.db.rollback()
            raise ConflictError(
                "Another contact now uses this email, so the merge can't be undone. Change that contact's email first."
            ) from exc
        # 3. Moved rows go back.
        restored: dict[str, int] = {}
        for key, (model, column) in _SIMPLE_MOVES.items():
            moved = [uuid.UUID(i) for i in (record.moved_ids or {}).get(key, [])]
            if moved:
                result = await self.db.execute(
                    update(model).where(model.id.in_(moved), column == survivor.id).values({column.key: merged.id})
                    .execution_options(synchronize_session=False)
                )
                restored[key] = result.rowcount or 0
        rel_ids = [uuid.UUID(i) for i in (record.moved_ids or {}).get("relationships", [])]
        states = (record.merged_snapshot or {}).get("_relationship_states", {})
        for rel in await self.db.scalars(select(Rel).where(Rel.id.in_(rel_ids), Rel.contact_id == survivor.id)):
            state = states.get(str(rel.id), {})
            rel.contact_id = merged.id
            rel.is_primary = False
            rel.ended_at = _parse(Rel, "ended_at", state.get("ended_at"))
        await self.db.flush()
        for rel in await self.db.scalars(select(Rel).where(Rel.id.in_(rel_ids), Rel.contact_id == merged.id)):
            if states.get(str(rel.id), {}).get("is_primary") and rel.ended_at is None:
                rel.is_primary = True
        await self.db.flush()
        from app.services.crm.merge_extensions import revert_extra

        restored.update(await revert_extra(self.db, organization_id, record, survivor.id, merged.id))
        # The survivor's old primary company becomes primary again.
        old_company = (record.survivor_before or {}).get("company_id")
        if "company_id" in (record.survivor_before or {}):
            await self.db.execute(update(Rel).where(
                Rel.contact_id == survivor.id, Rel.is_primary, Rel.ended_at.is_(None), Rel.deleted_at.is_(None),
            ).values(is_primary=False).execution_options(synchronize_session="fetch"))
            await self.db.flush()
            if old_company:
                await self.db.execute(update(Rel).where(
                    Rel.contact_id == survivor.id, Rel.company_id == uuid.UUID(old_company),
                    Rel.ended_at.is_(None), Rel.deleted_at.is_(None),
                ).values(is_primary=True).execution_options(synchronize_session="fetch"))
        # Pointers follow the relationships (rules in relationship_service.py).
        for contact in (survivor, merged):
            primary = await self.db.scalar(select(Rel.company_id).where(
                Rel.contact_id == contact.id, Rel.is_primary, Rel.ended_at.is_(None), Rel.deleted_at.is_(None)))
            contact.company_id = primary

        record.reverted_at = _now()
        record.reverted_by = actor.id
        if record.duplicate_candidate_id:
            from app.models.crm.relationships import DuplicateCandidate

            await self.db.execute(update(DuplicateCandidate).where(DuplicateCandidate.id == record.duplicate_candidate_id)
                                  .values(status="open", resolved_by=None, resolved_at=None))
        for contact, text_ in ((survivor, f"Merge with {merged.full_name} undone"), (merged, f"Restored from merge into {survivor.full_name}")):
            await self.activities.record(
                organization_id=organization_id, actor_id=actor.id, activity_type=ActivityTypeEnum.CONTACT_MERGE_REVERTED,
                contact_id=contact.id, summary=text_, entity_type="contact_merge", entity_id=record.id,
                idempotency_key=f"merge_revert:{record.id}:{contact.id}",
            )
        await self.audit.record(
            organization_id=organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.MERGE_REVERTED, resource_type="contact", resource_id=survivor.id,
            changes={"merge_id": str(record.id), "restored_contact_id": str(merged.id), "restored": restored},
        )
        await self.db.commit()
        from app.services.icp.triggers import records_changed

        await records_changed(self.db, organization_id, "contact", [survivor.id, merged.id], {"company_id"})
        return await self.get(organization_id, merge_id)

    # ─── Read ───────────────────────────────────────────────────────────

    async def get(self, organization_id: uuid.UUID, merge_id: uuid.UUID) -> ContactMerge:
        record = await self.db.scalar(select(ContactMerge).where(
            ContactMerge.id == merge_id, ContactMerge.organization_id == organization_id,
        ).execution_options(populate_existing=True))
        if record is None:
            raise NotFoundError("Merge not found.")
        return record

    async def list(
        self, organization_id: uuid.UUID, *, contact_id: uuid.UUID | None = None, page: int = 1, page_size: int = 25,
    ) -> tuple[list[ContactMerge], int]:
        query = select(ContactMerge).where(ContactMerge.organization_id == organization_id)
        if contact_id is not None:
            query = query.where((ContactMerge.survivor_id == contact_id) | (ContactMerge.merged_id == contact_id))
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await self.db.scalars(
            query.order_by(ContactMerge.merged_at.desc()).offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    @staticmethod
    def _parse_choices(raw: dict[str, str], allowed: set[uuid.UUID]) -> dict[str, uuid.UUID]:
        out: dict[str, uuid.UUID] = {}
        errors: dict[str, list[str]] = {}
        for field, value in raw.items():
            if field not in COMPARE_FIELDS:
                errors[field] = ["This field can't be chosen in a merge."]
                continue
            try:
                chosen = uuid.UUID(str(value))
            except ValueError:
                errors[field] = ["Not a valid contact id."]
                continue
            if chosen not in allowed:
                errors[field] = ["Pick a value from one of the contacts being merged."]
                continue
            out[field] = chosen
        if errors:
            raise ValidationError("Some field choices are not valid.", errors=errors)
        return out


def _parse(model: Any, key: str, value: Any) -> Any:
    """Turn a JSON snapshot value back into the column's Python type."""
    if value is None:
        return None
    column = model.__table__.c.get(key)
    if column is None:
        return value
    try:
        python_type = column.type.python_type
    except NotImplementedError:
        python_type = None
    try:
        if python_type is datetime and isinstance(value, str):
            return datetime.fromisoformat(value)
        if python_type is uuid.UUID and isinstance(value, str):
            return uuid.UUID(value)
    except NotImplementedError:
        return value
    if key in ("company_id", "owner_id") and isinstance(value, str):
        return uuid.UUID(value)
    return value
