"""crm acquisition foundation: lead sources, import jobs/rows, contact identity columns

Revision ID: e9c4a1d7f2b3
Revises: d5b1f7e3c9a2
Create Date: 2026-12-16 12:00:00.000000

CRM Phase 1 (prompts/phases/phase-01-acquisition-data-quality.md):

* `lead_sources` — saved Google Sheet sources fetched daily at their own time.
* `import_jobs` / `import_rows` — every batch ingestion (CSV, sheet sync) with
  row-level outcomes (created / skipped_duplicate / failed).
* `contacts` — names become optional (an ingested row only needs an email),
  plus `email_normalized`, `lifecycle_status`, `source`, `source_ref`,
  `import_job_id`, `archived_at`. The case-sensitive `uq_contact_org_email`
  is replaced by a partial unique index on the normalized email.
* `leads` — functional index on `lower(email)` for the per-row duplicate check.

Downgrade refuses to run if a contact without a first/last name exists,
because the old NOT NULL constraints could not be restored without data loss.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e9c4a1d7f2b3"
down_revision: Union[str, Sequence[str], None] = "d5b1f7e3c9a2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _base_columns() -> list[sa.Column]:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "lead_sources",
        *_base_columns(),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(30), nullable=False, server_default="google_sheet"),
        sa.Column("sheet_url", sa.String(1024), nullable=False),
        sa.Column("spreadsheet_id", sa.String(128), nullable=False),
        sa.Column("sheet_gid", sa.String(32), nullable=True),
        sa.Column("column_mapping", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("schedule_time", sa.String(5), nullable=False, server_default="09:00"),
        sa.Column("timezone", sa.String(64), nullable=False, server_default="UTC"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(20), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_lead_sources_organization_id", "lead_sources", ["organization_id"])
    op.create_index(
        "ix_lead_sources_due", "lead_sources", ["next_run_at"],
        postgresql_where=sa.text("is_active AND deleted_at IS NULL"),
    )

    op.create_table(
        "import_jobs",
        *_base_columns(),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_source_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("lead_sources.id", ondelete="SET NULL"), nullable=True),
        sa.Column("job_type", sa.String(30), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.String(50), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
    )
    op.create_index("ix_import_jobs_organization_id", "import_jobs", ["organization_id"])
    op.create_index("ix_import_jobs_lead_source_id", "import_jobs", ["lead_source_id"])
    op.create_index("ix_import_jobs_org_created", "import_jobs", ["organization_id", "created_at"])

    op.create_table(
        "import_rows",
        *_base_columns(),
        sa.Column("organization_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("import_job_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("import_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("reasons", postgresql.JSONB(), nullable=True),
        sa.Column("email", sa.String(255), nullable=True),
        sa.Column("lead_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("leads.id", ondelete="SET NULL"), nullable=True),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("raw", postgresql.JSONB(), nullable=True),
    )
    op.create_index("ix_import_rows_organization_id", "import_rows", ["organization_id"])
    op.create_index("ix_import_rows_job_row", "import_rows", ["import_job_id", "row_number"])
    op.create_index("ix_import_rows_job_outcome", "import_rows", ["import_job_id", "outcome"])

    # ── contacts ────────────────────────────────────────────────────────────
    op.alter_column("contacts", "first_name", existing_type=sa.String(100), nullable=True)
    op.alter_column("contacts", "last_name", existing_type=sa.String(100), nullable=True)
    op.add_column("contacts", sa.Column("email_normalized", sa.String(255), nullable=True))
    op.add_column("contacts", sa.Column("lifecycle_status", sa.String(20), nullable=False, server_default="new"))
    op.add_column("contacts", sa.Column("source", sa.String(50), nullable=True))
    op.add_column("contacts", sa.Column("source_ref", sa.String(255), nullable=True))
    op.add_column("contacts", sa.Column(
        "import_job_id", postgresql.UUID(as_uuid=True),
        sa.ForeignKey("import_jobs.id", ondelete="SET NULL"), nullable=True,
    ))
    op.add_column("contacts", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_contacts_import_job_id", "contacts", ["import_job_id"])

    op.execute("UPDATE contacts SET email_normalized = lower(trim(email)) WHERE email IS NOT NULL")
    op.drop_constraint("uq_contact_org_email", "contacts", type_="unique")
    op.create_index(
        "uq_contacts_org_email_norm", "contacts", ["organization_id", "email_normalized"],
        unique=True, postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # ── leads ───────────────────────────────────────────────────────────────
    op.create_index("ix_leads_org_lower_email", "leads", ["organization_id", sa.text("lower(email)")])


def downgrade() -> None:
    conn = op.get_bind()
    nameless = conn.execute(
        sa.text("SELECT count(*) FROM contacts WHERE first_name IS NULL OR last_name IS NULL")
    ).scalar()
    if nameless:
        raise RuntimeError(
            f"{nameless} contact(s) have no first/last name; fill them in before downgrading."
        )

    op.drop_index("ix_leads_org_lower_email", table_name="leads")

    op.drop_index("uq_contacts_org_email_norm", table_name="contacts")
    op.create_unique_constraint("uq_contact_org_email", "contacts", ["organization_id", "email"])
    op.drop_index("ix_contacts_import_job_id", table_name="contacts")
    for column in ("archived_at", "import_job_id", "source_ref", "source", "lifecycle_status", "email_normalized"):
        op.drop_column("contacts", column)
    op.alter_column("contacts", "last_name", existing_type=sa.String(100), nullable=False)
    op.alter_column("contacts", "first_name", existing_type=sa.String(100), nullable=False)

    op.drop_table("import_rows")
    op.drop_table("import_jobs")
    op.drop_table("lead_sources")
