"""Authentication, sessions, CSRF and the authorization decorators.

TENANT RULE: the gym a request operates on (`g.gym_id`) is derived ONLY from the
authenticated session (gym owner -> their own gym; platform admin -> the gym they are
explicitly 'acting as'). It is never read from the URL, query string or request body.
"""
from __future__ import annotations

import base64
import re
import hashlib
import hmac
import secrets
from datetime import timedelta
from functools import wraps

from flask import current_app, g, request

from .clock import parse_utc_iso, utc_iso
from .errors import ApiError, Forbidden, Unauthorized, ValidationError

COOKIE = "gymos_session"
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 15, 8, 1      # tests lower SCRYPT_N for speed
MAX_FAILED, LOCK_MINUTES = 5, 15
GENERIC_LOGIN_ERROR = "Invalid email or password, or the account is temporarily locked."
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_COMMON = {"password", "password1", "1234567890", "qwertyuiop", "letmein123", "gymos12345", "admin12345"}
# Weak "stems": a password is rejected when, after removing trailing digits/symbols, it is one of these (so password123 / Welcome@2026 fail).
_COMMON_STEMS = {"password", "passw0rd", "p@ssword", "pass", "qwerty", "qwertyuiop", "letmein", "welcome", "admin", "administrator", "gymos",
                 "gym", "gymowner", "iloveyou", "monkey", "dragon", "football", "cricket", "india", "abc", "abcd", "abcdef", "changeme",
                 "secret", "login", "master", "superman", "sunshine", "trustno", "fitness", "workout", "member"}


# ---------------- passwords ----------------
def hash_password(password: str, n: int | None = None) -> str:
    n = n or SCRYPT_N
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=SCRYPT_R, p=SCRYPT_P, maxmem=256 * 1024 * 1024, dklen=32)
    return "scrypt$%d$%d$%d$%s$%s" % (n, SCRYPT_R, SCRYPT_P, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, dk = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                              maxmem=256 * 1024 * 1024, dklen=32)
        return hmac.compare_digest(calc, base64.b64decode(dk))
    except Exception:
        return False


def check_password_policy(password, email: str = "") -> None:
    if not isinstance(password, str):
        raise ValidationError({"password": "Password is required."})
    errs = []
    if len(password) < 10:
        errs.append("at least 10 characters")
    if len(password) > 200:
        errs.append("at most 200 characters")
    if password.isdigit() or password.isalpha():
        errs.append("a mix of letters and numbers")
    stem = re.sub(r"[\d\W_]+$", "", password.lower())
    if password.lower() in _COMMON or stem in _COMMON_STEMS or (email and password.lower() == email.lower()):
        errs.append("to not be a common or guessable password")
    if errs:
        raise ValidationError({"password": "Password needs " + ", ".join(errs) + "."})


_DUMMY = None


def _dummy_hash() -> str:
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password("not-a-real-password")
    return _DUMMY


# ---------------- login / sessions ----------------
def _sha(s: str) -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def authenticate(rt, db, email, password) -> dict:
    if not isinstance(email, str) or not isinstance(password, str) or not email or not password or len(password) > 500:
        raise Unauthorized(GENERIC_LOGIN_ERROR)
    user = db.one("SELECT * FROM users WHERE email = ?", (email.strip(),))
    now = rt.clock.now()
    if not user:
        verify_password(password, _dummy_hash())          # equalise timing
        raise Unauthorized(GENERIC_LOGIN_ERROR)
    locked = user["locked_until"] and parse_utc_iso(user["locked_until"]) > now
    ok = verify_password(password, user["password_hash"])
    if locked or not ok or not user["is_active"]:
        if not locked and not ok:
            fails = user["failed_logins"] + 1
            until = utc_iso(now + timedelta(minutes=LOCK_MINUTES)) if fails >= MAX_FAILED else None
            db.run("UPDATE users SET failed_logins=?, locked_until=COALESCE(?, locked_until) WHERE id=?",
                   (0 if until else fails, until, user["id"]))
        raise Unauthorized(GENERIC_LOGIN_ERROR)
    if user["gym_id"]:
        gym = db.one("SELECT status FROM gyms WHERE id=?", (user["gym_id"],))
        if not gym or gym["status"] != "active":
            raise Unauthorized(GENERIC_LOGIN_ERROR)
    db.run("UPDATE users SET failed_logins=0, locked_until=NULL, last_login_at=? WHERE id=?", (rt.clock.now_iso(), user["id"]))
    return user


def create_session(rt, db, user_id: int, ip: str = "", ua: str = "") -> tuple[str, str]:
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(24)
    now = rt.clock.now()
    db.run("INSERT INTO sessions(id,user_id,csrf_token,created_at,last_seen_at,expires_at,ip,user_agent) VALUES (?,?,?,?,?,?,?,?)",
           (_sha(token), user_id, csrf, utc_iso(now), utc_iso(now),
            utc_iso(now + timedelta(hours=rt.cfg.session_absolute_hours)), ip[:64], ua[:200]))
    return token, csrf


def load_session(rt, db, token: str) -> dict | None:
    row = db.one("SELECT s.id AS sid, s.csrf_token, s.acting_gym_id, s.created_at, s.last_seen_at, s.expires_at, u.* "
                 "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.id = ?", (_sha(token),))
    if not row:
        return None
    now = rt.clock.now()
    idle = now - parse_utc_iso(row["last_seen_at"])
    if parse_utc_iso(row["expires_at"]) <= now or idle > timedelta(minutes=rt.cfg.session_idle_minutes) or not row["is_active"]:
        db.run("DELETE FROM sessions WHERE id=?", (row["sid"],))
        return None
    if idle > timedelta(seconds=60):
        db.run("UPDATE sessions SET last_seen_at=? WHERE id=?", (utc_iso(now), row["sid"]))
    return row


