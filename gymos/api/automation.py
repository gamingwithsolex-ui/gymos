"""Gym-scoped automation API: settings, templates, message log, job runs, test message."""
from __future__ import annotations

from flask import Blueprint, current_app, g, request

from .. import auth
from ..app import current_rt, get_db
from ..automation import list_runs
from ..automation.jobs import JOBS
from ..automation.scheduler import run_all, run_job, validate_job
from ..errors import RateLimited, ValidationError
from ..services import messages, settings
from .util import body, ok, paging

bp = Blueprint("automation_api", __name__, url_prefix="/api/automation")


@bp.get("/settings")
@auth.require_gym
def get_settings():
    return ok({"settings": settings.get_automation(get_db(), g.gym_id)})


@bp.put("/settings")
@auth.require_gym
def put_settings():
    return ok({"settings": settings.update_automation(current_rt(), get_db(), g.gym_id, body())})


@bp.get("/templates")
@auth.require_gym
def templates():
    return ok({"items": settings.list_templates(current_rt(), get_db(), g.gym_id)})


@bp.put("/templates/<key>")
@auth.require_gym
def put_template(key):
    return ok({"template": settings.update_template(current_rt(), get_db(), g.gym_id, key, body())})


@bp.post("/templates/<key>/check")
@auth.require_gym
def check_template(key):
    data = request.get_json(silent=True)
    return ok({"check": settings.check_template(current_rt(), get_db(), g.gym_id, key, data if isinstance(data, dict) else None)})


@bp.get("/messages")
@auth.require_gym
def list_messages():
    limit, offset = paging()
    a = request.args
    return ok(messages.list_messages(get_db(), g.gym_id, status=a.get("status", "")[:20], kind=a.get("kind", "")[:30],
                                     q=a.get("q", "").strip()[:80], limit=limit, offset=offset))


@bp.post("/messages/<int:message_id>/retry")
@auth.require_gym
def retry(message_id):
    return ok({"message": messages.retry_message(current_rt(), get_db(), g.gym_id, message_id)})


@bp.get("/runs")
@auth.require_gym
def runs():
    limit, _ = paging(30, 200)
    return ok({"items": list_runs(get_db(), g.gym_id, limit, request.args.get("job", "")[:30])})


@bp.post("/run")
@auth.require_gym
def run():
    rt, db = current_rt(), get_db()
    data = body()
    job = data.get("job")
    if not isinstance(job, str) or (job != "all" and job not in JOBS):
        raise ValidationError({"job": "Choose one of: " + ", ".join(JOBS) + ", all."})
    dry = bool(data.get("dry_run", False))
    if job == "all":
        results = run_all(rt, db, g.gym_id, trigger="manual", dry_run=dry)
    else:
        results = [run_job(rt, db, g.gym_id, job, trigger="manual", dry_run=dry)]
    if not dry:
        messages.dispatch_soon(rt, db, g.gym_id)
    return ok({"results": results, "dry_run": dry})


@bp.get("/preview")
@auth.require_gym
def preview():
    rt, db = current_rt(), get_db()
    job = request.args.get("job", "all")
    if job != "all":
        validate_job(job)
    results = run_all(rt, db, g.gym_id, dry_run=True) if job == "all" else [run_job(rt, db, g.gym_id, job, dry_run=True)]
    return ok({"results": results})


@bp.post("/test-message")
@auth.require_gym
def test_message():
    rt, db = current_rt(), get_db()
    allowed, retry_after = current_app.limiter.hit(f"testmsg:{g.gym_id}", 5)
    if not allowed:
        raise RateLimited(retry_after)
    return ok({"message": messages.send_test(rt, db, g.gym_id)}, 201)
