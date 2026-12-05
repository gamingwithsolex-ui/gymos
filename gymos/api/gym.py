"""Gym profile and logo (gym-scoped)."""
from __future__ import annotations

from flask import Blueprint, Response, g

from .. import auth
from ..app import current_rt, get_db
from ..services import gyms
from .util import body, ok

bp = Blueprint("gym_api", __name__, url_prefix="/api/gym")


@bp.get("")
@auth.require_gym
def get_gym():
    return ok({"gym": gyms.get_gym(get_db(), g.gym_id)})


@bp.put("")
@auth.require_gym
def put_gym():
    return ok({"gym": gyms.update_gym(current_rt(), get_db(), g.gym_id, body())})


@bp.put("/logo")
@auth.require_gym
def put_logo():
    return ok({"gym": gyms.set_logo(current_rt(), get_db(), g.gym_id, body())})


@bp.get("/logo")
@auth.require_gym
def get_logo():
    ctype, blob = gyms.get_logo(get_db(), g.gym_id)
    resp = Response(blob, mimetype=ctype)
    resp.headers["Cache-Control"] = "private, no-cache"
    resp.headers["Content-Disposition"] = "inline"
    return resp


@bp.delete("/logo")
@auth.require_gym
def delete_logo():
    return ok({"gym": gyms.delete_logo(current_rt(), get_db(), g.gym_id)})
