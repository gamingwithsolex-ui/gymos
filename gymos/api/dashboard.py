"""Dashboard overview (gym-scoped)."""
from __future__ import annotations

from flask import Blueprint, g

from .. import auth
from ..app import current_rt, get_db
from ..services import stats
from .util import ok

bp = Blueprint("dashboard_api", __name__, url_prefix="/api/dashboard")


@bp.get("/overview")
@auth.require_gym
def overview():
    return ok(stats.overview(current_rt(), get_db(), g.gym_id))
