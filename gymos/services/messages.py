"""WhatsApp message outbox: enqueue (no I/O, idempotent), dispatch (network I/O, retries with back-off), delivery log.

Statuses: queued -> sending -> sent | failed (retry due at next_attempt_at) | dead (gave up / permanent) | skipped.
Demo gyms are ALWAYS delivered through the mock transport, whatever the configuration."""
from __future__ import annotations

import json
import logging
import secrets
from datetime import date, timedelta

from .. import audit
from ..automation import finish_run, start_run
from ..clock import utc_iso
from ..dates import fmt_display
from ..errors import ApiError, Conflict, NotFound
from ..validation import fmt_inr, mask_phone, wa_digits
from ..whatsapp import WhatsAppClient, WhatsAppError, mock as wa_mock
from ..whatsapp.webhook import RANK
from . import integrations, members as msvc, settings

log = logging.getLogger("gymos.messages")

KINDS = ("welcome", "expiry_reminder", "expiry_notice", "payment_reminder", "renewal_confirmation", "daily_report", "test")
OWNER_KINDS = ("daily_report", "test")
BACKOFF_MINUTES = (5, 15, 60, 240)      # delay before attempt 2, 3, 4, ... (last value repeats)
STALE_SENDING_MINUTES = 15              # a 'sending' row older than this belongs to a crashed worker
UNAPPROVED = ("rejected", "paused", "missing", "draft")


def template_key_for(kind: str) -> str:
    return "daily_report" if kind == "test" else kind


# ------------------------------------------------------------------ building a message
def _gym_phone(gym: dict) -> str:
    return gym["contact_phone"] or gym["owner_phone"]


def build_variables(rt, db, gym: dict, kind: str, member: dict | None, extra: dict | None) -> dict:
    extra = extra or {}
    gid = gym["id"]
    if kind in OWNER_KINDS:
        summary = extra.get("summary")
        if not summary:
            from . import stats
            a = settings.get_automation(db, gid)
            summary = stats.daily_summary(rt, db, gid, rt.clock.today(gym["timezone"]),
                                          expiring_window_days=a["expiring_window_days"], recent_expired_days=a["recent_expired_days"])
        v = {"owner_name": gym["owner_name"], "report_date": fmt_display(date.fromisoformat(summary["date"])),
             "gym_name": gym["name"], "total_members": summary["total_members"], "active_members": summary["active_members"],
             "expiring_soon": summary["expiring_soon"], "recently_expired": summary["recently_expired"],
             "new_today": summary["new_today"], "collected_today": fmt_inr(summary["collected_today_paise"]),
             "outstanding_total": fmt_inr(summary["outstanding_total_paise"]), "renewals_today": summary["renewals_today"]}
    else:
        m = member
        balance = max(int(m["total_fee_paise"]) - int(m["paid_paise"]), 0)
        v = {"name": m["full_name"], "gym_name": gym["name"], "gym_phone": _gym_phone(gym),
             "plan_name": m["plan_name"], "expiry_date": fmt_display(date.fromisoformat(m["expiry_date"])),
             "member_code": m["member_code"], "balance": fmt_inr(balance)}
        if kind == "renewal_confirmation":
            period = None
            if extra.get("period_id"):
                period = db.one("SELECT * FROM membership_periods WHERE gym_id=? AND id=? AND member_id=?",
                                (gid, int(extra["period_id"]), m["id"]))
            v["plan_name"] = period["plan_name"] if period else m["plan_name"]
            v["new_expiry_date"] = fmt_display(date.fromisoformat(period["end_date"] if period else m["expiry_date"]))
            v["amount_paid"] = fmt_inr(int(extra.get("amount_paid_paise") or 0))
    keys = settings.VARIABLES[template_key_for(kind)]
    return {k: settings.clean_param(v[k]) for k in keys}


def preview(rt, db, gym_id: int, kind: str, member: dict | None, extra: dict | None = None) -> str:
    """Rendered body for a would-be message (used by dry-runs). No writes."""
    gym = msvc.get_gym_row(db, gym_id)
    tpl = settings.get_template_row(rt, db, gym_id, template_key_for(kind))
    return settings.render(tpl["body"], build_variables(rt, db, gym, kind, member, extra))