def destroy_session(db, token: str) -> None:
    db.run("DELETE FROM sessions WHERE id=?", (_sha(token),))


def destroy_user_sessions(db, user_id: int, except_sid: str | None = None) -> None:
    db.run("DELETE FROM sessions WHERE user_id=? AND id IS NOT ?", (user_id, except_sid))


def set_acting_gym(db, sid: str, gym_id: int | None) -> None:
    db.run("UPDATE sessions SET acting_gym_id=? WHERE id=?", (gym_id, sid))


def public_user(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "name": u["name"], "role": u["role"], "gym_id": u["gym_id"],
            "must_change_password": bool(u["must_change_password"])}


# ---------------- request helpers ----------------
def client_ip() -> str:
    cfg = current_app.gymos.cfg
    if cfg.trust_proxy_headers:
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[-1].strip()[:64]       # last hop = the one our own proxy appended
    return (request.remote_addr or "")[:64]


def set_session_cookie(resp, token: str):
    cfg = current_app.gymos.cfg
    resp.set_cookie(COOKIE, token, httponly=True, secure=cfg.cookie_secure, samesite="Lax",
                    max_age=cfg.session_absolute_hours * 3600, path="/")


def clear_session_cookie(resp):
    resp.delete_cookie(COOKIE, path="/")


def _check_origin() -> None:
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in (request.host_url.rstrip("/"), current_app.gymos.cfg.base_url):
        raise Forbidden("Cross-origin request rejected.", code="bad_origin")


def _authenticate_request(roles, need_gym: bool, allow_pw_change: bool):
    from .app import get_db
    rt, db = current_app.gymos, get_db()
    token = request.cookies.get(COOKIE)
    row = load_session(rt, db, token) if token else None
    if not row:
        raise Unauthorized("Please sign in.")
    if request.method in UNSAFE:
        _check_origin()
        sent = request.headers.get("X-CSRF-Token", "")
        if not sent or not hmac.compare_digest(sent, row["csrf_token"]):
            raise Forbidden("Missing or invalid CSRF token. Reload the page and try again.", code="csrf")
    if roles and row["role"] not in roles:
        raise Forbidden("You do not have permission to do that.")
    if row["must_change_password"] and not allow_pw_change:
        raise Forbidden("You must change your password before continuing.", code="password_change_required")
    g.user, g.sid, g.csrf = row, row["sid"], row["csrf_token"]
    g.gym_id, g.gym = None, None
    if row["role"] == "gym_owner":
        g.gym_id = row["gym_id"]
    elif row["acting_gym_id"]:
        g.gym_id = row["acting_gym_id"]
    if g.gym_id:
        g.gym = db.one("SELECT * FROM gyms WHERE id=?", (g.gym_id,))
        if not g.gym or (row["role"] == "gym_owner" and g.gym["status"] != "active"):
            raise Forbidden("This gym account is not active.", code="gym_inactive")
    if need_gym and not g.gym_id:
        raise ApiError("Select a gym to act as first.", code="no_gym_selected", status=409)


def require_user(fn=None, *, allow_pw_change=False):
    """Any signed-in user (gym owner or platform admin)."""
    def deco(f):
        @wraps(f)
        def w(*a, **k):
            _authenticate_request(None, False, allow_pw_change)
            return f(*a, **k)
        return w
    return deco(fn) if fn else deco


def require_gym(fn):
    """Signed-in user with a resolved tenant: g.gym_id / g.gym are set. Platform admins
    must be 'acting as' a gym (409 no_gym_selected otherwise)."""
    @wraps(fn)
    def w(*a, **k):
        _authenticate_request(None, True, False)
        return fn(*a, **k)
    return w


def require_admin(fn):
    """Platform administrator only. g.gym_id may be None."""
    @wraps(fn)
    def w(*a, **k):
        _authenticate_request(("platform_admin",), False, False)
        return fn(*a, **k)
    return w


def require_token(fn):
    """Platform automation token (n8n). `Authorization: Bearer gos_...`. Not cookie based,
    so no CSRF. The token is platform-scoped: endpoints must take the target gym explicitly
    and look it up themselves (never trust it without verifying it exists and is active)."""
    @wraps(fn)
    def w(*a, **k):
        from .app import get_db
        rt, db = current_app.gymos, get_db()
        h = request.headers.get("Authorization", "")
        if not h.startswith("Bearer ") or len(h) < 20:
            raise Unauthorized("Missing automation token.", code="token_required")
        row = db.one("SELECT * FROM api_tokens WHERE token_hash=? AND revoked_at IS NULL", (_sha(h[7:].strip()),))
        if not row:
            raise Unauthorized("Invalid or revoked automation token.", code="token_invalid")
        db.run("UPDATE api_tokens SET last_used_at=? WHERE id=?", (rt.clock.now_iso(), row["id"]))
        g.token, g.user, g.gym_id, g.gym = row, None, None, None
        return fn(*a, **k)
    return w


def new_api_token(rt, db, name: str, created_by: int | None = None) -> str:
    """Create an automation token; the plaintext is returned ONCE and only its hash is stored."""
    token = "gos_" + secrets.token_urlsafe(32)
    db.run("INSERT INTO api_tokens(name, token_hash, token_hint, created_by, created_at) VALUES (?,?,?,?,?)",
           (name[:60], _sha(token), token[-4:], created_by, rt.clock.now_iso()))
    return token


def sha256(s: str) -> str:
    return _sha(s)
