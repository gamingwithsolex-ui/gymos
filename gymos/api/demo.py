"""Demo gym reset (only ever for a gym flagged is_demo)."""
from __future__ import annotations

from flask import Blueprint, g

from .. import auth
from ..app import current_rt, get_db
from ..errors import Forbidden
from ..services import demo
from .util import ok

bp = Blueprint("demo_api", __name__, url_prefix="/api/demo")


@bp.post("/reset")
@auth.require_gym
def reset_demo():
    if not g.gym["is_demo"]:
        raise Forbidden("Only the demo gym can be reset.", code="not_demo_gym")
    rt, db = current_rt(), get_db()
    gid = demo.seed_demo_gym(rt, db, reset=True, gym_id=g.gym_id)      # pinned to THIS gym
    return ok({"ok": True, "gym_id": gid, "members": db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gid,))})