# ------------------------------------------------------------------ enqueue (no network)
def enqueue(rt, db, gym_id: int, kind: str, *, member_id: int | None = None, extra: dict | None = None,
            idempotency_key: str, recipient: str = "member") -> dict | None:
    with db.tx():                          # check-then-insert must be atomic (also when the caller has no transaction)
        return _enqueue(rt, db, gym_id, kind, member_id=member_id, extra=extra, idempotency_key=idempotency_key,
                        recipient=recipient)


def _enqueue(rt, db, gym_id, kind, *, member_id, extra, idempotency_key, recipient):
    if kind not in KINDS:
        raise ValueError(f"unknown message kind {kind!r}")
    if recipient not in ("member", "owner"):
        raise ValueError("recipient must be 'member' or 'owner'")
    existing = db.one("SELECT * FROM messages WHERE gym_id=? AND idempotency_key=?", (gym_id, idempotency_key))
    if existing:
        return existing
    auto = settings.get_automation(db, gym_id)
    if kind != "test" and (not auto["enabled"] or not auto.get(kind, {}).get("enabled", True)):
        return None
    if kind in OWNER_KINDS:
        recipient = "owner"
    gym = msvc.get_gym_row(db, gym_id)
    member = None
    if recipient == "member":
        if member_id is None:
            raise ValueError("member_id is required for member messages")
        member = msvc.get_member_row(db, gym_id, member_id)
        if not member:
            raise NotFound("Member not found.")
        if not member["whatsapp_opt_in"]:
            return None
        masked, code = mask_phone(member["phone"]), member["member_code"]
    else:
        member_id, masked, code = None, mask_phone(gym["owner_phone"]), ""
    tkey = template_key_for(kind)
    tpl = settings.get_template_row(rt, db, gym_id, tkey)
    variables = build_variables(rt, db, gym, kind, member, extra)
    now = rt.clock.now_iso()
    mid = db.insert(
        "INSERT INTO messages(gym_id, member_id, member_code, recipient_masked, recipient_kind, kind, template_key,"
        " idempotency_key, variables_json, body_preview, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'queued',?,?)",
        (gym_id, member_id, code, masked, recipient, kind, tkey, idempotency_key, json.dumps(variables, ensure_ascii=False),
         settings.render(tpl["body"], variables), now, now))
    return db.one("SELECT * FROM messages WHERE gym_id=? AND id=?", (gym_id, mid))


# ------------------------------------------------------------------ dispatch (network)
def _backoff(attempts: int) -> int:
    return BACKOFF_MINUTES[min(max(attempts, 1), len(BACKOFF_MINUTES)) - 1]


def _due_ids(rt, db, gym_id: int, limit: int, only_ids=None) -> list[int]:
    now = rt.clock.now()
    sql = ("SELECT id FROM messages WHERE gym_id=? AND ((status IN ('queued','failed') AND (next_attempt_at IS NULL OR next_attempt_at<=?))"
           " OR (status='sending' AND updated_at<=?))")
    params: list = [gym_id, utc_iso(now), utc_iso(now - timedelta(minutes=STALE_SENDING_MINUTES))]
    if only_ids:
        sql += " AND id IN (%s)" % ",".join("?" * len(only_ids))
        params += list(only_ids)
    return [r["id"] for r in db.all(sql + " ORDER BY id LIMIT ?", (*params, limit))]


def _finish(rt, db, gym_id: int, mid: int, **cols) -> None:
    cols["updated_at"] = rt.clock.now_iso()
    sets = ", ".join(f"{k}=?" for k in cols)
    with db.tx():
        db.run(f"UPDATE messages SET {sets} WHERE gym_id=? AND id=?", (*cols.values(), gym_id, mid))


def _mode(rt, gym: dict) -> str:
    if gym["is_demo"]:
        return "mock"                      # hard rule: demo gyms never send for real
    return rt.cfg.whatsapp_mode


def _note_auth_failure(rt, db, gym_id: int, err: WhatsAppError) -> None:
    with db.tx():
        db.run("UPDATE gym_settings SET wa_last_check_at=?, wa_last_check_ok=0, wa_last_check_detail=? WHERE gym_id=?",
               (rt.clock.now_iso(), err.message[:300], gym_id))


