"""Platform automation endpoints for n8n (bearer token `gos_...`, NOT cookie/CSRF). The token is platform-scoped, so every
handler takes the target gym explicitly, verifies it exists and is active, and only ever touches that gym."""
from __future__ import annotations

import json
import re

from flask import Blueprint, g, request

from .. import audit, auth
from ..app import current_rt, get_db
from ..automation.jobs import JOBS
from ..automation.scheduler import run_job, tick, validate_job
from ..errors import ApiError, NotFound, ValidationError
from ..services import integrations, members as msvc, messages, settings
from ..validation import to_rupees
from .util import body, ok

bp = Blueprint("n8n_api", __name__, url_prefix="/api/n8n")


def _opt_body() -> dict:
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def _gym_id(raw) -> int:
    if isinstance(raw, bool) or not re.fullmatch(r"\d{1,12}", str(raw if raw is not None else "")):
        raise ValidationError({"gym_id": "gym_id is required (a whole number)."})
    return int(raw)


def _active_gym(db, raw) -> dict:
    gym = db.one("SELECT * FROM gyms WHERE id=?", (_gym_id(raw),))
    if not gym:
        raise NotFound("Gym not found.")
    if gym["status"] != "active":
        raise ApiError("This gym is suspended.", code="gym_inactive", status=409)
    g.gym_id = gym["id"]                     # for audit attribution only (never from the client's session)
    return gym


@bp.post("/ping")
@auth.require_token
def ping():
    rt = current_rt()
    return ok({"status": "ok", "time": rt.clock.now_iso(), "mode": rt.cfg.whatsapp_mode})


@bp.get("/gyms")
@auth.require_token
def gyms():
    db = get_db()
    demo = request.args.get("include_demo", "0").lower() in ("1", "true", "yes")
    rows = db.all("SELECT g.id, g.slug, g.name, g.timezone, g.is_demo, COALESCE(s.sheets_spreadsheet_id,'') AS sid FROM gyms g"
                  " LEFT JOIN gym_settings s ON s.gym_id=g.id WHERE g.status='active'" + ("" if demo else " AND g.is_demo=0") + " ORDER BY g.id")
    return ok({"items": [{"id": r["id"], "slug": r["slug"], "name": r["name"], "timezone": r["timezone"], "is_demo": bool(r["is_demo"]),
                          "sheets_spreadsheet_id": r["sid"], "sheets_enabled": bool(r["sid"])} for r in rows]})


@bp.post("/jobs/<job>/run")
@auth.require_token
def run(job):
    rt, db = current_rt(), get_db()
    data = body()
    validate_job(job)
    gym = _active_gym(db, data.get("gym_id"))
    r = run_job(rt, db, gym["id"], job, trigger="n8n", respect_schedule=bool(data.get("respect_schedule", False)),
                force=bool(data.get("force", False)))
    integrations.record_n8n_seen(rt, db, gym["id"])
    counts = {k: v for k, v in r["counts"].items() if k not in ("candidates", "summary")}
    return ok({"job": job, "gym_id": gym["id"], "status": r["status"], "reason": r["reason"], "counts": counts})


@bp.post("/tick")
@auth.require_token
def do_tick():
    rt, db = current_rt(), get_db()
    data = _opt_body()
    gid = None
    if data.get("gym_id") not in (None, ""):
        gid = _active_gym(db, data["gym_id"])["id"]
    return ok(tick(rt, db, gid, trigger="n8n", force=bool(data.get("force", False))))


@bp.post("/dispatch")
@auth.require_token
def dispatch():
    rt, db = current_rt(), get_db()
    data = _opt_body()
    gid = _active_gym(db, data["gym_id"])["id"] if data.get("gym_id") not in (None, "") else None
    return ok({"result": messages.dispatch_due(rt, db, gid, limit=100, trigger="n8n")})


@bp.post("/errors")
@auth.require_token
def errors():
    rt, db = current_rt(), get_db()
    data = body()
    wf, node = str(data.get("workflow", ""))[:100], str(data.get("node", ""))[:100]
    msg = str(data.get("message", ""))[:1000]
    gym_id = None
    if data.get("gym_id") not in (None, ""):
        gid = _gym_id(data["gym_id"])
        gym_id = gid if db.scalar("SELECT 1 FROM gyms WHERE id=?", (gid,)) else None
    with db.tx():
        eid = db.insert("INSERT INTO platform_events(ts, source, severity, gym_id, title, details_json) VALUES (?,?,?,?,?,?)",
                        (rt.clock.now_iso(), "n8n", "error", gym_id, f"{wf or 'workflow'} / {node or 'node'}: {msg[:120]}",
                         json.dumps({"workflow": wf, "node": node, "message": msg, "execution_id": str(data.get("execution_id", ""))[:100]})))
    return ok({"id": eid, "status": "recorded"}, 201)


