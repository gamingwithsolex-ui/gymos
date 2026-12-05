"""Membership plans (gym-scoped)."""
from __future__ import annotations

from flask import Blueprint, g, request

from .. import auth
from ..app import current_rt, get_db
from ..services import plans
from .util import body, ok

bp = Blueprint("plans_api", __name__, url_prefix="/api/plans")


@bp.get("")
@auth.require_gym
def list_plans():
    inc = str(request.args.get("include_inactive", "0")).lower() in ("1", "true", "yes")
    return ok(plans.list_plans(get_db(), g.gym_id, inc))


@bp.post("")
@auth.require_gym
def create_plan():
    return ok({"plan": plans.create_plan(current_rt(), get_db(), g.gym_id, body())}, 201)


@bp.put("/<int:plan_id>")
@auth.require_gym
def update_plan(plan_id):
    return ok({"plan": plans.update_plan(current_rt(), get_db(), g.gym_id, plan_id, body())})


@bp.delete("/<int:plan_id>")
@auth.require_gym
def delete_plan(plan_id):
    """Archives the plan if any member/period uses it, otherwise deletes it."""
    r = plans.delete_plan(current_rt(), get_db(), g.gym_id, plan_id)
    return ok({"result": r["result"], "archived": r["result"] == "archived", "deleted": r["result"] == "deleted",
               "plan": r["plan"]})
