"""
Windows runs `asyncio.ProactorEventLoop` by default; `psycopg`'s async mode
(used by `langgraph-checkpoint-postgres`'s `AsyncPostgresSaver` — see
`app/agents/base.py`) only supports a selector-based loop. Linux (every real
deployment target — see `docker-compose.yml`) is unaffected, since its
default loop is already selector-based; this only matters for local Windows
dev/test runs, where it must be set before any event loop is created, so
every process entry point that might construct a checkpointer (`app/__main__.py`,
Celery workers, pytest) calls this at import time.

The bare `uvicorn app.main:app` CLI is the one entry point this can't cover —
it imports the app from inside its already-running loop, so `app/main.py`'s
call lands too late to change anything. Two consequences: start local dev via
`python -m app` (or `uvicorn ... --reload`, whose subprocess mode sets the
policy itself), and keep API startup free of psycopg-async — which is why
`bootstrap_checkpoint_tables` runs the sync driver on a worker thread.
"""

import asyncio
import sys


def ensure_selector_event_loop_policy() -> None:
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
