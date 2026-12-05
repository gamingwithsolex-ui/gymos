"""Authentication endpoints."""
from __future__ import annotations

from flask import Blueprint, g, request

from .. import audit, auth
from ..app import current_rt, get_db
from ..errors import Forbidden, NotFound, Unauthorized, ValidationError
from ..errors import RateLimited
from .util import body, ok

bp = Blueprint("auth_api", __name__, url_prefix="/api/auth")


def _gym_public(gym):
    if not gym:
        return None
    return {"id": gym["id"], "name": gym["name"], "slug": gym["slug"], "owner_name": gym["owner_name"],
            "timezone": gym["timezone"], "is_demo": bool(gym["is_demo"])}


def _session_payload(db, user, csrf, acting_gym_id=None):
    gym_id = user["gym_id"] or acting_gym_id
    gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,)) if gym_id else None
    return {"user": auth.public_user(user), "gym": _gym_public(gym), "csrf_token": csrf,
            "mode": "demo" if gym and gym["is_demo"] else "production",
            "acting_gym_id": acting_gym_id}


@bp.get("/config")
def public_config():
    """Public bootstrap info for the login screen (no secrets)."""
    rt = current_rt()
    return ok({"demo_login": bool(rt.cfg.enable_demo and rt.cfg.demo_public_login), "version": __import__("gymos").__version__,
               "env": rt.cfg.env})


@bp.post("/login")
def login():
    rt, db = current_rt(), get_db()
    from flask import current_app
    data = body()
    email = data.get("email", "")
    allowed, retry = current_app.limiter.hit(f"login:{g.client_ip}", rt.cfg.login_rate_per_min)
    if allowed and isinstance(email, str):
        allowed, retry = current_app.limiter.hit(f"loginid:{email.strip().lower()}", rt.cfg.login_rate_per_min)
    if not allowed:
        raise RateLimited(retry)
    user = auth.authenticate(rt, db, email, data.get("password", ""))
    token, csrf = auth.create_session(rt, db, user["id"], g.client_ip, request.headers.get("User-Agent", ""))
    audit.record(db, rt, "auth.login", entity_type="user", entity_id=user["id"], gym_id=user["gym_id"], actor=user["email"])
    resp, status = ok(_session_payload(db, user, csrf))
    auth.set_session_cookie(resp, token)
    return resp, status


@bp.post("/demo-login")
def demo_login():
    """One-click demo sign-in, only when explicitly enabled (GYMOS_DEMO_PUBLIC_LOGIN=true).
    Signs in as the demo gym's owner, which can only ever see demo data."""
    rt, db = current_rt(), get_db()
    if not (rt.cfg.enable_demo and rt.cfg.demo_public_login):
        raise NotFound("Not found.")
    user = db.one("SELECT u.* FROM users u JOIN gyms g ON g.id=u.gym_id WHERE g.is_demo=1 AND u.role='gym_owner' AND u.is_active=1 ORDER BY u.id LIMIT 1")
    if not user:
        raise NotFound("The demo gym has not been created yet.")
    token, csrf = auth.create_session(rt, db, user["id"], g.client_ip, request.headers.get("User-Agent", ""))
    resp, status = ok(_session_payload(db, user, csrf))
    auth.set_session_cookie(resp, token)
    return resp, status


@bp.post("/logout")
@auth.require_user(allow_pw_change=True)
def logout():
    rt, db = current_rt(), get_db()
    audit.record(db, rt, "auth.logout", entity_type="user", entity_id=g.user["id"])
    auth.destroy_session(db, request.cookies.get(auth.COOKIE, ""))
    resp, status = ok({"ok": True})
    auth.clear_session_cookie(resp)
    return resp, status


@bp.get("/me")
def me():
    """Returns 200 with the session, or 401. Also the place the SPA picks up its CSRF token."""
    rt, db = current_rt(), get_db()
    token = request.cookies.get(auth.COOKIE)
    row = auth.load_session(rt, db, token) if token else None
    if not row:
        raise Unauthorized("Please sign in.")
    return ok(_session_payload(db, row, row["csrf_token"], row["acting_gym_id"]))


@bp.post("/change-password")
@auth.require_user(allow_pw_change=True)
def change_password():
    rt, db = current_rt(), get_db()
    data = body()
    cur, new = data.get("current_password", ""), data.get("new_password", "")
    row = db.one("SELECT * FROM users WHERE id=?", (g.user["id"],))
    if not isinstance(cur, str) or not auth.verify_password(cur, row["password_hash"]):
        raise ValidationError({"current_password": "Current password is incorrect."})
    auth.check_password_policy(new, row["email"])
    if new == cur:
        raise ValidationError({"new_password": "Choose a password different from the current one."})
    with db.tx():
        db.run("UPDATE users SET password_hash=?, must_change_password=0, updated_at=? WHERE id=?",
               (auth.hash_password(new), rt.clock.now_iso(), row["id"]))
        auth.destroy_user_sessions(db, row["id"], except_sid=g.sid)     # sign out every other device
        audit.record(db, rt, "auth.password_changed", entity_type="user", entity_id=row["id"])
    return ok({"ok": True})
