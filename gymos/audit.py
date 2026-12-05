"""Append-only audit log. Never pass secrets or full phone numbers in `details`;
obviously sensitive keys are redacted defensively anyway."""
from __future__ import annotations

import json
import re

_SENSITIVE = re.compile(r"token|secret|password|passwd|key|authorization|cookie", re.I)


def _scrub(v, depth=0):
    if depth > 4:
        return "…"
    if isinstance(v, dict):
        return {k: ("[redacted]" if _SENSITIVE.search(str(k)) else _scrub(x, depth + 1)) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_scrub(x, depth + 1) for x in v[:50]]
    if isinstance(v, str):
        return v[:300]
    return v


def record(db, rt, action: str, *, entity_type: str = "", entity_id="", details: dict | None = None,
           gym_id: int | None = None, actor: str | None = None) -> None:
    """Write one audit row. Actor/ip/gym default from the Flask request context when present."""
    actor_user_id, label, ip, acting = None, actor or "system", "", 0
    try:
        from flask import g, has_request_context, request
        if has_request_context():
            ip = getattr(g, "client_ip", "") or request.remote_addr or ""
            if getattr(g, "user", None) and actor is None:
                actor_user_id, label = g.user["id"], g.user["email"]
                acting = 1 if g.user["role"] == "platform_admin" and getattr(g, "gym_id", None) else 0
                if gym_id is None:
                    gym_id = getattr(g, "gym_id", None)
            elif getattr(g, "token", None) and actor is None:
                label = "token:" + g.token["name"]
                if gym_id is None:
                    gym_id = getattr(g, "gym_id", None)
    except RuntimeError:
        pass
    db.run(
        "INSERT INTO audit_logs(ts, gym_id, actor_user_id, actor_label, action, entity_type, entity_id, ip, acting_as_admin, details_json)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (rt.clock.now_iso(), gym_id, actor_user_id, label, action, entity_type, str(entity_id), ip, acting,
         json.dumps(_scrub(details or {}), ensure_ascii=False, separators=(",", ":"))))