@bp.post("/sheets-synced")
@auth.require_token
def sheets_synced():
    rt, db = current_rt(), get_db()
    data = body()
    gym = _active_gym(db, data.get("gym_id"))
    rows = data.get("rows", 0)
    if isinstance(rows, bool) or not isinstance(rows, int) or rows < 0:
        raise ValidationError({"rows": "rows must be a whole number (rows written)."})
    integrations.record_sheets_synced(rt, db, gym["id"], rows)
    return ok({"status": "recorded"})


# ---------------------------------------------------------------- read-only exports for the Sheets mirror
def _cell(v):
    if isinstance(v, str) and v[:1] in ("=", "@", "+", "-", "\t", "\r") and not re.fullmatch(r"[+-]?\d[\d ]*", v):
        return "'" + v                        # neutralise spreadsheet formula injection
    return v


def _table(headers, rows):
    return {"headers": headers, "rows": [[_cell(c) for c in r] for r in rows]}


@bp.get("/export/<what>")
@auth.require_token
def export(what):
    rt, db = current_rt(), get_db()
    gym = _active_gym(db, request.args.get("gym_id"))
    gid = gym["id"]
    today = rt.clock.today(gym["timezone"])
    if what == "members":
        win = msvc.windows(rt, db, gid)[0]
        rows = [msvc.row_to_api(r, today, win) for r in db.all("SELECT * FROM members WHERE gym_id=? ORDER BY id", (gid,))]
        return ok(_table(["Member Code", "Name", "Phone", "Plan", "Joining Date", "Start Date", "Expiry Date", "Status", "Days Left",
                          "Total Fee", "Paid", "Balance", "Payment Status", "WhatsApp Opt-in", "Source", "Registered At"],
                         [[m["member_code"], m["full_name"], m["phone"], m["plan_name"], m["joining_date"], m["start_date"], m["expiry_date"],
                           m["status"], m["days_left"], m["total_fee"], m["amount_paid"], m["balance"], m["payment_status"],
                           "yes" if m["whatsapp_opt_in"] else "no", m["source"], m["registered_at"]] for m in rows]))
    if what == "payments":
        rows = db.all("SELECT p.*, m.full_name FROM payments p LEFT JOIN members m ON m.gym_id=p.gym_id AND m.id=p.member_id"
                      " WHERE p.gym_id=? ORDER BY p.id DESC LIMIT 5000", (gid,))
        return ok(_table(["Payment ID", "Date", "Member Code", "Member", "Amount", "Method", "Purpose", "Reference", "Voided", "Recorded At"],
                         [[r["id"], r["paid_on"], r["member_code"], r["full_name"] or "", to_rupees(r["amount_paise"]), r["method"],
                           r["purpose"], r["reference"], "yes" if r["voided_at"] else "", r["created_at"]] for r in rows]))
    if what == "plans":
        rows = db.all("SELECT * FROM plans WHERE gym_id=? ORDER BY id", (gid,))
        return ok(_table(["Plan", "Duration", "Price", "Active", "Description"],
                         [[r["name"], f"{r['duration_count']} {r['duration_unit']}{'s' if r['duration_count'] != 1 else ''}",
                           to_rupees(r["price_paise"]), "yes" if r["is_active"] else "no", r["description"]] for r in rows]))
    if what == "logs":
        rows = db.all("SELECT * FROM messages WHERE gym_id=? ORDER BY id DESC LIMIT 5000", (gid,))
        return ok(_table(["ID", "Created At", "Kind", "Member Code", "Recipient", "Status", "Mode", "Provider Status", "Attempts", "Error"],
                         [[r["id"], r["created_at"], r["kind"], r["member_code"], r["recipient_masked"], r["status"], r["delivery_mode"],
                           r["provider_status"], r["attempts"], r["error_message"] or r["skip_reason"]] for r in rows]))
    if what == "config":
        a = settings.get_automation(db, gid)
        rows = [["gym", gym["name"]], ["timezone", gym["timezone"]], ["automation_enabled", a["enabled"]]]
        for sec in settings.SECTION_KEYS:
            for k, v in a[sec].items():
                rows.append([f"{sec}.{k}", v])
        return ok(_table(["Setting", "Value"], rows))
    raise NotFound("Unknown export.")
