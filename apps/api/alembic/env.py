"""
Alembic environment configuration.

Key decisions:
- The app talks to Postgres over asyncpg (see app.database.session), but
  Alembic's default engine is synchronous. Rather than pull in the async
  migration template, we swap the driver to psycopg (sync) only for the
  duration of a migration run — same database, same DSN, different client.
- compare_type / compare_server_default: catch column type and default drift
  between models and the live schema during autogenerate.
- Online mode only: this project always runs against a live database
  (no offline/air-gapped migration generation requirement).
- `include_name` skips LangGraph's checkpoint tables. The checkpointer
  (langgraph-checkpoint-postgres) creates and migrates them itself at
  runtime; they are not models, so without this every autogenerate and
  `alembic check` would propose dropping them.
"""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.models import Base  # noqa: F401 — importing this registers every model's table

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = os.environ.get("DATABASE_URL")
if database_url:
    sync_url = database_url.replace("postgresql+asyncpg://", "postgresql+psycopg://")
    config.set_main_option("sqlalchemy.url", sync_url)

target_metadata = Base.metadata

# Owned by LangGraph's PostgresSaver, which runs its own setup/migrations.
_EXTERNAL_TABLES = {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}


def include_name(name, type_, parent_names) -> bool:
    if type_ == "table":
        return name not in _EXTERNAL_TABLES
    if type_ == "index":
        return parent_names.get("table_name") not in _EXTERNAL_TABLES
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            compare_server_default=True,
            include_name=include_name,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
