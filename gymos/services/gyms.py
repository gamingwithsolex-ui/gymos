"""Gym profile + logo, onboarding of new paying gyms, and the platform-admin views.

Tenant rule: everything here takes an explicit gym_id and filters on it. The only functions that
look across gyms (`platform_*`, `list_audit(gym_id=None)`) are called solely from admin-only
endpoints or the CLI."""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import timedelta

from .. import audit, auth
from ..clock import get_tz, utc_iso
from ..config import random_password
from ..errors import Conflict, NotFound, ValidationError
from ..validation import Fields, normalize_name, opt_text, req_phone, req_text, to_rupees, valid_email

LOGO_MAX_BYTES = 512 * 1024
LOGO_TYPES = ("image/png", "image/jpeg", "image/webp")

DEFAULT_PLANS = (
    ("Monthly", "month", 1, 1000, "One month of unlimited gym access."),
    ("Quarterly", "month", 3, 2700, "Three months of unlimited gym access."),
    ("Half-Yearly", "month", 6, 5000, "Six months of unlimited gym access."),
    ("Annual", "month", 12, 9000, "Twelve months of unlimited gym access."),
)


# ---------------------------------------------------------------- shapes
def gym_to_api(row: dict, has_logo: bool) -> dict:
    return {"id": row["id"], "name": row["name"], "slug": row["slug"], "owner_name": row["owner_name"],
            "owner_phone": row["owner_phone"], "contact_phone": row["contact_phone"],
            "contact_email": row["contact_email"], "address": row["address"], "timezone": row["timezone"],
            "member_prefix": row["member_prefix"], "is_demo": bool(row["is_demo"]), "has_logo": has_logo}


def _has_logo(db, gym_id: int) -> bool:
    return bool(db.scalar("SELECT 1 FROM gym_logos WHERE gym_id=?", (gym_id,)))


def get_gym(db, gym_id: int) -> dict:
    row = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    if not row:
        raise NotFound("Gym not found.")
    return gym_to_api(row, _has_logo(db, gym_id))


# ---------------------------------------------------------------- profile
def update_gym(rt, db, gym_id: int, data: dict) -> dict:
    with db.tx():
        row = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
        if not row:
            raise NotFound("Gym not found.")
        f = Fields()
        name = req_text(f, data, "name", "Gym name", min_len=2, max_len=80) if "name" in data else row["name"]
        owner = req_text(f, data, "owner_name", "Owner name", min_len=2, max_len=80) if "owner_name" in data else row["owner_name"]
        owner_phone = req_phone(f, data, "owner_phone", "Owner WhatsApp number") if "owner_phone" in data else row["owner_phone"]
        contact_phone = row["contact_phone"]
        if "contact_phone" in data:
            contact_phone = req_phone(f, data, "contact_phone", "Contact number", required=False)
        email = row["contact_email"]
        if "contact_email" in data:
            email = opt_text(f, data, "contact_email", "Contact email", max_len=120)
            if email and not valid_email(email):
                f.add("contact_email", "Enter a valid email address.")
        address = opt_text(f, data, "address", "Address", max_len=300, multiline=True) if "address" in data else row["address"]
        f.check()
        now = rt.clock.now_iso()
        db.run("UPDATE gyms SET name=?, owner_name=?, owner_phone=?, contact_phone=?, contact_email=?, address=?, updated_at=?"
               " WHERE id=?", (name, owner, owner_phone, contact_phone, email, address, now, gym_id))
        changed = [k for k, a, b in (("name", row["name"], name), ("owner_name", row["owner_name"], owner),
                                     ("owner_phone", row["owner_phone"], owner_phone),
                                     ("contact_phone", row["contact_phone"], contact_phone),
                                     ("contact_email", row["contact_email"], email), ("address", row["address"], address))
                   if a != b]
        audit.record(db, rt, "gym.updated", entity_type="gym", entity_id=gym_id, gym_id=gym_id, details={"changed": changed})
    return get_gym(db, gym_id)


