"""crm background imports: resumable import jobs, stored upload, idempotency key

Revision ID: a7d3f9b2c5e8
Revises: f4b8d2e6a1c9
Create Date: 2026-12-17 00:30:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a7d3f9b2c5e8"
down_revision: Union[str, Sequence[str], None] = "f4b8d2e6a1c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("import_jobs", sa.Column("processed_rows", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("import_jobs", sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"))
    op.add_column(
        "import_jobs",
        sa.Column(
            "heartbeat_at", sa.DateTime(timezone=True), nullable=True,
            comment="Set by the worker after each chunk; a stale value means the worker died",
        ),
    )
    op.add_column("import_jobs", sa.Column("file_name", sa.String(length=255), nullable=True))
    op.add_column("import_jobs", sa.Column("column_mapping", postgresql.JSONB(), nullable=True))
    op.add_column("import_jobs", sa.Column("idempotency_key", sa.String(length=100), nullable=True))
    op.create_index(
        "uq_import_jobs_org_idempotency", "import_jobs", ["organization_id", "idempotency_key"],
        unique=True, postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    # Finished jobs count as fully processed.
    op.execute("UPDATE import_jobs SET processed_rows = total_rows WHERE status IN ('completed', 'failed')")

    op.create_table(
        "import_files",
        sa.Column("import_job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["import_job_id"], ["import_jobs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("import_job_id"),
    )

    op.drop_index("ix_import_rows_job_row", table_name="import_rows")
    op.create_index("ix_import_rows_job_row", "import_rows", ["import_job_id", "row_number"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_import_rows_job_row", table_name="import_rows")
    op.create_index("ix_import_rows_job_row", "import_rows", ["import_job_id", "row_number"])
    op.drop_table("import_files")
    op.drop_index("uq_import_jobs_org_idempotency", table_name="import_jobs")
    for column in ("idempotency_key", "column_mapping", "file_name", "heartbeat_at", "attempt_count", "processed_rows"):
        op.drop_column("import_jobs", column)
