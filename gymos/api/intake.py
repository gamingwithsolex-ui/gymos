"""Public machine endpoint: Google Form -> Apps Script -> n8n -> here. Authenticated by a per-gym key (only its sha256 is stored)."""
from __future__ import annotations

import sqlite3

from flask import Blueprint, current_app, g, request

from ..app import current_rt, get_db
from ..errors import ApiError, Conflict, RateLimited, Unauthorized, ValidationError
from ..services import integrations, members as msvc, messages
from ..validation import Fields, normalize_name, opt_text, req_bool, req_text
from .util import body, ok

bp = Blueprint("intake_api", __name__, url_prefix="/api/intake")


def _authenticate() -> int:
    db = get_db()
    gid = integrations.gym_for_form_key(db, request.headers.get("X-Gym-Intake-Key", ""))
    gym = db.one("SELECT status FROM gyms WHERE id=?", (gid,)) if gid else None
    if not gym or gym["status"] != "active":
        allowed, retry = current_app.limiter.hit(f"intake-bad:{g.client_ip}", 20)
        if not allowed:
            raise RateLimited(retry)
        raise Unauthorized("Invalid intake key.", code="intake_key_invalid")
    return gid


@bp.post("/ping")
def ping():
    rt, db = current_rt(), get_db()
    gid = _authenticate()
    integrations.touch_form_seen(rt, db, gid)
    return ok({"status": "ok"})


def _resolve_plan(db, gym_id: int, text: str):
    key = normalize_name(text)
    plans = db.all("SELECT * FROM plans WHERE gym_id=? AND is_active=1", (gym_id,))
    for p in plans:
        if p["name_key"] == key:
            return p
    for sep in (" - ", " – ", " — ", " (", " | ", ":"):
        if sep in text:
            head = normalize_name(text.split(sep, 1)[0])
            for p in plans:
                if p["name_key"] == head:
                    return p
    return None


@bp.post("/form")
def form():
    rt, db = current_rt(), get_db()
    gym_id = _authenticate()
    data = body()
    f = Fields()
    rid = data.get("response_id")
    rid = str(rid).strip() if isinstance(rid, (str, int)) and not isinstance(rid, bool) else ""
    if not rid or len(rid) > 100:
        f.add("response_id", "response_id is required (at most 100 characters).")
    plan_text = req_text(f, data, "plan", "Plan", max_len=80)
    opt_text(f, data, "submitted_at", "Submitted at", max_len=40)
    plan = _resolve_plan(db, gym_id, plan_text) if plan_text else None
    payload = {"full_name": data.get("full_name"), "phone": data.get("phone"), "plan_id": plan["id"] if plan else 0,
               "joining_date": data.get("joining_date"), "amount_paid": data.get("amount_paid"),
               "whatsapp_opt_in": req_bool(data, "whatsapp_opt_in", True)}
    if plan_text and not plan:
        names = ", ".join(r["name"] for r in db.all("SELECT name FROM plans WHERE gym_id=? AND is_active=1 ORDER BY name", (gym_id,)))
        f.add("plan", "Unknown plan. Active plans: " + (names or "none") + ".")
    if not plan:
        # report every problem at once (name, phone, amount...) instead of only the first one
        try:
            msvc.prepare_registration(rt, db, gym_id, payload, source="form")
        except ValidationError as e:
            for k, v in (e.fields or {}).items():
                if k != "plan_id":
                    f.add({"initial_payment": "amount_paid"}.get(k, k), v)
    f.check()

    existing = db.one("SELECT member_code, expiry_date FROM members WHERE gym_id=? AND external_ref=?", (gym_id, rid))
    if existing:
        integrations.touch_form_seen(rt, db, gym_id)
        return ok({"status": "duplicate", "member_code": existing["member_code"]})

    try:
        member = msvc.register_member(rt, db, gym_id, payload, source="form", external_ref=rid)
    except Conflict as e:
        if e.code == "duplicate_member":
            integrations.touch_form_seen(rt, db, gym_id)
            return ok({"status": "duplicate", "member_code": (e.extra or {}).get("existing_member_code", "")})
        raise
    except sqlite3.IntegrityError:                  # concurrent delivery of the very same response
        row = db.one("SELECT member_code FROM members WHERE gym_id=? AND external_ref=?", (gym_id, rid))
        if row:
            return ok({"status": "duplicate", "member_code": row["member_code"]})
        raise
    except ValidationError as e:
        rename = {"initial_payment": "amount_paid", "plan_id": "plan"}
        raise ValidationError({rename.get(k, k): v for k, v in (e.fields or {}).items()}, e.message)
    except ApiError as e:
        if e.fields and "initial_payment" in e.fields:
            e.fields = {("amount_paid" if k == "initial_payment" else k): v for k, v in e.fields.items()}
        raise
    integrations.touch_form_seen(rt, db, gym_id)
    messages.dispatch_soon(rt, db, gym_id)
    return ok({"status": "created", "member_code": member["member_code"], "expiry_date": member["expiry_date"]}, 201)