# ---------------------------------------------------------------- logo
def sniff_image(data: bytes) -> str | None:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def set_logo(rt, db, gym_id: int, data: dict) -> dict:
    f = Fields()
    ctype = data.get("content_type")
    raw = data.get("data_base64")
    if ctype not in LOGO_TYPES:
        f.add("content_type", "Logo must be a PNG, JPEG or WebP image.")
    blob = b""
    if not isinstance(raw, str) or not raw.strip():
        f.add("data_base64", "Image data is required.")
    else:
        b64 = raw.strip()
        if b64.startswith("data:") and "," in b64:         # tolerate a data: URL from FileReader
            b64 = b64.split(",", 1)[1]
        if len(b64) > (LOGO_MAX_BYTES * 4) // 3 + 8:
            f.add("data_base64", "Logo must be 512 KB or smaller.")
        else:
            try:
                blob = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                f.add("data_base64", "Image data is not valid base64.")
    f.check()
    if len(blob) > LOGO_MAX_BYTES:
        raise ValidationError({"data_base64": "Logo must be 512 KB or smaller."})
    if not blob:
        raise ValidationError({"data_base64": "Image data is empty."})
    detected = sniff_image(blob)
    if detected is None:
        raise ValidationError({"data_base64": "That file is not a valid PNG, JPEG or WebP image."})
    if detected != ctype:
        raise ValidationError({"content_type": f"The file is a {detected.split('/')[1].upper()} image, not {ctype}."})
    with db.tx():
        db.run("INSERT INTO gym_logos(gym_id, content_type, data, updated_at) VALUES (?,?,?,?)"
               " ON CONFLICT(gym_id) DO UPDATE SET content_type=excluded.content_type, data=excluded.data,"
               " updated_at=excluded.updated_at", (gym_id, detected, blob, rt.clock.now_iso()))
        audit.record(db, rt, "gym.logo_updated", entity_type="gym", entity_id=gym_id, gym_id=gym_id,
                     details={"bytes": len(blob), "type": detected})
    return get_gym(db, gym_id)


def get_logo(db, gym_id: int) -> tuple[str, bytes]:
    row = db.one("SELECT content_type, data FROM gym_logos WHERE gym_id=?", (gym_id,))
    if not row:
        raise NotFound("No logo uploaded.")
    return row["content_type"], bytes(row["data"])


def delete_logo(rt, db, gym_id: int) -> dict:
    with db.tx():
        n = db.run("DELETE FROM gym_logos WHERE gym_id=?", (gym_id,)).rowcount
        if n:
            audit.record(db, rt, "gym.logo_removed", entity_type="gym", entity_id=gym_id, gym_id=gym_id)
    return get_gym(db, gym_id)


# ---------------------------------------------------------------- onboarding
def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    if len(s) < 3:
        s = (s + "-gym") if s else "gym"
    return s


def default_prefix(name: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", name)
    p = "".join(w[0] for w in words).upper()[:4]
    if len(p) < 2:
        p = re.sub(r"[^A-Z0-9]", "", name.upper())[:4]
    return p if len(p) >= 2 else "GYM"


def temp_password() -> str:
    """Random 14-char password that always satisfies the password policy (letters AND digits)."""
    while True:
        pw = random_password(14)
        if any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw):
            return pw