def _send_one(rt, db, gym: dict, mid: int, ctx: dict) -> str:
    """Process one message. Returns 'sent'|'mock'|'retry'|'dead'|'skipped'|'raced'|'rate_limited'."""
    gid = gym["id"]
    now = rt.clock.now()
    cur = db.run(
        "UPDATE messages SET status='sending', attempts=attempts+1, updated_at=? WHERE gym_id=? AND id=?"
        " AND ((status IN ('queued','failed') AND (next_attempt_at IS NULL OR next_attempt_at<=?)) OR (status='sending' AND updated_at<=?))",
        (utc_iso(now), gid, mid, utc_iso(now), utc_iso(now - timedelta(minutes=STALE_SENDING_MINUTES))))
    if cur.rowcount != 1:
        return "raced"
    msg = db.one("SELECT * FROM messages WHERE gym_id=? AND id=?", (gid, mid))
    attempts = msg["attempts"]
    if attempts > msg["max_attempts"]:
        _finish(rt, db, gid, mid, status="dead", error_code="max_attempts", error_message="Gave up after too many attempts.")
        return "dead"

    # recipient (looked up now so a corrected phone number / an opt-out is respected)
    if msg["recipient_kind"] == "owner":
        phone = gym["owner_phone"]
    else:
        m = msvc.get_member_row(db, gid, msg["member_id"]) if msg["member_id"] else None
        if not m:
            _finish(rt, db, gid, mid, status="skipped", skip_reason="Member no longer exists.")
            return "skipped"
        if not m["whatsapp_opt_in"]:
            _finish(rt, db, gid, mid, status="skipped", skip_reason="Member opted out of WhatsApp messages.")
            return "skipped"
        phone = m["phone"]

    mode = _mode(rt, gym)
    if mode == "disabled":
        _finish(rt, db, gid, mid, status="skipped", skip_reason="WhatsApp sending is disabled (GYMOS_WHATSAPP_MODE=disabled).")
        return "skipped"
    if mode == "mock":
        _finish(rt, db, gid, mid, status="sent", delivery_mode="mock", provider_message_id=wa_mock.send(gid, mid, attempts),
                provider_status="mock", sent_at=rt.clock.now_iso(), next_attempt_at=None, error_code="", error_message="")
        return "mock"

    # live
    cfg = ctx.get("wa")
    if cfg is None:
        cfg = ctx["wa"] = integrations.whatsapp_config(rt, db, gid)
    if not cfg["ok"]:
        _finish(rt, db, gid, mid, status="dead", error_code="no_credentials", error_message=cfg["problem"][:500])
        return "dead"
    tpl = db.one("SELECT * FROM message_templates WHERE gym_id=? AND key=?", (gid, msg["template_key"]))
    if not tpl:
        _finish(rt, db, gid, mid, status="dead", error_code="no_template", error_message="Message template not found.")
        return "dead"
    if tpl["approval_status"] in UNAPPROVED:
        _finish(rt, db, gid, mid, status="dead", error_code="template_not_approved",
                error_message=f"Template '{tpl['meta_name']}' is {tpl['approval_status']}; it must be approved by Meta before sending.")
        return "dead"
    try:
        variables = json.loads(msg["variables_json"] or "{}")
    except ValueError:
        variables = {}
    values = [settings.clean_param(variables.get(k)) for k in settings.VARIABLES[msg["template_key"]]]
    try:
        client = WhatsAppClient(rt, cfg["phone_number_id"], cfg["access_token"], cfg["waba_id"])
        wamid = client.send_template(wa_digits(phone), tpl["meta_name"], tpl["language"], values)    # NO transaction open here
    except WhatsAppError as e:
        if e.is_auth:
            _note_auth_failure(rt, db, gid, e)
        if e.retryable and attempts < msg["max_attempts"]:
            nxt = utc_iso(rt.clock.now() + timedelta(minutes=_backoff(attempts)))
            _finish(rt, db, gid, mid, status="failed", error_code=e.code, error_message=e.message[:500], next_attempt_at=nxt,
                    delivery_mode="live")
            return "rate_limited" if e.kind == "rate_limit" else "retry"
        _finish(rt, db, gid, mid, status="dead", error_code=e.code, error_message=e.message[:500], next_attempt_at=None,
                delivery_mode="live")
        return "dead"
    _finish(rt, db, gid, mid, status="sent", delivery_mode="live", provider_message_id=wamid, provider_status="sent",
            sent_at=rt.clock.now_iso(), next_attempt_at=None, error_code="", error_message="")
    return "sent"


