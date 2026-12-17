"""crm lists and segments

CRM Phase 5 (prompts/phases/phase-05-lists-segmentation.md): contact_lists,
contact_list_memberships, segments; indexes for segment filter fields not
already indexed; `lists.*` and `segments.*` permissions for system roles.

Revision ID: e1a4c7b9d2f6
Revises: d9e3b5a7c1f4
Create Date: 2026-12-17
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e1a4c7b9d2f6"
down_revision: Union[str, Sequence[str], None] = "d9e3b5a7c1f4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_WRITE = [("lists", a) for a in ("create", "read", "update", "delete")] + [
    ("segments", a) for a in ("create", "read", "update", "delete")
]
_READ = [("lists", "read"), ("segments", "read")]
_GRANTS: dict[str, list[tuple[str, str]]] = {
    "owner": _WRITE,
    "admin": _WRITE,
    "manager": _WRITE,
    "sales": _WRITE,
    "member": _READ,
    "viewer": _READ,
}


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "contact_lists",
        sa.Column("organization_id", sa.UUID(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("owner_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_contact_lists_org_name", "contact_lists", ["organization_id", sa.text("lower(name)")], unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_contact_lists_org_created", "contact_lists", ["organization_id", "created_at"])

    op.create_table(
        "contact_list_memberships",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("organization_id", sa.UUID(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("list_id", sa.UUID(), sa.ForeignKey("contact_lists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("contact_id", sa.UUID(), sa.ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("added_by", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("source", sa.String(length=20), server_default="manual", nullable=False, comment="manual, segment, merge, import"),
        sa.Column("source_ref", sa.String(length=64), nullable=True, comment="Segment id when added from a segment"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("uq_clm_list_contact", "contact_list_memberships", ["list_id", "contact_id"], unique=True)
    op.create_index("ix_clm_org_contact", "contact_list_memberships", ["organization_id", "contact_id"])
    op.create_index("ix_clm_list_added", "contact_list_memberships", ["list_id", "added_at"])

    op.create_table(
        "segments",
        sa.Column("organization_id", sa.UUID(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "rules", postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("""'{"op": "and", "conditions": []}'::jsonb"""), nullable=False,
        ),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False, comment="Bumped on every rules change"),
        sa.Column("last_count", sa.Integer(), nullable=True, comment="Cached size from the last evaluation"),
        sa.Column("last_evaluated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("owner_id", sa.UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        *_base_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "uq_segments_org_name", "segments", ["organization_id", sa.text("lower(name)")], unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_segments_org_created", "segments", ["organization_id", "created_at"])

    # Segment filter fields not indexed yet.
    op.create_index("ix_contacts_org_icp_band", "contacts", ["organization_id", "icp_band"])
    op.create_index("ix_contacts_org_email_domain", "contacts", ["organization_id", sa.text("split_part(email_normalized, '@', 2)")])
    op.create_index("ix_companies_org_industry", "companies", ["organization_id", "industry"])
    op.create_index("ix_companies_org_country", "companies", ["organization_id", "country"])
    op.create_index("ix_companies_org_employee_count", "companies", ["organization_id", "employee_count"])

    connection = op.get_bind()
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
    # Permission rows stay on downgrade, like every earlier permission migration.
    op.drop_index("ix_companies_org_employee_count", table_name="companies")
    op.drop_index("ix_companies_org_country", table_name="companies")
    op.drop_index("ix_companies_org_industry", table_name="companies")
    op.drop_index("ix_contacts_org_email_domain", table_name="contacts")
    op.drop_index("ix_contacts_org_icp_band", table_name="contacts")
    op.drop_index("ix_segments_org_created", table_name="segments")
    op.drop_index("uq_segments_org_name", table_name="segments")
    op.drop_table("segments")
    op.drop_index("ix_clm_list_added", table_name="contact_list_memberships")
    op.drop_index("ix_clm_org_contact", table_name="contact_list_memberships")
    op.drop_index("uq_clm_list_contact", table_name="contact_list_memberships")
    op.drop_table("contact_list_memberships")
    op.drop_index("ix_contact_lists_org_created", table_name="contact_lists")
    op.drop_index("uq_contact_lists_org_name", table_name="contact_lists")
    op.drop_table("contact_lists")
