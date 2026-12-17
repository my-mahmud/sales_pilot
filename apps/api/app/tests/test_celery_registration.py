"""Every Celery task the code declares is registered by importing
`app.workers.celery_app` alone, and every routed queue is consumed by the
worker in each compose file.

A worker only runs tasks it has registered: a task module that isn't imported
by celery_app.py is silently dropped (KeyError in the worker log, job stuck in
`queued`). That is how `crm.process_job` went missing, so these checks run the
import in a fresh interpreter, where other tests can't have imported the task
modules already.
"""

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[2]
WORKERS = API_ROOT / "app" / "workers"
REPO_ROOT = API_ROOT.parents[1]


def _declared_task_names() -> set[str]:
    names: set[str] = set()
    for path in WORKERS.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute) and deco.func.attr == "task":
                    for kw in deco.keywords:
                        if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                            names.add(kw.value.value)
    return names


def _fresh_celery_state() -> dict:
    code = (
        "import json\n"
        "from app.workers.celery_app import celery_app\n"
        "conf = celery_app.conf\n"
        "print(json.dumps({\n"
        "  'tasks': sorted(celery_app.tasks.keys()),\n"
        "  'beat': sorted({e['task'] for e in conf.beat_schedule.values()}),\n"
        "  'queues': sorted({r['queue'] for r in conf.task_routes.values()}),\n"
        "}))\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=API_ROOT, env={**os.environ}, capture_output=True, text=True, timeout=120,
    )
    assert out.returncode == 0, out.stderr[-2000:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_every_declared_task_is_registered_by_celery_app() -> None:
    declared = _declared_task_names()
    assert "crm.process_job" in declared  # the parser sees the task modules
    state = _fresh_celery_state()
    missing = declared - set(state["tasks"])
    assert not missing, f"Import these task modules in app/workers/celery_app.py: {sorted(missing)}"
    unscheduled = set(state["beat"]) - set(state["tasks"])
    assert not unscheduled, f"Beat schedules unregistered tasks: {sorted(unscheduled)}"


def test_every_routed_queue_is_consumed_by_each_compose_worker() -> None:
    queues = set(_fresh_celery_state()["queues"]) | {"celery"}
    checked = 0
    for path in sorted(REPO_ROOT.glob("docker-compose*.yml")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"-Q[\"',\s]+\"?([a-z_,]+)", text):
            consumed = set(match.group(1).split(","))
            missing = queues - consumed
            assert not missing, f"{path.name}: worker -Q is missing {sorted(missing)}"
            checked += 1
    assert checked > 0, "No worker -Q lists found in the compose files"
