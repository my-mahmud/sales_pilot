"""Local dev entry point: `python -m app` (add `--reload` for autoreload).

Exists because `uvicorn app.main:app` imports the app from inside its own
already-running event loop, leaving no window to install the selector-based
loop policy Windows needs for the AI engine's psycopg checkpointer (see
`app/core/asyncio_compat.py`). Going through `uvicorn.run` ourselves puts the
policy switch ahead of loop creation, so in-process AI job execution
(`AI_EXECUTE_JOBS_EAGERLY=true`) works the same on Windows as on Linux.

Not used by `docker-compose.yml`/`Dockerfile`, which run uvicorn directly on
Linux — where the default loop is already selector-based.
"""

import argparse

from app.core.asyncio_compat import ensure_selector_event_loop_policy

# Before `uvicorn.run` creates the loop, and before `app.main` is imported.
ensure_selector_event_loop_policy()

import uvicorn  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app", description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
