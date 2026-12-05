"""Platform administration (platform_admin only): overview, gym onboarding/suspension, act-as, audit.
These are the only endpoints that take a gym id from the client, and only for admins."""
from __future__ import annotations

from flask import Blueprint, g, request

from .. import audit, auth
from ..app import current_rt, get_db
from ..errors import NotFound, ValidationError
from ..services import gyms
from .util import body, ok, paging

bp = Blueprint("platform_api", __name__, url_prefix="/api/platform")


def _gym_or_404(db, gym_id: int) -> dict:
    row = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    if not row:
        raise NotFound("Gym not found.")
    return row


@bp.get("/overview")
@auth.require_admin
def overview():
    return ok(gyms.platform_overview(current_rt(), get_db()))


@bp.get("/gyms")
@auth.require_admin
def list_gyms():
    return ok(gyms.list_platform_gyms(current_rt(), get_db()))


@bp.post("/gyms")
@auth.require_admin
def create_gym():
    result = gyms.create_gym(current_rt(), get_db(), body())
    return ok({"gym": result["gym"], "owner": result["owner"], "temporary_password": result["temporary_password"],
               "plans": result["plans"]}, 201)


@bp.patch("/gyms/<int:gym_id>")
@auth.require_admin
def patch_gym(gym_id):
    data = body()
    if "status" not in data:
        raise ValidationError({"status": "Status is required ('active' or 'suspended')."})
    return ok({"gym": gyms.set_gym_status(current_rt(), get_db(), gym_id, data.get("status"))})


@bp.post("/gyms/<int:gym_id>/act-as")
@auth.require_admin
def act_as(gym_id):
    rt, db = current_rt(), get_db()
    gym = _gym_or_404(db, gym_id)
    with db.tx():
        auth.set_acting_gym(db, g.sid, gym_id)
        audit.record(db, rt, "platform.act_as_started", entity_type="gym", entity_id=gym_id, gym_id=gym_id,
                     details={"gym": gym["name"]})
    return ok({"acting_gym_id": gym_id, "gym": {"id": gym["id"], "name": gym["name"], "slug": gym["slug"],
                                                "is_demo": bool(gym["is_demo"])}})


@bp.post("/act-as/stop")
@auth.require_admin
def stop_act_as():
    rt, db = current_rt(), get_db()
    prev = g.user["acting_gym_id"]
    with db.tx():
        auth.set_acting_gym(db, g.sid, None)
        audit.record(db, rt, "platform.act_as_stopped", entity_type="gym", entity_id=prev or "", gym_id=prev)
    return ok({"acting_gym_id": None})


@bp.post("/gyms/<int:gym_id>/reset-owner-password")
@auth.require_admin
def reset_owner_password(gym_id):
    return ok(gyms.reset_owner_password(current_rt(), get_db(), gym_id))


@bp.get("/audit")
@auth.require_admin
def platform_audit():
    limit, offset = paging(50, 200)
    raw = request.args.get("gym_id")
    gym_id = None
    if raw not in (None, ""):
        try:
            gym_id = int(raw)
        except ValueError:
            raise ValidationError({"gym_id": "Gym id must be a number."})
    return ok(gyms.list_audit(get_db(), gym_id, limit, offset, request.args.get("action", "")))