def create_gym(rt, db, data: dict, *, actor: str | None = None) -> dict:
    """Onboard a paying gym: gym row, owner login (temporary password, must change on first login),
    the four default plans and notification defaults. Returns {gym, owner, temporary_password, plans}."""
    f = Fields()
    name = req_text(f, data, "name", "Gym name", min_len=2, max_len=80)
    owner_name = req_text(f, data, "owner_name", "Owner name", min_len=2, max_len=80)
    owner_phone = req_phone(f, data, "owner_phone", "Owner WhatsApp number")
    owner_email = req_text(f, data, "owner_email", "Owner email", max_len=120)
    if owner_email and not valid_email(owner_email):
        f.add("owner_email", "Enter a valid email address.")
    contact_phone = req_phone(f, data, "contact_phone", "Contact number", required=False)
    contact_email = opt_text(f, data, "contact_email", "Contact email", max_len=120)
    if contact_email and not valid_email(contact_email):
        f.add("contact_email", "Enter a valid email address.")
    address = opt_text(f, data, "address", "Address", max_len=300, multiline=True)
    slug = opt_text(f, data, "slug", "Slug", max_len=40).lower()
    if slug and not re.fullmatch(r"[a-z0-9-]{3,40}", slug):
        f.add("slug", "Use 3-40 lowercase letters, digits or hyphens.")
    prefix = opt_text(f, data, "member_prefix", "Member prefix", max_len=6).upper()
    if prefix and not re.fullmatch(r"[A-Z0-9]{2,6}", prefix):
        f.add("member_prefix", "Use 2-6 letters or digits.")
    tz = opt_text(f, data, "timezone", "Timezone", max_len=40) or "Asia/Kolkata"
    try:
        get_tz(tz)
    except ValueError:
        f.add("timezone", "Unknown timezone.")
    f.check()

    now = rt.clock.now_iso()
    with db.tx():
        if db.scalar("SELECT 1 FROM users WHERE email=?", (owner_email,)):
            raise Conflict("A user with this email already exists.", code="email_taken",
                           fields={"owner_email": "This email is already in use."})
        if slug:
            if db.scalar("SELECT 1 FROM gyms WHERE slug=?", (slug,)):
                raise Conflict("That slug is already taken.", code="slug_taken", fields={"slug": "This slug is already taken."})
        else:
            base = slugify(name)
            slug, n = base, 1
            while db.scalar("SELECT 1 FROM gyms WHERE slug=?", (slug,)):
                n += 1
                suffix = f"-{n}"
                slug = base[:40 - len(suffix)] + suffix
        prefix = prefix or default_prefix(name)
        gid = db.insert(
            "INSERT INTO gyms(slug, name, owner_name, owner_phone, contact_phone, contact_email, address, member_prefix,"
            " timezone, is_demo, status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,0,'active',?,?)",
            (slug, name, owner_name, owner_phone, contact_phone, contact_email, address, prefix, tz, now, now))
        password = temp_password()
        uid = db.insert(
            "INSERT INTO users(gym_id, email, name, password_hash, role, must_change_password, created_at, updated_at)"
            " VALUES (?,?,?,?,'gym_owner',1,?,?)", (gid, owner_email, owner_name, auth.hash_password(password), now, now))
        plans = []
        for pname, unit, count, price, desc in DEFAULT_PLANS:
            pid = db.insert(
                "INSERT INTO plans(gym_id, name, name_key, duration_unit, duration_count, price_paise, description,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (gid, pname, normalize_name(pname), unit, count, price * 100, desc, now, now))
            plans.append({"id": pid, "name": pname, "duration_unit": unit, "duration_count": count, "price": price})
        try:
            from . import settings
        except ImportError:          # automation module not installed yet
            settings = None
        if settings is not None:
            settings.init_gym_defaults(rt, db, gid)
        audit.record(db, rt, "gym.created", entity_type="gym", entity_id=gid, gym_id=gid, actor=actor,
                     details={"name": name, "slug": slug, "owner_email": owner_email})
    return {"gym": platform_gym(rt, db, gid), "owner": {"id": uid, "email": owner_email, "name": owner_name},
            "temporary_password": password, "plans": plans}


# ---------------------------------------------------------------- platform admin views
def _owner(db, gym_id: int) -> dict | None:
    return db.one("SELECT id, email, name, is_active, last_login_at, must_change_password FROM users"
                  " WHERE gym_id=? AND role='gym_owner' ORDER BY id LIMIT 1", (gym_id,))


def _whatsapp_state(rt, gym: dict, s: dict | None, has_token: bool) -> dict:
    """Honest WhatsApp state: 'connected' only with evidence (a successful validation)."""
    ok = None if not s else s["wa_last_check_ok"]
    configured = bool(s and s["wa_phone_number_id"] and has_token)
    if gym["is_demo"]:
        state = "demo"
    elif rt.cfg.whatsapp_mode == "disabled":
        state = "disabled"
    elif rt.cfg.whatsapp_mode == "mock":
        state = "mock"
    elif not configured:
        state = "disconnected"
    elif ok == 1:
        state = "connected"
    elif ok == 0:
        state = "misconfigured"
    else:
        state = "pending"
    return {"state": state, "configured": configured, "last_check_at": s["wa_last_check_at"] if s else None,
            "last_check_ok": None if ok is None else bool(ok)}


def platform_gym(rt, db, gym_id: int) -> dict:
    gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    if not gym:
        raise NotFound("Gym not found.")
    today = rt.clock.today(gym["timezone"]).isoformat()
    owner = _owner(db, gym_id)
    s = db.one("SELECT * FROM gym_settings WHERE gym_id=?", (gym_id,))
    has_token = bool(db.scalar("SELECT 1 FROM gym_secrets WHERE gym_id=? AND name='whatsapp_access_token'", (gym_id,)))
    counts = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(expiry_date>=?),0) AS a FROM members WHERE gym_id=?", (today, gym_id))
    out = gym_to_api(gym, _has_logo(db, gym_id))
    out.update({
        "status": gym["status"], "created_at": gym["created_at"],
        "owner": {"id": owner["id"], "email": owner["email"], "name": owner["name"], "last_login_at": owner["last_login_at"],
                  "must_change_password": bool(owner["must_change_password"])} if owner else None,
        "member_count": int(counts["n"]), "active_members": int(counts["a"]),
        "last_activity": db.scalar("SELECT MAX(ts) FROM audit_logs WHERE gym_id=?", (gym_id,)),
        "whatsapp": _whatsapp_state(rt, gym, s, has_token),
    })
    return out


def list_platform_gyms(rt, db) -> dict:
    ids = [r["id"] for r in db.all("SELECT id FROM gyms ORDER BY is_demo, name COLLATE NOCASE, id")]
    items = [platform_gym(rt, db, i) for i in ids]
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


