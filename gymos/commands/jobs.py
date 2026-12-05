"""CLI scheduler: `python -m gymos.cli run-due | dispatch | run-job <job> --gym <slug>`.
Interchangeable with the n8n schedule (cron: */15 * * * * python -m gymos.cli run-due)."""
from __future__ import annotations

import json
import sys


def _rt_db():
    from .. import db as dbmod
    from ..config import load_config
    from ..runtime import Runtime
    rt = Runtime.create(load_config())
    dbmod.migrate(rt.cfg.db_path)
    return rt, rt.open_db()


def _gym_id(db, slug: str) -> int:
    row = db.one("SELECT id FROM gyms WHERE slug=?", (slug,))
    if not row:
        sys.exit(f"No gym with slug '{slug}'.")
    return row["id"]


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def cmd_run_due(a):
    from ..automation.scheduler import tick
    rt, db = _rt_db()
    gid = _gym_id(db, a.gym) if a.gym else None
    res = tick(rt, db, gid, trigger="cli", include_demo=a.include_demo, force=False)
    _print(res)
    if res["totals"]["failed"]:
        sys.exit(1)


def cmd_dispatch(a):
    from ..services import messages
    rt, db = _rt_db()
    _print(messages.dispatch_due(rt, db, _gym_id(db, a.gym) if a.gym else None, limit=a.limit, trigger="cli"))


def cmd_run_job(a):
    from ..automation.jobs import JOBS
    from ..automation.scheduler import run_all, run_job
    rt, db = _rt_db()
    gid = _gym_id(db, a.gym)
    if a.job == "all":
        results = run_all(rt, db, gid, trigger="cli", force=True, dry_run=a.dry_run)
    elif a.job in JOBS:
        results = [run_job(rt, db, gid, a.job, trigger="cli", force=True, dry_run=a.dry_run)]
    else:
        sys.exit("Unknown job. Use one of: " + ", ".join(JOBS) + ", all")
    for r in results:
        r["counts"] = {k: v for k, v in r["counts"].items() if k != "summary" and (k != "candidates" or a.dry_run)}
    _print(results)
    if not a.dry_run and not a.no_dispatch:
        from ..services import messages
        _print({"dispatch": messages.dispatch_due(rt, db, gid, limit=100, trigger="cli")})
    if any(r["status"] == "failed" for r in results):
        sys.exit(1)


def register(sub):
    p = sub.add_parser("run-due", help="run every due automation job (all gyms, or --gym) and dispatch queued WhatsApp messages")
    p.add_argument("--gym", help="gym slug (default: all active non-demo gyms)")
    p.add_argument("--include-demo", action="store_true", help="also run demo gyms (always mock delivery)")
    p.set_defaults(fn=cmd_run_due)
    p = sub.add_parser("dispatch", help="send queued / retry-due WhatsApp messages")
    p.add_argument("--gym", help="gym slug (default: all)")
    p.add_argument("--limit", type=int, default=100)
    p.set_defaults(fn=cmd_dispatch)
    p = sub.add_parser("run-job", help="run one job for one gym now (ignores send_time)")
    p.add_argument("job", help="expiry_reminders | expiry_notices | payment_reminders | daily_report | all")
    p.add_argument("--gym", required=True, help="gym slug")
    p.add_argument("--dry-run", action="store_true", help="show who would be messaged; write nothing")
    p.add_argument("--no-dispatch", action="store_true", help="enqueue only, do not send")
    p.set_defaults(fn=cmd_run_job)