def _dispatch_gym(rt, db, gym_id: int, limit: int, trigger: str, only_ids=None) -> dict:
    counts = {"due": 0, "sent": 0, "mock_sent": 0, "retry": 0, "dead": 0, "skipped": 0, "locked": False}
    gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    if not gym or gym["status"] != "active":
        return counts
    ids = _due_ids(rt, db, gym_id, limit, only_ids)
    counts["due"] = len(ids)
    if not ids:
        return counts
    run_id = start_run(rt, db, gym_id, "dispatch", trigger)
    if run_id is None:
        counts["locked"] = True
        return counts
    ctx: dict = {}
    err = ""
    try:
        for mid in ids:
            res = _send_one(rt, db, gym, mid, ctx)
            if res == "sent":
                counts["sent"] += 1
            elif res == "mock":
                counts["mock_sent"] += 1
            elif res in ("retry", "rate_limited"):
                counts["retry"] += 1
                if res == "rate_limited":
                    break                       # back off the whole gym, not message by message
            elif res == "dead":
                counts["dead"] += 1
            elif res == "skipped":
                counts["skipped"] += 1
    except Exception as e:                      # never leave the single-flight lock behind
        log.exception("dispatch failed gym=%s", gym_id)
        err = f"{type(e).__name__}: {e}"[:300]
    finally:
        finish_run(rt, db, run_id, "failed" if err else "success", counts, err)
    return counts


def dispatch_due(rt, db, gym_id: int | None = None, *, limit: int = 50, trigger: str = "system", only_ids=None) -> dict:
    """Send queued messages and retries that are due. gym_id=None: every active gym with due messages.
    Single-flight per gym (automation_runs). Returns aggregate counts."""
    total = {"due": 0, "sent": 0, "mock_sent": 0, "retry": 0, "dead": 0, "skipped": 0, "locked": 0, "gyms": 0}
    if gym_id is not None:
        gyms = [gym_id]
    else:
        now = rt.clock.now()
        gyms = [r["gym_id"] for r in db.all(
            "SELECT DISTINCT m.gym_id FROM messages m JOIN gyms g ON g.id=m.gym_id WHERE g.status='active' AND"
            " ((m.status IN ('queued','failed') AND (m.next_attempt_at IS NULL OR m.next_attempt_at<=?)) OR (m.status='sending' AND m.updated_at<=?))"
            " ORDER BY m.gym_id", (utc_iso(now), utc_iso(now - timedelta(minutes=STALE_SENDING_MINUTES))))]
    for gid in gyms:
        c = _dispatch_gym(rt, db, gid, limit, trigger, only_ids)
        if c["due"]:
            total["gyms"] += 1
        for k in ("due", "sent", "mock_sent", "retry", "dead", "skipped"):
            total[k] += c[k]
        total["locked"] += 1 if c["locked"] else 0
    return total


def dispatch_soon(rt, db, gym_id: int) -> None:
    """Best-effort send right after a request committed. Never raises."""
    try:
        dispatch_due(rt, db, gym_id, limit=10, trigger="event")
    except Exception:
        log.exception("dispatch_soon failed gym=%s", gym_id)


# ------------------------------------------------------------------ API-facing helpers
def message_to_api(r: dict) -> dict:
    return {"id": r["id"], "kind": r["kind"], "member_id": r["member_id"], "member_code": r["member_code"],
            "member_name": r.get("member_name") or "", "recipient_kind": r["recipient_kind"],
            "recipient_masked": r["recipient_masked"], "status": r["status"], "delivery_mode": r["delivery_mode"],
            "provider_status": r["provider_status"], "attempts": r["attempts"], "max_attempts": r["max_attempts"],
            "next_attempt_at": r["next_attempt_at"], "body_preview": r["body_preview"], "error_code": r["error_code"],
            "error_message": r["error_message"], "skip_reason": r["skip_reason"], "created_at": r["created_at"],
            "sent_at": r["sent_at"]}


def get_message(db, gym_id: int, message_id: int) -> dict:
    r = db.one("SELECT m.*, mem.full_name AS member_name FROM messages m LEFT JOIN members mem ON mem.gym_id=m.gym_id AND mem.id=m.member_id"
               " WHERE m.gym_id=? AND m.id=?", (gym_id, message_id))
    if not r:
        raise NotFound("Message not found.")
    return message_to_api(r)


