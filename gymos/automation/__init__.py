"""Automation: jobs (what to message), scheduler (when to run them) and the execution log (automation_runs).

This module holds the single-flight execution-log helpers so both the dispatcher and the scheduler can use them."""
from __future__ import annotations

import json
import sqlite3
from datetime import timedelta

from ..clock import parse_utc_iso, utc_iso

LOCK_MINUTES = 10


def start_run(rt, db, gym_id: int | None, job: str, trigger: str) -> int | None:
    """Record a 'running' execution. Returns its id, or None when another run of the same job is already in
    flight for this gym (single-flight). A lock older than LOCK_MINUTES is considered crashed and taken over."""
    now = rt.clock.now()
    for _ in range(2):
        try:
            with db.tx():
                return db.insert(
                    "INSERT INTO automation_runs(gym_id, job, trigger, status, started_at, lock_expires_at) VALUES (?,?,?,'running',?,?)",
                    (gym_id, job, trigger, utc_iso(now), utc_iso(now + timedelta(minutes=LOCK_MINUTES))))
        except sqlite3.IntegrityError:
            with db.tx():
                cur = db.one("SELECT id, lock_expires_at FROM automation_runs WHERE gym_id IS ? AND job=? AND status='running'",
                             (gym_id, job))
                if cur and cur["lock_expires_at"] and parse_utc_iso(cur["lock_expires_at"]) > now:
                    return None
                if cur:
                    db.run("UPDATE automation_runs SET status='failed', finished_at=?, error='Lock expired (previous run did not finish)'"
                           " WHERE id=?", (utc_iso(now), cur["id"]))
    return None


def finish_run(rt, db, run_id: int, status: str, counts: dict | None = None, error: str = "") -> None:
    with db.tx():
        db.run("UPDATE automation_runs SET status=?, finished_at=?, counts_json=?, error=?, lock_expires_at=NULL WHERE id=?",
               (status, rt.clock.now_iso(), json.dumps(counts or {}, separators=(",", ":"), default=str), (error or "")[:500], run_id))


def run_to_api(r: dict) -> dict:
    try:
        counts = json.loads(r["counts_json"] or "{}")
    except ValueError:
        counts = {}
    return {"id": r["id"], "job": r["job"], "trigger": r["trigger"], "status": r["status"], "started_at": r["started_at"],
            "finished_at": r["finished_at"], "counts": counts, "error": r["error"]}


def list_runs(db, gym_id: int, limit: int = 30, job: str = "") -> list[dict]:
    sql = "SELECT * FROM automation_runs WHERE gym_id=?"
    params: list = [gym_id]
    if job:
        sql += " AND job=?"
        params.append(job)
    else:
        sql += " AND job<>'dispatch'"
    rows = db.all(sql + " ORDER BY id DESC LIMIT ?", (*params, max(1, min(limit, 200))))
    return [run_to_api(r) for r in rows]
