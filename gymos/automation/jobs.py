"""The four automated jobs. Each decides WHO should be messaged (idempotently) and enqueues; sending is the dispatcher's job.

fn(rt, db, gym_id, *, dry_run=False) -> {"eligible", "queued", "already_queued", "opted_out", "candidates":[...], ...}
dry_run performs no writes (it is also what GET /api/automation/preview shows)."""
from __future__ import annotations

from datetime import date, timedelta

from ..dates import fmt_display
from ..services import members as msvc, messages, settings, stats
from ..validation import fmt_inr, mask_phone

JOBS = ("expiry_reminders", "expiry_notices", "payment_reminders", "daily_report")
JOB_SECTION = {"expiry_reminders": "expiry_reminder", "expiry_notices": "expiry_notice",
               "payment_reminders": "payment_reminder", "daily_report": "daily_report"}
MAX_CANDIDATES = 200


def _counts() -> dict:
    return {"eligible": 0, "queued": 0, "already_queued": 0, "opted_out": 0, "failed": 0, "candidates": []}


def _queue(rt, db, gym_id: int, c: dict, kind: str, member: dict, key: str, detail: str, *, dry_run: bool, extra=None) -> None:
    c["eligible"] += 1
    cand = {"member_id": member["id"], "member_code": member["member_code"], "member_name": member["full_name"],
            "phone": mask_phone(member["phone"]), "detail": detail, "message_key": key}
    if not member["whatsapp_opt_in"]:
        c["opted_out"] += 1
        cand["outcome"] = "skipped_opted_out"
    elif db.scalar("SELECT 1 FROM messages WHERE gym_id=? AND idempotency_key=?", (gym_id, key)):
        c["already_queued"] += 1
        cand["outcome"] = "already_queued"
    elif dry_run:
        cand["outcome"] = "would_queue"
        c["queued"] += 1
    else:
        try:
            row = messages.enqueue(rt, db, gym_id, kind, member_id=member["id"], extra=extra, idempotency_key=key)
        except Exception as e:           # one bad row must not stop the batch
            c["failed"] += 1
            cand["outcome"] = "error"
            cand["error"] = f"{type(e).__name__}: {e}"[:200]
        else:
            if row is None:
                cand["outcome"] = "skipped"
            else:
                c["queued"] += 1
                cand["outcome"] = "queued"
    if len(c["candidates"]) < MAX_CANDIDATES:
        c["candidates"].append(cand)


def _gym_today(rt, db, gym_id: int):
    gym = msvc.get_gym_row(db, gym_id)
    return gym, rt.clock.today(gym["timezone"])


# ---------------------------------------------------------------- expiry reminders
def expiry_reminders(rt, db, gym_id: int, *, dry_run: bool = False) -> dict:
    """Members whose expiry_date is exactly `days_before` days from today (gym-local). Never early, never late."""
    _gym, today = _gym_today(rt, db, gym_id)
    days = settings.get_automation(db, gym_id)["expiry_reminder"]["days_before"]
    target = (today + timedelta(days=days)).isoformat()
    c = _counts()
    c["target_expiry_date"] = target
    for m in db.all("SELECT * FROM members WHERE gym_id=? AND expiry_date=? ORDER BY id", (gym_id, target)):
        _queue(rt, db, gym_id, c, "expiry_reminder", m, f"expiry_reminder:{m['id']}:{m['expiry_date']}",
               f"expires {fmt_display(date.fromisoformat(m['expiry_date']))} (in {days} days)", dry_run=dry_run)
    return c


