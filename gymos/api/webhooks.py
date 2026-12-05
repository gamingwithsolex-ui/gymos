"""Meta WhatsApp webhooks, one callback URL per gym: /webhooks/whatsapp/<gym-slug>.
GET = verification handshake (per-gym verify token). POST = delivery statuses / inbound messages, HMAC-verified with the
gym's own app secret. Everything it does is scoped to that one gym."""
from __future__ import annotations

import hmac
import json
import logging
import re

from flask import Blueprint, Response, request

from ..app import current_rt, get_db
from ..errors import Forbidden, NotFound
from ..services import integrations, messages
from ..whatsapp.client import verify_signature
from ..whatsapp.webhook import is_opt_out, parse_events
from .util import ok

bp = Blueprint("webhooks_api", __name__, url_prefix="/webhooks")
log = logging.getLogger("gymos.webhooks")


def _gym(db, slug: str) -> dict:
    gym = db.one("SELECT id, status FROM gyms WHERE slug=?", (slug,))
    if not gym or gym["status"] != "active":
        raise NotFound("Not found.")
    return gym


@bp.get("/whatsapp/<slug>")
def verify(slug):
    rt, db = current_rt(), get_db()
    gym = _gym(db, slug)
    expected = integrations.get_secret(rt, db, gym["id"], "whatsapp_verify_token") or ""
    token = request.args.get("hub.verify_token", "")
    challenge = request.args.get("hub.challenge", "")
    if (request.args.get("hub.mode") != "subscribe" or not expected
            or not hmac.compare_digest(token.encode(), expected.encode()) or not re.fullmatch(r"[A-Za-z0-9_\-]{1,200}", challenge)):
        raise Forbidden("Webhook verification failed.", code="verification_failed")
    return Response(challenge, mimetype="text/plain")


@bp.post("/whatsapp/<slug>")
def receive(slug):
    rt, db = current_rt(), get_db()
    gym = _gym(db, slug)
    gid = gym["id"]
    secret = integrations.get_secret(rt, db, gid, "whatsapp_app_secret") or ""
    raw = request.get_data()                       # exact bytes Meta signed
    if not verify_signature(secret, raw, request.headers.get("X-Hub-Signature-256", "")):
        raise Forbidden("Invalid webhook signature.", code="bad_signature")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return ok({"status": "ignored", "reason": "not_json"})
    statuses, inbound = parse_events(payload)
    updated = sum(1 for s in statuses if messages.apply_status_update(rt, db, gid, s))
    opted = 0
    for m in inbound:
        if is_opt_out(m["text"]):
            opted += messages.apply_opt_out(rt, db, gid, m["from_phone"])
    return ok({"status": "ok", "statuses": updated, "opt_outs": opted})
