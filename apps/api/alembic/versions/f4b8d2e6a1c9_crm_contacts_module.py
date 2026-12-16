"""crm contacts module: optional email, owner, phone match key, contacts/duplicates permissions

Revision ID: f4b8d2e6a1c9
Revises: e9c4a1d7f2b3
Create Date: 2026-12-16 23:40:00.000000

"""
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f4b8d2e6a1c9"
down_revision: Union[str, Sequence[str], None] = "e9c4a1d7f2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Default grants from docs/crm/permissions.md, applied to every existing
# organization's system roles (new organizations get them from
# app/security/permissions.py when their roles are seeded).
_CONTACT_ACTIONS = ("create", "read", "update", "delete", "import", "export", "bulk", "merge")
_GRANTS: dict[str, list[tuple[str, str]]] = {
    "owner": [("contacts", a) for a in _CONTACT_ACTIONS] + [("duplicates", "read"), ("duplicates", "resolve")],
    "admin": [("contacts", a) for a in _CONTACT_ACTIONS] + [("duplicates", "read"), ("duplicates", "resolve")],
    "manager": [("contacts", a) for a in ("create", "read", "update", "delete", "import")]
    + [("duplicates", "read"), ("duplicates", "resolve")],
    "sales": [("contacts", a) for a in ("create", "read", "update")],
    "member": [("contacts", "read")],
    "viewer": [("contacts", "read")],
}


def normalize_phone(value: str | None) -> str | None:
    """Frozen copy of services/crm/normalization.normalize_phone as of this
    revision, so later changes to the app never alter what this migration does."""
    text = (value or "").strip()
    if not text:
        return None
    has_plus = text.startswith("+")
    digits = re.sub(r"\D", "", text)
    if not has_plus and digits.startswith("00"):
        digits, has_plus = digits[2:], True
    if not 7 <= len(digits) <= 15:
        return None
    return f"+{digits}" if has_plus else digits


def upgrade() -> None:
    op.alter_column("contacts", "email", existing_type=sa.String(length=255), nullable=True)
    op.add_column(
        "contacts",
        sa.Column(
            "normalized_phone", sa.String(length=20), nullable=True,
            comment="E.164-style match key from services/crm/normalization.py",
        ),
    )
    op.add_column("contacts", sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.create_foreign_key(
        "fk_contacts_owner_id_users", "contacts", "users", ["owner_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index("ix_contacts_owner_id", "contacts", ["owner_id"])

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT id, phone FROM contacts WHERE phone IS NOT NULL")).all()
    for contact_id, phone in rows:
        normalized = normalize_phone(phone)
        if normalized:
            connection.execute(
                sa.text("UPDATE contacts SET normalized_phone = :p WHERE id = :id"),
                {"p": normalized, "id": contact_id},
            )

    # Every contact so far came with an email, so this holds for existing rows.
    op.create_check_constraint(
        "ck_contacts_identity",
        "contacts",
        "email_normalized IS NOT NULL OR (first_name IS NOT NULL AND normalized_phone IS NOT NULL)",
    )

    for role_name, grants in _GRANTS.items():
        for resource, action in grants:
            permission_id = _get_or_create_permission(connection, resource, action)
            connection.execute(
                sa.text(
                    """
                    INSERT INTO role_permissions (role_id, permission_id)
                    SELECT r.id, :permission_id
                    FROM roles r
                    WHERE r.name = :role_name AND r.is_system = true
                    AND NOT EXISTS (
                        SELECT 1 FROM role_permissions rp
                        WHERE rp.role_id = r.id AND rp.permission_id = :permission_id
                    )
                    """
                ),
                {"role_name": role_name, "permission_id": permission_id},
            )


def _get_or_create_permission(connection, resource: str, action: str) -> str:
    existing = connection.execute(
        sa.text("SELECT id FROM permissions WHERE resource = :resource AND action = :action"),
        {"resource": resource, "action": action},
    ).scalar()
    if existing is not None:
        return str(existing)
    return str(
        connection.execute(
            sa.text(
                "INSERT INTO permissions (id, resource, action, created_at, updated_at) "
                "VALUES (gen_random_uuid(), :resource, :action, now(), now()) RETURNING id"
            ),
            {"resource": resource, "action": action},
        ).scalar()
    )


def downgrade() -> None:
    connection = op.get_bind()
    without_email = connection.execute(sa.text("SELECT count(*) FROM contacts WHERE email IS NULL")).scalar()
    if without_email:
        raise RuntimeError(
            f"{without_email} contact(s) have no email; give them one or delete them before downgrading."
        )
    op.drop_constraint("ck_contacts_identity", "contacts", type_="check")
    op.drop_index("ix_contacts_owner_id", table_name="contacts")
    op.drop_constraint("fk_contacts_owner_id_users", "contacts", type_="foreignkey")
    op.drop_column("contacts", "owner_id")
    op.drop_column("contacts", "normalized_phone")
    op.alter_column("contacts", "email", existing_type=sa.String(length=255), nullable=False)
    # Permission rows stay on downgrade, like every earlier permission migration.