def platform_overview(rt, db) -> dict:
    g = db.one("SELECT COUNT(*) AS total, COALESCE(SUM(status='active'),0) AS active, COALESCE(SUM(status='suspended'),0) AS suspended,"
               " COALESCE(SUM(is_demo),0) AS demo FROM gyms")
    now = rt.clock.now()
    since = utc_iso(now - timedelta(hours=24))
    month_start = now.strftime("%Y-%m-01")
    msgs = db.one("SELECT COUNT(*) AS n, COALESCE(SUM(status IN ('failed','dead')),0) AS bad FROM messages WHERE created_at>=?", (since,))
    recent = db.all("SELECT id FROM gyms ORDER BY created_at DESC, id DESC LIMIT 5")
    return {
        "gyms": {"total": g["total"], "active": g["active"], "suspended": g["suspended"], "demo": g["demo"]},
        "members_total": db.scalar("SELECT COUNT(*) FROM members m JOIN gyms g ON g.id=m.gym_id WHERE g.is_demo=0"),
        "collected_month": to_rupees(db.scalar(
            "SELECT COALESCE(SUM(p.amount_paise),0) FROM payments p JOIN gyms g ON g.id=p.gym_id"
            " WHERE g.is_demo=0 AND p.voided_at IS NULL AND p.paid_on>=?", (month_start,))),
        "messages_24h": msgs["n"], "failed_messages_24h": msgs["bad"],
        "open_events": db.scalar("SELECT COUNT(*) FROM platform_events WHERE acknowledged_at IS NULL"),
        "whatsapp_mode": rt.cfg.whatsapp_mode,
        "recent_gyms": [platform_gym(rt, db, r["id"]) for r in recent],
    }


def set_gym_status(rt, db, gym_id: int, status) -> dict:
    if status not in ("active", "suspended"):
        raise ValidationError({"status": "Use 'active' or 'suspended'."})
    with db.tx():
        gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
        if not gym:
            raise NotFound("Gym not found.")
        if gym["status"] != status:
            db.run("UPDATE gyms SET status=?, updated_at=? WHERE id=?", (status, rt.clock.now_iso(), gym_id))
            if status == "suspended":      # lock everybody out immediately
                db.run("DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE gym_id=?)", (gym_id,))
                db.run("UPDATE sessions SET acting_gym_id=NULL WHERE acting_gym_id=?", (gym_id,))
            audit.record(db, rt, "gym.suspended" if status == "suspended" else "gym.activated",
                         entity_type="gym", entity_id=gym_id, gym_id=gym_id, details={"from": gym["status"], "to": status})
    return platform_gym(rt, db, gym_id)


def reset_owner_password(rt, db, gym_id: int) -> dict:
    with db.tx():
        gym = db.one("SELECT id FROM gyms WHERE id=?", (gym_id,))
        owner = _owner(db, gym_id) if gym else None
        if not gym or not owner:
            raise NotFound("Gym or owner not found.")
        password = temp_password()
        db.run("UPDATE users SET password_hash=?, must_change_password=1, failed_logins=0, locked_until=NULL, updated_at=? WHERE id=?",
               (auth.hash_password(password), rt.clock.now_iso(), owner["id"]))
        auth.destroy_user_sessions(db, owner["id"])
        audit.record(db, rt, "gym.owner_password_reset", entity_type="user", entity_id=owner["id"], gym_id=gym_id,
                     details={"owner_email": owner["email"]})
    return {"temporary_password": password, "owner": {"id": owner["id"], "email": owner["email"]}}


# ---------------------------------------------------------------- audit listing
def list_audit(db, gym_id: int | None, limit: int, offset: int, action: str = "") -> dict:
    """gym_id=None lists every gym (platform admin only)."""
    conds, params = [], []
    if gym_id is not None:
        conds.append("a.gym_id=?")
        params.append(gym_id)
    action = (action or "").strip()[:60]
    if action:
        conds.append("(a.action=? OR a.action LIKE ? ESCAPE '\\')")
        params += [action, action.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_").rstrip(".") + ".%"]
    where = ("WHERE " + " AND ".join(conds)) if conds else ""
    total = db.scalar(f"SELECT COUNT(*) FROM audit_logs a {where}", params)
    rows = db.all(f"SELECT a.*, g.name AS gym_name FROM audit_logs a LEFT JOIN gyms g ON g.id=a.gym_id {where}"
                  " ORDER BY a.ts DESC, a.id DESC LIMIT ? OFFSET ?", params + [limit, offset])
    items = []
    for r in rows:
        try:
            details = json.loads(r["details_json"] or "{}")
        except ValueError:
            details = {}
        items.append({"id": r["id"], "ts": r["ts"], "gym_id": r["gym_id"], "gym_name": r["gym_name"],
                      "actor": r["actor_label"], "action": r["action"], "entity_type": r["entity_type"],
                      "entity_id": r["entity_id"], "acting_as_admin": bool(r["acting_as_admin"]), "details": details})
    return {"items": items, "total": total, "limit": limit, "offset": offset}
