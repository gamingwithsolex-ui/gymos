"""Platform admin: automation tokens and platform events (n8n error monitoring)."""
from __future__ import annotations

import json

from flask import Blueprint, request

from .. import audit, auth
from ..app import current_rt, get_db
from ..errors import NotFound, ValidationError
from ..validation import clean_text
from .util import body, ok, paging

bp = Blueprint("platform_tokens_api", __name__, url_prefix="/api/platform")


def _tok(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "hint": "gos_••••" + r["token_hint"], "scope": r["scope"],
            "created_at": r["created_at"], "last_used_at": r["last_used_at"], "revoked_at": r["revoked_at"]}


@bp.get("/tokens")
@auth.require_admin
def list_tokens():
    return ok({"items": [_tok(r) for r in get_db().all("SELECT * FROM api_tokens ORDER BY id DESC")]})


@bp.post("/tokens")
@auth.require_admin
def create_token():
    from flask import g
    rt, db = current_rt(), get_db()
    name = clean_text(body().get("name", ""), max_len=60)
    if len(name) < 2:
        raise ValidationError({"name": "Give the token a name (at least 2 characters), e.g. 'n8n production'."})
    with db.tx():
        token = auth.new_api_token(rt, db, name, g.user["id"])
        row = db.one("SELECT * FROM api_tokens WHERE token_hash=?", (auth.sha256(token),))
        audit.record(db, rt, "platform.token_created", entity_type="api_token", entity_id=row["id"], details={"name": name})
    resp, status = ok({"token": token, "item": _tok(row), "note": "Copy this token now; it is shown only once."}, 201)
    resp.headers["Cache-Control"] = "no-store"
    return resp, status


@bp.delete("/tokens/<int:token_id>")
@auth.require_admin
def revoke_token(token_id):
    rt, db = current_rt(), get_db()
    with db.tx():
        row = db.one("SELECT * FROM api_tokens WHERE id=?", (token_id,))
        if not row:
            raise NotFound("Token not found.")
        if not row["revoked_at"]:
            db.run("UPDATE api_tokens SET revoked_at=? WHERE id=?", (rt.clock.now_iso(), token_id))
            audit.record(db, rt, "platform.token_revoked", entity_type="api_token", entity_id=token_id, details={"name": row["name"]})
        row = db.one("SELECT * FROM api_tokens WHERE id=?", (token_id,))
    return ok({"item": _tok(row)})


def _event(r: dict) -> dict:
    try:
        details = json.loads(r["details_json"] or "{}")
    except ValueError:
        details = {}
    return {"id": r["id"], "ts": r["ts"], "source": r["source"], "severity": r["severity"], "gym_id": r["gym_id"],
            "title": r["title"], "details": details, "acknowledged_at": r["acknowledged_at"]}


@bp.get("/events")
@auth.require_admin
def list_events():
    db = get_db()
    limit, offset = paging(50, 200)
    where, params = ["1=1"], []
    if request.args.get("acknowledged") in ("0", "false"):
        where.append("acknowledged_at IS NULL")
    elif request.args.get("acknowledged") in ("1", "true"):
        where.append("acknowledged_at IS NOT NULL")
    sev = request.args.get("severity", "")
    if sev in ("info", "warning", "error"):
        where.append("severity=?")
        params.append(sev)
    w = " AND ".join(where)
    total = db.scalar("SELECT COUNT(*) FROM platform_events WHERE " + w, params)
    rows = db.all("SELECT * FROM platform_events WHERE " + w + " ORDER BY id DESC LIMIT ? OFFSET ?", (*params, limit, offset))
    unack = db.scalar("SELECT COUNT(*) FROM platform_events WHERE acknowledged_at IS NULL")
    return ok({"items": [_event(r) for r in rows], "total": total, "limit": limit, "offset": offset, "unacknowledged": unack})


@bp.post("/events/<int:event_id>/ack")
@auth.require_admin
def ack_event(event_id):
    rt, db = current_rt(), get_db()
    with db.tx():
        r = db.one("SELECT * FROM platform_events WHERE id=?", (event_id,))
        if not r:
            raise NotFound("Event not found.")
        if not r["acknowledged_at"]:
            db.run("UPDATE platform_events SET acknowledged_at=? WHERE id=?", (rt.clock.now_iso(), event_id))
        r = db.one("SELECT * FROM platform_events WHERE id=?", (event_id,))
    return ok({"event": _event(r)})
