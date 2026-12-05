"""Gym-scoped integration settings and honest status."""
from __future__ import annotations

from flask import Blueprint, g

from .. import auth
from ..app import current_rt, get_db
from ..services import integrations as svc
from .util import body, ok

bp = Blueprint("integrations_api", __name__, url_prefix="/api/integrations")


@bp.get("")
@auth.require_gym
def status():
    return ok(svc.get_status(current_rt(), get_db(), g.gym_id))


@bp.get("/webhook-info")
@auth.require_gym
def webhook_info():
    return ok(svc.webhook_info(current_rt(), get_db(), g.gym_id))


@bp.put("/whatsapp")
@auth.require_gym
def put_whatsapp():
    return ok({"whatsapp": svc.update_whatsapp(current_rt(), get_db(), g.gym_id, body())})


@bp.post("/whatsapp/validate")
@auth.require_gym
def validate_whatsapp():
    return ok({"whatsapp": svc.validate_whatsapp(current_rt(), get_db(), g.gym_id)})


@bp.put("/sheets")
@auth.require_gym
def put_sheets():
    return ok({"sheets": svc.update_sheets(current_rt(), get_db(), g.gym_id, body())})


@bp.post("/sheets/validate")
@auth.require_gym
def validate_sheets():
    return ok({"sheets": svc.validate_sheets(current_rt(), get_db(), g.gym_id)})


@bp.put("/form")
@auth.require_gym
def put_form():
    return ok({"form": svc.update_form(current_rt(), get_db(), g.gym_id, body())})


@bp.post("/form/rotate-key")
@auth.require_gym
def rotate_key():
    r = svc.rotate_form_key(current_rt(), get_db(), g.gym_id)
    resp, status = ok({"key": r["key"], "hint": r["hint"], "form": r["form"], "note": "Copy this key now; it is shown only once."}, 201)
    resp.headers["Cache-Control"] = "no-store"
    return resp, status


@bp.put("/n8n")
@auth.require_gym
def put_n8n():
    return ok({"n8n": svc.update_n8n(current_rt(), get_db(), g.gym_id, body())})


@bp.post("/n8n/validate")
@auth.require_gym
def validate_n8n():
    return ok({"n8n": svc.validate_n8n(current_rt(), get_db(), g.gym_id)})
