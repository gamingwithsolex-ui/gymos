"""When jobs run. n8n (or `python -m gymos.cli run-due`) calls tick() every ~15 minutes; with respect_schedule a job runs
for a gym at most once per gym-local date, after that gym's configured send_time. Every execution is logged in automation_runs."""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from .. import audit
from ..clock import get_tz, utc_iso
from ..errors import ValidationError
from ..services import integrations, members as msvc, messages, settings
from . import finish_run, start_run
from .jobs import JOBS, JOB_SECTION, RUNNERS

log = logging.getLogger("gymos.scheduler")
TRIGGERS = ("n8n", "manual", "cli", "event", "system")


def validate_job(job: str) -> None:
    if job not in JOBS:
        raise ValidationError({"job": "Unknown job. Use one of: " + ", ".join(JOBS) + "."})


def _is_due(rt, db, gym: dict, job: str, send_time: str) -> tuple[bool, str]:
    tz = get_tz(gym["timezone"])
    local = rt.clock.local_now(gym["timezone"])
    hh, mm = (int(x) for x in send_time.split(":"))
    if local.time() < time(hh, mm):
        return False, f"before_send_time ({send_time})"
    day_start = datetime.combine(local.date(), time.min, tz)
    done = db.scalar("SELECT 1 FROM automation_runs WHERE gym_id=? AND job=? AND status IN ('success','partial') AND started_at>=? LIMIT 1",
                     (gym["id"], job, utc_iso(day_start)))
    if done:
        return False, "already_ran_today"
    return True, ""


def run_job(rt, db, gym_id: int, job: str, *, trigger: str = "manual", respect_schedule: bool = False, force: bool = False,
            dry_run: bool = False) -> dict:
    """Returns {"job", "status": 'ran'|'skipped'|'failed', "reason", "counts"}."""
    validate_job(job)
    gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    res = {"job": job, "status": "skipped", "reason": "", "counts": {}}
    if not gym or gym["status"] != "active":
        res["reason"] = "gym_inactive"
        return res
    a = settings.get_automation(db, gym_id)
    sec = a[JOB_SECTION[job]]
    if not a["enabled"]:
        res["reason"] = "automation_disabled"
        return res
    if not sec["enabled"]:
        res["reason"] = "job_disabled"
        return res
    if respect_schedule and not force and not dry_run:
        due, why = _is_due(rt, db, gym, job, sec["send_time"])
        if not due:
            res["reason"] = why
            return res
    if dry_run:
        try:
            res.update(status="ran", counts=RUNNERS[job](rt, db, gym_id, dry_run=True), reason="dry_run")
        except Exception as e:
            log.exception("dry run failed %s gym=%s", job, gym_id)
            res.update(status="failed", reason=f"{type(e).__name__}: {e}"[:300])
        return res
    run_id = start_run(rt, db, gym_id, job, trigger if trigger in TRIGGERS else "system")
    if run_id is None:
        res["reason"] = "already_running"
        return res
    try:
        counts = RUNNERS[job](rt, db, gym_id)
    except Exception as e:
        log.exception("job failed %s gym=%s", job, gym_id)
        err = f"{type(e).__name__}: {e}"[:400]
        finish_run(rt, db, run_id, "failed", {}, err)
        _platform_event(rt, db, gym_id, job, err)
        res.update(status="failed", reason=err)
        return res
    brief = {k: v for k, v in counts.items() if k not in ("candidates", "summary")}
    status = "partial" if counts.get("failed") else "success"
    finish_run(rt, db, run_id, status, brief, "")
    with db.tx():
        audit.record(db, rt, "automation.job_ran", entity_type="automation", entity_id=job, gym_id=gym_id,
                     details={"job": job, "trigger": trigger, **{k: v for k, v in brief.items() if isinstance(v, (int, str))}})
    res.update(status="ran", counts=counts, reason="partial" if status == "partial" else "")
    return res


def _platform_event(rt, db, gym_id, job, err) -> None:
    try:
        with db.tx():
            import json
            db.run("INSERT INTO platform_events(ts, source, severity, gym_id, title, details_json) VALUES (?,?,?,?,?,?)",
                   (rt.clock.now_iso(), "scheduler", "error", gym_id, f"Job {job} failed", json.dumps({"job": job, "error": err})))
    except Exception:
        log.exception("could not record platform event")


def run_all(rt, db, gym_id: int, *, trigger: str = "manual", respect_schedule: bool = False, force: bool = False,
            dry_run: bool = False) -> list[dict]:
    return [run_job(rt, db, gym_id, j, trigger=trigger, respect_schedule=respect_schedule, force=force, dry_run=dry_run) for j in JOBS]


def tick(rt, db, gym_id: int | None = None, *, trigger: str = "n8n", include_demo: bool = False, dispatch: bool = True,
         force: bool = False) -> dict:
    """Run every due job for one gym (or all active non-demo gyms), then dispatch queued messages."""
    if gym_id is not None:
        gyms = db.all("SELECT * FROM gyms WHERE id=? AND status='active'", (gym_id,))
    else:
        gyms = db.all("SELECT * FROM gyms WHERE status='active'" + ("" if include_demo else " AND is_demo=0") + " ORDER BY id")
    out = {"gyms": [], "totals": {"ran": 0, "skipped": 0, "failed": 0, "sent": 0, "mock_sent": 0, "dead": 0, "retry": 0}}
    for gym in gyms:
        entry = {"gym_id": gym["id"], "slug": gym["slug"], "jobs": [], "dispatch": {}}
        try:
            for job in JOBS:
                r = run_job(rt, db, gym["id"], job, trigger=trigger, respect_schedule=True, force=force)
                entry["jobs"].append({k: v for k, v in r.items() if k != "counts"} |
                                     {"counts": {k: v for k, v in r["counts"].items() if k not in ("candidates", "summary")}})
                out["totals"][r["status"]] += 1
            if dispatch:
                entry["dispatch"] = messages.dispatch_due(rt, db, gym["id"], limit=50, trigger=trigger if trigger in TRIGGERS else "system")
                for k in ("sent", "mock_sent", "dead", "retry"):
                    out["totals"][k] += entry["dispatch"].get(k, 0)
            if trigger == "n8n":
                integrations.record_n8n_seen(rt, db, gym["id"])
        except Exception as e:          # one gym must never block the others
            log.exception("tick failed gym=%s", gym["id"])
            entry["error"] = f"{type(e).__name__}: {e}"[:300]
            out["totals"]["failed"] += 1
        out["gyms"].append(entry)
    return out
