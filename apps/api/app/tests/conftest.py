"""
Shared pytest fixtures for the auth test suite.

Test isolation strategy:
- A dedicated Postgres database (never the dev database) is created once per
  session from the current models (`Base.metadata.create_all`), bypassing
  Alembic for speed — migration correctness is verified separately via
  `alembic check` (see MIGRATIONS.md), so tests only need the schema to exist.
- Tables are truncated after every test. A per-test SAVEPOINT/rollback
  wouldn't work here: AuthService commits mid-flow (register, login, password
  reset all call `db.commit()` themselves), which ends any wrapping
  transaction early, so truncation is the only reliable reset.
- Redis uses a dedicated logical DB (index 15) and is flushed after every
  test, so rate-limit/lockout counters never leak across tests.
"""

import os
import uuid
from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import make_url, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/ai_sales_agent_test",
)
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/15")

# Settings also read apps/api/.env, which on a developer machine holds real
# SMTP credentials and paid API keys. Tests must never send mail or call a
# paid provider: every registration would email a verification link through
# the real mailbox (and exhaust its daily sending limit). Environment
# variables win over .env, so blank them here; tests that need a provider
# configured set it themselves (monkeypatch / fakes).
for _name in (
    "SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD",
    "OUTREACH_SMTP_HOST", "OUTREACH_SMTP_USERNAME", "OUTREACH_SMTP_PASSWORD",
    "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY",
    "STRIPE_SECRET_KEY", "STRIPE_WEBHOOK_SECRET",
    "ZEROBOUNCE_API_KEY", "NEVERBOUNCE_API_KEY", "HUNTER_API_KEY",
    "GOOGLE_CALENDAR_CLIENT_SECRET",
):
    os.environ[_name] = ""

# M4 safe-sending gates. Most suites build campaigns step by step (activate,
# then enroll; templates without an opt-out line) and send several emails a
# second, so the launch checklist and the 2-8 minute per-mailbox pacing are
# off by default here. `test_mailbox_pool.py` switches both back on.
os.environ["CAMPAIGN_LAUNCH_CHECKLIST_ENABLED"] = "false"
os.environ["CAMPAIGN_PACING_MIN_SECONDS"] = "0"
os.environ["CAMPAIGN_PACING_MAX_SECONDS"] = "0"

# Parallel runs (`pytest -n 4`, pytest-xdist): every test truncates all tables
# and flushes Redis, so each worker process gets its own database
# (`<name>_gw0`, `<name>_gw1`, ...) and its own Redis logical DB (15, 14, ...
# counting down). Must run before `app` is imported, because settings read
# these variables once. The marker keeps it to once per process: some tests
# import `app.tests.conftest` directly, which loads this module a second time.
_XDIST_WORKER = os.environ.get("PYTEST_XDIST_WORKER")  # "gw0", "gw1", ... or unset
_MAX_XDIST_WORKERS = 8
if _XDIST_WORKER and os.environ.get("SALESPILOT_TEST_WORKER") != _XDIST_WORKER:
    _index = int(_XDIST_WORKER.removeprefix("gw"))
    if _index >= _MAX_XDIST_WORKERS:
        raise RuntimeError(f"At most {_MAX_XDIST_WORKERS} xdist workers: each needs its own Redis DB (use -n {_MAX_XDIST_WORKERS}).")
    _db_url, _, _query = os.environ["DATABASE_URL"].partition("?")
    _base, _, _db_name = _db_url.rpartition("/")
    os.environ["DATABASE_URL"] = f"{_base}/{_db_name}_{_XDIST_WORKER}" + (f"?{_query}" if _query else "")
    _redis_base, _, _redis_db = os.environ["REDIS_URL"].rpartition("/")
    _start = int(_redis_db) if _redis_db.isdigit() else 15
    os.environ["REDIS_URL"] = f"{_redis_base}/{_start - _index}"
    os.environ["SALESPILOT_TEST_WORKER"] = _XDIST_WORKER