# ---------------------------------------------------------------- expiry notices
def expiry_notices(rt, db, gym_id: int, *, dry_run: bool = False) -> dict:
    """Members that just expired: persists active->expired (services.members.sync_statuses) and notifies each once.
    Members that expired earlier than `recent_expired_days` ago are never notified (no spam after a long outage/import)."""
    _gym, today = _gym_today(rt, db, gym_id)
    a = settings.get_automation(db, gym_id)
    oldest = (today - timedelta(days=a["recent_expired_days"])).isoformat()
    yesterday = (today - timedelta(days=1)).isoformat()
    if dry_run:
        rows = db.all("SELECT * FROM members WHERE gym_id=? AND expiry_date<? AND expiry_date>=? AND (status='active' OR expiry_date=?)"
                      " ORDER BY expiry_date, id", (gym_id, today.isoformat(), oldest, yesterday))
    else:
        newly = msvc.sync_statuses(rt, db, gym_id)
        ids = {r["id"] for r in newly if r["expiry_date"] >= oldest}
        yrows = db.all("SELECT id FROM members WHERE gym_id=? AND expiry_date=?", (gym_id, yesterday))   # synced elsewhere already
        ids |= {r["id"] for r in yrows}
        rows = [msvc.get_member_row(db, gym_id, i) for i in sorted(ids)]
    c = _counts()
    c["newly_expired"] = len(rows)
    for m in rows:
        _queue(rt, db, gym_id, c, "expiry_notice", m, f"expiry_notice:{m['id']}:{m['expiry_date']}",
               f"expired {fmt_display(date.fromisoformat(m['expiry_date']))}", dry_run=dry_run)
    return c


# ---------------------------------------------------------------- payment reminders
def payment_reminder_number(days_since: int, first_after: int, repeat_every: int, max_reminders: int) -> int:
    """Which reminder (1-based) is current `days_since` the balance began; 0 = none due yet / all sent."""
    if days_since < first_after:
        return 0
    n = (days_since - first_after) // repeat_every + 1
    return n if n <= max_reminders else 0


def payment_reminders(rt, db, gym_id: int, *, dry_run: bool = False) -> dict:
    """Outstanding balance >= min_balance. Reminder n is due first_after_days + (n-1)*repeat_every_days after
    `balance_since`; at most max_reminders per outstanding balance; one message per slot (idempotent), no backlog."""
    _gym, today = _gym_today(rt, db, gym_id)
    p = settings.get_automation(db, gym_id)["payment_reminder"]
    min_paise = int(round(float(p["min_balance"]) * 100))
    c = _counts()
    rows = db.all("SELECT * FROM members WHERE gym_id=? AND balance_paise>0 AND balance_paise>=? AND balance_since IS NOT NULL ORDER BY id",
                  (gym_id, min_paise))
    for m in rows:
        since = date.fromisoformat(m["balance_since"])
        n = payment_reminder_number((today - since).days, p["first_after_days"], p["repeat_every_days"], p["max_reminders"])
        if n == 0:
            continue
        _queue(rt, db, gym_id, c, "payment_reminder", m, f"payment_reminder:{m['id']}:{m['balance_since']}:{n}",
               f"balance Rs {fmt_inr(m['balance_paise'])} since {fmt_display(since)} (reminder {n} of {p['max_reminders']})",
               dry_run=dry_run)
    return c


# ---------------------------------------------------------------- daily report
def daily_report(rt, db, gym_id: int, *, dry_run: bool = False) -> dict:
    """One summary per gym-local date to the OWNER's number."""
    gym, today = _gym_today(rt, db, gym_id)
    a = settings.get_automation(db, gym_id)
    summary = stats.daily_summary(rt, db, gym_id, today, expiring_window_days=a["expiring_window_days"],
                                  recent_expired_days=a["recent_expired_days"])
    key = f"daily_report:{gym_id}:{today.isoformat()}"
    c = {"eligible": 1, "queued": 0, "already_queued": 0, "opted_out": 0, "failed": 0, "candidates": [], "summary": summary}
    cand = {"member_id": None, "member_code": "", "member_name": gym["owner_name"], "phone": mask_phone(gym["owner_phone"]),
            "detail": "daily summary for " + fmt_display(today), "message_key": key}
    if db.scalar("SELECT 1 FROM messages WHERE gym_id=? AND idempotency_key=?", (gym_id, key)):
        c["already_queued"], cand["outcome"] = 1, "already_queued"
    elif dry_run:
        c["queued"], cand["outcome"] = 1, "would_queue"
        cand["body_preview"] = messages.preview(rt, db, gym_id, "daily_report", None, {"summary": summary})
    else:
        row = messages.enqueue(rt, db, gym_id, "daily_report", extra={"summary": summary}, idempotency_key=key, recipient="owner")
        c["queued"], cand["outcome"] = (1, "queued") if row else (0, "skipped")
    c["candidates"].append(cand)
    return c


RUNNERS = {"expiry_reminders": expiry_reminders, "expiry_notices": expiry_notices,
           "payment_reminders": payment_reminders, "daily_report": daily_report}
