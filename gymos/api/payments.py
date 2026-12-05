"""Payments ledger (gym-scoped): list and void. Recording is under /api/members/<id>/payments."""
from __future__ import annotations

from flask import Blueprint, g, request

from .. import auth
from ..app import current_rt, get_db
from ..services import members as msvc, payments as psvc
from .util import body, ok, paging

bp = Blueprint("payments_api", __name__, url_prefix="/api/payments")


@bp.get("")
@auth.require_gym
def list_payments():
    limit, offset = paging(25, 200)
    return ok(psvc.list_payments(get_db(), g.gym_id, request.args, limit, offset))


@bp.post("/<int:payment_id>/void")
@auth.require_gym
def void_payment(payment_id):
    rt, db = current_rt(), get_db()
    payment = psvc.void_payment(rt, db, g.gym_id, payment_id, body(), actor_user_id=g.user["id"])
    member = msvc.get_member_api(rt, db, g.gym_id, payment["member_id"]) if payment["member_id"] else None
    return ok({"payment": payment, "member": member})