def _ensure_database_exists(database_url: str) -> None:
    """Create the test database if it's missing (one per xdist worker).

    Synchronous and at import time: importing the app (celery_app sets up the
    LangGraph checkpoint tables) already connects to this database during
    collection, before any fixture runs."""
    import psycopg

    url = make_url(database_url)
    with psycopg.connect(
        host=url.host, port=url.port or 5432, user=url.username, password=url.password,
        dbname="postgres", autocommit=True,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (url.database,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{url.database}"')


_ensure_database_exists(os.environ["DATABASE_URL"])
os.environ.setdefault("JWT_SECRET_KEY", "test-secret-key-at-least-32-characters-long")
os.environ.setdefault("CORS_ORIGINS", '["http://localhost:3000"]')

from app.core.redis import get_redis  # noqa: E402
from app.database.session import get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Base  # noqa: E402

TEST_DATABASE_URL = os.environ["DATABASE_URL"]
TEST_REDIS_URL = os.environ["REDIS_URL"]

_engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
_SessionLocal = async_sessionmaker(_engine, expire_on_commit=False, class_=AsyncSession)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _create_schema():
    # Reclaim the test database before doing anything else. A previous run
    # that was interrupted (timeout, Ctrl-C, a hard test failure) can leave a
    # connection parked "idle in transaction" holding row locks on
    # users/organizations. Nothing in *this* process owns that connection, so
    # the per-test TRUNCATE can never get its AccessExclusiveLock and every
    # test in the new run dies with `DeadlockDetectedError` — a failure that
    # looks like a code bug but is purely leftover state. Clearing it here
    # makes the suite self-healing rather than requiring a manual
    # `pg_terminate_backend` between runs.
    async with _engine.begin() as conn:
        await conn.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid()"
            )
        )
    async with _engine.begin() as conn:
        # Drop before create. `create_all` only creates tables that are
        # *missing* — it will not add a newly-declared column to a table that
        # already exists. So a test database left over from before a model
        # change keeps its stale shape, and every insert touching the new
        # column fails with a bare "column does not exist" that looks like an
        # application bug rather than stale local state. Recreating from the
        # models each session makes the schema unambiguously match the code.
        #
        # `DROP SCHEMA ... CASCADE` rather than `Base.metadata.drop_all`, for
        # the same reason the per-test reset uses one big TRUNCATE: the
        # organizations<->users foreign keys form a genuine cycle that
        # SQLAlchemy cannot topologically sort, so `drop_all` raises
        # CircularDependencyError. Dropping the whole schema has no ordering
        # to get wrong, and also clears the LangGraph checkpointer tables
        # (which live outside `Base.metadata`) so they are rebuilt below.
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))

    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    # Module 13's LangGraph checkpointer tables — must be created once here,
    # before any test executes an AI job, never lazily inside one (see
    # `bootstrap_checkpoint_tables`'s docstring for the deadlock this avoids).
    from app.agents.base import bootstrap_checkpoint_tables

    await bootstrap_checkpoint_tables()
    yield
    # The application's own engine (app/database/session.py) is separate from
    # this module's `_engine` and holds its own pooled connections — anything
    # that ran outside the `get_db` override (system-actor lookups, eager AI
    # jobs) borrowed from it. Disposing it too is what stops this run from
    # leaving behind the parked connection the block above has to clean up.
    from app.database.session import engine as app_engine

    await app_engine.dispose()
    await _engine.dispose()


@pytest_asyncio.fixture
async def db() -> AsyncGenerator[AsyncSession, None]:
    async with _SessionLocal() as session:
        yield session
        # The session MUST be fully wound down before the TRUNCATE below —
        # it runs on a *second* connection, and TRUNCATE needs an
        # AccessExclusiveLock on every table. A test that left this session
        # mid-transaction (services here commit on their own, so a trailing
        # SELECT often reopens one) still holds row locks, and the two
        # connections deadlock instead of the truncate simply waiting.
        await session.rollback()

    # Same requirement, for the *other* engine. Anything that ran outside the
    # `get_db` override opened its own session on `app/database/session.py`'s
    # engine — eager AI jobs (`run_with_fresh_session`) most of all — and
    # those pooled connections can still be parked mid-transaction holding row
    # locks. Disposing the pool rolls them back and closes them, so the
    # TRUNCATE below contends with nothing.
    from app.database.session import engine as app_engine

    await app_engine.dispose()

    # A single TRUNCATE listing every table sidesteps FK ordering entirely
    # (Postgres only enforces FK constraints against tables *not* in the
    # statement) — necessary here since organizations<->users has a genuine
    # constraint cycle that `sorted_tables` cannot fully order.
    table_names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with _engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE TABLE {table_names} CASCADE"))


@pytest_asyncio.fixture
async def redis() -> AsyncGenerator[Redis, None]:
    client = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    await client.flushdb()
    yield client
    await client.flushdb()
    await client.aclose()


@pytest_asyncio.fixture
async def client(db: AsyncSession, redis: Redis) -> AsyncGenerator[AsyncClient, None]:
    async def _get_db_override() -> AsyncGenerator[AsyncSession, None]:
        yield db

    async def _get_redis_override() -> AsyncGenerator[Redis, None]:
        yield redis

    app.dependency_overrides[get_db] = _get_db_override
    app.dependency_overrides[get_redis] = _get_redis_override
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.com"


REGISTER_PAYLOAD = {
    "password": "Str0ng!Passw0rd",
    "first_name": "Ada",
    "last_name": "Lovelace",
    "organization_name": "Acme Inc",
}


async def register_user(client: AsyncClient, *, email: str | None = None) -> dict:
    payload = {**REGISTER_PAYLOAD, "email": email or unique_email()}
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 201, response.text
    return response.json()