def list_messages(db, gym_id: int, *, status: str = "", kind: str = "", q: str = "", limit: int = 25, offset: int = 0) -> dict:
    where, params = ["m.gym_id=?"], [gym_id]
    if status:
        where.append("m.status=?")
        params.append(status)
    if kind:
        where.append("m.kind=?")
        params.append(kind)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(mem.full_name LIKE ? ESCAPE '\\' OR m.member_code LIKE ? ESCAPE '\\' OR m.body_preview LIKE ? ESCAPE '\\')")
        params += [like, like, like]
    w = " AND ".join(where)
    frm = "FROM messages m LEFT JOIN members mem ON mem.gym_id=m.gym_id AND mem.id=m.member_id WHERE " + w
    total = db.scalar("SELECT COUNT(*) " + frm, params)
    rows = db.all("SELECT m.*, mem.full_name AS member_name " + frm + " ORDER BY m.id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    return {"items": [message_to_api(r) for r in rows], "total": total, "limit": limit, "offset": offset}


def retry_message(rt, db, gym_id: int, message_id: int) -> dict:
    with db.tx():
        r = db.one("SELECT * FROM messages WHERE gym_id=? AND id=?", (gym_id, message_id))
        if not r:
            raise NotFound("Message not found.")
        if r["status"] not in ("failed", "dead", "skipped"):
            raise Conflict(f"A {r['status']} message cannot be retried.", code="not_retryable")
        db.run("UPDATE messages SET status='queued', attempts=0, next_attempt_at=NULL, error_code='', error_message='', skip_reason='',"
               " updated_at=? WHERE gym_id=? AND id=?", (rt.clock.now_iso(), gym_id, message_id))
        audit.record(db, rt, "message.retry_requested", entity_type="message", entity_id=message_id, gym_id=gym_id,
                     details={"kind": r["kind"], "previous_status": r["status"]})
    dispatch_soon(rt, db, gym_id)
    return get_message(db, gym_id, message_id)


def send_test(rt, db, gym_id: int) -> dict:
    """Queue and immediately try to send a daily-summary style test message to the gym OWNER's number only."""
    key = f"test:{gym_id}:{rt.clock.now_iso()}:{secrets.token_hex(3)}"
    with db.tx():
        row = enqueue(rt, db, gym_id, "test", idempotency_key=key, recipient="owner")
        audit.record(db, rt, "message.test_sent", entity_type="message", entity_id=row["id"], gym_id=gym_id,
                     details={"to": row["recipient_masked"]})
    dispatch_due(rt, db, gym_id, limit=1, trigger="manual", only_ids=[row["id"]])
    return get_message(db, gym_id, row["id"])


# ------------------------------------------------------------------ webhook effects (scoped to ONE gym)
def apply_status_update(rt, db, gym_id: int, ev: dict) -> bool:
    with db.tx():
        r = db.one("SELECT id, provider_status FROM messages WHERE gym_id=? AND provider_message_id=?", (gym_id, ev["id"]))
        if not r:
            return False
        new, cur = ev["status"], r["provider_status"]
        if new == "failed":
            if RANK.get(cur, 0) >= 2:
                return False                    # already delivered/read: ignore a late failure
            db.run("UPDATE messages SET provider_status='failed', error_code=?, error_message=?, updated_at=? WHERE gym_id=? AND id=?",
                   (ev["error_code"], ev["error_title"][:500], rt.clock.now_iso(), gym_id, r["id"]))
            return True
        if new in RANK and RANK[new] > RANK.get(cur, 0) or (cur == "failed" and new in RANK):
            db.run("UPDATE messages SET provider_status=?, updated_at=? WHERE gym_id=? AND id=?",
                   (new, rt.clock.now_iso(), gym_id, r["id"]))
            return True
    return False


def apply_opt_out(rt, db, gym_id: int, phone_e164: str) -> int:
    with db.tx():
        ids = [r["id"] for r in db.all("SELECT id FROM members WHERE gym_id=? AND phone=? AND whatsapp_opt_in=1", (gym_id, phone_e164))]
        for mid in ids:
            now = rt.clock.now_iso()
            db.run("UPDATE members SET whatsapp_opt_in=0, opted_out_at=?, updated_at=? WHERE gym_id=? AND id=?", (now, now, gym_id, mid))
            db.run("UPDATE messages SET status='skipped', skip_reason='Member opted out of WhatsApp messages.', updated_at=?"
                   " WHERE gym_id=? AND member_id=? AND status IN ('queued','failed')", (now, gym_id, mid))
            audit.record(db, rt, "member.opted_out", entity_type="member", entity_id=mid, gym_id=gym_id, actor="whatsapp",
                         details={"phone": mask_phone(phone_e164), "via": "STOP keyword"})
        return len(ids)
