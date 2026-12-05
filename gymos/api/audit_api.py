"""Own-gym audit log (gym-scoped, read-only)."""
from __future__ import annotations

from flask import Blueprint, g, request

from .. import auth
from ..app import get_db
from ..services import gyms
from .util import ok, paging

bp = Blueprint("audit_api", __name__, url_prefix="/api/audit")


@bp.get("")
@auth.require_gym
def list_audit():
    limit, offset = paging(50, 200)
    return ok(gyms.list_audit(get_db(), g.gym_id, limit, offset, request.args.get("action", "")))
