"""Members: list/create/get/edit/delete, renew, record payment, CSV export/import (gym-scoped)."""
from __future__ import annotations

from flask import Blueprint, Response, g, request

from .. import auth
from ..app import current_rt, get_db
from ..services import importer, members as msvc, payments as psvc
from .util import body, ok, paging

bp = Blueprint("members_api", __name__, url_prefix="/api/members")


@bp.get("")
@auth.require_gym
def list_members():
    limit, offset = paging(25, 200)
    return ok(msvc.list_members(current_rt(), get_db(), g.gym_id, request.args, limit, offset))


@bp.post("")
@auth.require_gym
def create_member():
    rt, db = current_rt(), get_db()
    member = msvc.register_member(rt, db, g.gym_id, body(), source="dashboard", actor_user_id=g.user["id"])
    msvc.dispatch_soon_safe(rt, db, g.gym_id)                 # after commit; never blocks/fails the request
    return ok({"member": member}, 201)


@bp.get("/export.csv")
@auth.require_gym
def export_csv():
    rt, db = current_rt(), get_db()
    text = importer.export_members_csv(rt, db, g.gym_id, request.args)
    day = rt.clock.today(g.gym["timezone"]).isoformat()
    resp = Response(text, mimetype="text/csv")
    resp.headers["Content-Type"] = "text/csv; charset=utf-8"
    resp.headers["Content-Disposition"] = f'attachment; filename="members-{g.gym["slug"]}-{day}.csv"'
    return resp


@bp.post("/import")
@auth.require_gym
def import_csv():
    data = body()
    dry = data.get("dry_run", True)
    dry = dry if isinstance(dry, bool) else str(dry).lower() in ("1", "true", "yes")
    return ok(importer.run_import(current_rt(), get_db(), g.gym_id, data.get("csv"), dry_run=dry,
                                  actor_user_id=g.user["id"]))


@bp.get("/<int:member_id>")
@auth.require_gym
def get_member(member_id):
    return ok(msvc.member_detail(current_rt(), get_db(), g.gym_id, member_id))


@bp.put("/<int:member_id>")
@auth.require_gym
def edit_member(member_id):
    return ok({"member": msvc.update_member(current_rt(), get_db(), g.gym_id, member_id, body())})


@bp.delete("/<int:member_id>")
@auth.require_gym
def delete_member(member_id):
    data = request.get_json(silent=True)
    confirm = data.get("confirm") if isinstance(data, dict) else None
    msvc.delete_member(current_rt(), get_db(), g.gym_id, member_id, confirm)
    return ok({"ok": True, "deleted": True})


@bp.post("/<int:member_id>/renew")
@auth.require_gym
def renew_member(member_id):
    rt, db = current_rt(), get_db()
    result = msvc.renew_member(rt, db, g.gym_id, member_id, body(), actor_user_id=g.user["id"])
    msvc.dispatch_soon_safe(rt, db, g.gym_id)
    return ok(result)


@bp.post("/<int:member_id>/payments")
@auth.require_gym
def add_payment(member_id):
    rt, db = current_rt(), get_db()
    payment = psvc.record_payment(rt, db, g.gym_id, member_id, body(), actor_user_id=g.user["id"])
    return ok({"payment": payment, "member": msvc.get_member_api(rt, db, g.gym_id, member_id)}, 201)
