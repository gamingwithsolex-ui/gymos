"""Per-gym integration settings and honest status cards.

A card is 'connected' ONLY with evidence: WhatsApp = a recorded successful validate call through rt.http;
Sheets = n8n reported a sync; form = a valid submission/ping arrived; n8n = a successful webhook ping or a scheduled
run received. Secrets are Fernet-encrypted in gym_secrets and write-only: only a hint ever leaves the server."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import secrets
import sqlite3
from datetime import timedelta
from urllib.parse import urlparse

from .. import audit
from ..clock import parse_utc_iso
from ..crypto import hint as secret_hint
from ..errors import Conflict, NotFound, ValidationError
from ..validation import Fields
from ..whatsapp import WhatsAppClient, WhatsAppError
from . import members as msvc, settings

SECRET_NAMES = ("whatsapp_access_token", "whatsapp_app_secret", "whatsapp_verify_token", "n8n_signing_secret")
STALE_AFTER = timedelta(hours=24)
TEMPLATE_STATUS_MAP = {"APPROVED": "approved", "PENDING": "pending", "IN_APPEAL": "pending", "REJECTED": "rejected",
                       "PAUSED": "paused", "DISABLED": "paused", "PENDING_DELETION": "missing", "DELETED": "missing"}


# ------------------------------------------------------------------ secrets
def set_secret(rt, db, gym_id: int, name: str, value: str) -> None:
    assert name in SECRET_NAMES
    db.run("INSERT INTO gym_secrets(gym_id, name, value_enc, hint, updated_at) VALUES (?,?,?,?,?)"
           " ON CONFLICT(gym_id, name) DO UPDATE SET value_enc=excluded.value_enc, hint=excluded.hint, updated_at=excluded.updated_at",
           (gym_id, name, rt.box.encrypt(value), secret_hint(value), rt.clock.now_iso()))


def get_secret(rt, db, gym_id: int, name: str) -> str | None:
    row = db.one("SELECT value_enc FROM gym_secrets WHERE gym_id=? AND name=?", (gym_id, name))
    return rt.box.decrypt(row["value_enc"]) if row else None


def _secret_hints(db, gym_id: int) -> dict:
    return {r["name"]: r["hint"] for r in db.all("SELECT name, hint FROM gym_secrets WHERE gym_id=?", (gym_id,))}


def _settings_row(rt, db, gym_id: int) -> dict:
    settings._ensure_row(rt, db, gym_id)
    return db.one("SELECT * FROM gym_settings WHERE gym_id=?", (gym_id,))


def whatsapp_config(rt, db, gym_id: int) -> dict:
    """Decrypted live credentials for the dispatcher/validator. Never serialise this dict."""
    s = db.one("SELECT wa_phone_number_id, wa_waba_id FROM gym_settings WHERE gym_id=?", (gym_id,)) or {}
    pnid = s.get("wa_phone_number_id", "") or ""
    token = get_secret(rt, db, gym_id, "whatsapp_access_token")
    cfg = {"phone_number_id": pnid, "waba_id": s.get("wa_waba_id", "") or "", "access_token": token or "",
           "app_secret": get_secret(rt, db, gym_id, "whatsapp_app_secret") or "", "ok": False, "problem": ""}
    if not pnid:
        cfg["problem"] = "WhatsApp is not connected: the Phone Number ID is missing (Settings > Integrations > WhatsApp)."
    elif not token:
        has_row = db.scalar("SELECT 1 FROM gym_secrets WHERE gym_id=? AND name='whatsapp_access_token'", (gym_id,))
        cfg["problem"] = ("The stored WhatsApp access token cannot be decrypted (encryption key changed); enter it again."
                          if has_row else "WhatsApp is not connected: the access token is missing (Settings > Integrations > WhatsApp).")
    else:
        cfg["ok"] = True
    return cfg


# ------------------------------------------------------------------ validation helpers
def _digits(f: Fields, data: dict, key: str, label: str, lo=5, hi=25) -> str | None:
    if key not in data or data[key] in (None, ""):
        return None
    v = str(data[key]).strip()
    if not re.fullmatch(r"\d+", v) or not (lo <= len(v) <= hi):
        f.add(key, f"{label} must be numbers only ({lo}-{hi} digits).")
        return None
    return v


def _secret_field(f: Fields, data: dict, key: str, label: str, lo: int, hi: int = 1000) -> str | None:
    v = data.get(key)
    if v in (None, ""):
        return None
    if not isinstance(v, str) or re.search(r"\s", v) or not (lo <= len(v) <= hi):
        f.add(key, f"{label} looks invalid (no spaces, {lo}-{hi} characters).")
        return None
    return v


def check_public_url(rt, url: str, field: str = "webhook_url") -> str:
    """https (http only when allow_private_webhooks), no credentials, no private/loopback hosts (basic SSRF guard)."""
    try:
        u = urlparse(url.strip())
        host = (u.hostname or "").lower()
        _ = u.port
    except Exception:
        raise ValidationError({field: "Enter a valid URL."})
    allow_private = rt.cfg.allow_private_webhooks
    if u.scheme not in ("https", "http") or not host or (u.scheme == "http" and not allow_private):
        raise ValidationError({field: "Enter a valid https:// URL."})
    if u.username or u.password or len(url) > 500:
        raise ValidationError({field: "The URL must not contain credentials."})
    if not allow_private:
        private = host in ("localhost",) or host.endswith((".local", ".internal", ".localhost"))
        try:
            ip = ipaddress.ip_address(host)
            private = private or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
        except ValueError:
            pass
        if private or "." not in host:
            raise ValidationError({field: "The URL must point to a public host."})
    return url.strip()


# ------------------------------------------------------------------ updates
def update_whatsapp(rt, db, gym_id: int, data: dict) -> dict:
    f = Fields()
    pnid = _digits(f, data, "phone_number_id", "Phone Number ID")
    waba = _digits(f, data, "waba_id", "WhatsApp Business Account ID")
    token = _secret_field(f, data, "access_token", "Access token", 20)
    app_secret = _secret_field(f, data, "app_secret", "App secret", 8, 200)
    verify = _secret_field(f, data, "verify_token", "Verify token", 8, 100)
    f.check()
    with db.tx():
        cur = _settings_row(rt, db, gym_id)
        changed = []
        new_pnid = pnid if pnid is not None else cur["wa_phone_number_id"]
        new_waba = waba if waba is not None else cur["wa_waba_id"]
        try:
            db.run("UPDATE gym_settings SET wa_phone_number_id=?, wa_waba_id=?, updated_at=? WHERE gym_id=?",
                   (new_pnid, new_waba, rt.clock.now_iso(), gym_id))
        except sqlite3.IntegrityError:
            raise Conflict("That Phone Number ID is already connected to another gym.", code="phone_number_in_use")
        if new_pnid != cur["wa_phone_number_id"]:
            changed.append("phone_number_id")
        if new_waba != cur["wa_waba_id"]:
            changed.append("waba_id")
        for name, val in (("whatsapp_access_token", token), ("whatsapp_app_secret", app_secret), ("whatsapp_verify_token", verify)):
            if val:
                set_secret(rt, db, gym_id, name, val)
                changed.append(name.replace("whatsapp_", ""))
        if {"phone_number_id", "access_token"} & set(changed):     # old evidence no longer applies
            db.run("UPDATE gym_settings SET wa_last_check_ok=NULL, wa_last_check_at=NULL, wa_last_check_detail='' WHERE gym_id=?", (gym_id,))
        if changed:
            audit.record(db, rt, "integration.whatsapp_updated", entity_type="integration", entity_id="whatsapp", gym_id=gym_id,
                         details={"changed": changed})
    return whatsapp_card(rt, db, gym_id)


def update_sheets(rt, db, gym_id: int, data: dict) -> dict:
    f = Fields()
    sid = str(data.get("spreadsheet_id", "")).strip()
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", sid)         # accept a pasted URL too
    sid = m.group(1) if m else sid
    if sid and not re.fullmatch(r"[A-Za-z0-9_-]{20,120}", sid):
        f.add("spreadsheet_id", "That does not look like a Google Sheets ID (the long code in the sheet URL).")
    f.check()
    with db.tx():
        cur = _settings_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET sheets_spreadsheet_id=?, sheets_last_check_ok=NULL, sheets_last_check_at=NULL,"
               " sheets_last_check_detail='', updated_at=? WHERE gym_id=?", (sid, rt.clock.now_iso(), gym_id))
        if sid != cur["sheets_spreadsheet_id"]:
            audit.record(db, rt, "integration.sheets_updated", entity_type="integration", entity_id="sheets", gym_id=gym_id,
                         details={"configured": bool(sid)})
    return sheets_card(rt, db, gym_id)


def update_form(rt, db, gym_id: int, data: dict) -> dict:
    url = str(data.get("form_url", "")).strip()
    if url:
        try:
            u = urlparse(url)
            if u.scheme != "https" or not u.hostname or len(url) > 500:
                raise ValueError
        except ValueError:
            raise ValidationError({"form_url": "Enter the https:// link of your Google Form."})
    with db.tx():
        _settings_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET form_url=?, updated_at=? WHERE gym_id=?", (url, rt.clock.now_iso(), gym_id))
        audit.record(db, rt, "integration.form_updated", entity_type="integration", entity_id="form", gym_id=gym_id)
    return form_card(rt, db, gym_id)


def rotate_form_key(rt, db, gym_id: int) -> dict:
    key = "gif_" + secrets.token_urlsafe(30)
    with db.tx():
        _settings_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET form_key_hash=?, form_key_hint=?, form_last_seen_at=NULL, updated_at=? WHERE gym_id=?",
               (hashlib.sha256(key.encode()).hexdigest(), key[-4:], rt.clock.now_iso(), gym_id))
        audit.record(db, rt, "integration.form_key_rotated", entity_type="integration", entity_id="form", gym_id=gym_id)
    return {"key": key, "hint": key[-4:], "form": form_card(rt, db, gym_id)}


def gym_for_form_key(db, key: str) -> int | None:
    if not isinstance(key, str) or not key.startswith("gif_") or len(key) > 200:
        return None
    h = hashlib.sha256(key.encode()).hexdigest()
    row = db.one("SELECT gym_id, form_key_hash FROM gym_settings WHERE form_key_hash=?", (h,))
    if row and secrets.compare_digest(row["form_key_hash"], h):
        return row["gym_id"]
    return None


def touch_form_seen(rt, db, gym_id: int) -> None:
    with db.tx():
        db.run("UPDATE gym_settings SET form_last_seen_at=? WHERE gym_id=?", (rt.clock.now_iso(), gym_id))


def update_n8n(rt, db, gym_id: int, data: dict) -> dict:
    url = str(data.get("webhook_url", "")).strip()
    if url:
        url = check_public_url(rt, url)
    with db.tx():
        _settings_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET n8n_webhook_url=?, updated_at=? WHERE gym_id=?", (url, rt.clock.now_iso(), gym_id))
        audit.record(db, rt, "integration.n8n_updated", entity_type="integration", entity_id="n8n", gym_id=gym_id,
                     details={"configured": bool(url)})
    return n8n_card(rt, db, gym_id)


def record_n8n_seen(rt, db, gym_id: int, detail: str = "Scheduled run received from n8n.") -> None:
    with db.tx():
        db.run("UPDATE gym_settings SET n8n_last_check_at=?, n8n_last_check_ok=1, n8n_last_check_detail=? WHERE gym_id=?",
               (rt.clock.now_iso(), detail, gym_id))


def record_sheets_synced(rt, db, gym_id: int, rows: int) -> None:
    now = rt.clock.now_iso()
    with db.tx():
        _settings_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET sheets_last_sync_at=?, sheets_last_check_at=?, sheets_last_check_ok=1,"
               " sheets_last_check_detail=? WHERE gym_id=?", (now, now, f"n8n synced {rows} rows.", gym_id))


# ------------------------------------------------------------------ cards
def _check(name: str, ok: bool | None, detail: str = "") -> dict:
    return {"name": name, "ok": ok, "detail": detail}


def _stale(rt, ts: str | None) -> bool:
    return bool(ts) and rt.clock.now() - parse_utc_iso(ts) > STALE_AFTER


def whatsapp_card(rt, db, gym_id: int) -> dict:
    gym = msvc.get_gym_row(db, gym_id)
    s = _settings_row(rt, db, gym_id)
    hints = _secret_hints(db, gym_id)
    cfg = whatsapp_config(rt, db, gym_id)
    mode = rt.cfg.whatsapp_mode
    ok = s["wa_last_check_ok"]
    if gym["is_demo"]:
        state, label, detail = "demo", "Demo", "Demo gyms never send real WhatsApp messages; delivery is simulated (mock)."
    elif mode == "disabled":
        state, label, detail = "disconnected", "Disabled", "WhatsApp sending is disabled on this server (GYMOS_WHATSAPP_MODE=disabled)."
    elif mode == "mock":
        state, label, detail = "mock", "Mock mode", "Messages are rendered and logged but NOT sent (server runs in mock mode)."
    elif not cfg["ok"]:
        state, label, detail = "disconnected", "Not connected", cfg["problem"]
    elif ok == 1:
        state, label, detail = "connected", "Connected", s["wa_last_check_detail"] or "Credentials verified with Meta."
    elif ok == 0:
        state, label, detail = "misconfigured", "Needs attention", s["wa_last_check_detail"] or "The last check failed."
    else:
        state, label, detail = "pending", "Not verified yet", "Credentials saved. Run 'Validate' to verify them with Meta."
    checks = [
        _check("Delivery mode", mode == "live" and not gym["is_demo"], "demo (mock)" if gym["is_demo"] else mode),
        _check("Phone Number ID", bool(s["wa_phone_number_id"]), "set" if s["wa_phone_number_id"] else "missing"),
        _check("Access token", "whatsapp_access_token" in hints, "stored (encrypted)" if "whatsapp_access_token" in hints else "missing"),
        _check("Business Account ID", bool(s["wa_waba_id"]), "set" if s["wa_waba_id"] else "missing (needed to read template approval status)"),
        _check("App secret (webhook signature)", "whatsapp_app_secret" in hints, "stored (encrypted)" if "whatsapp_app_secret" in hints else "missing: delivery webhooks will be rejected"),
        _check("Webhook verify token", "whatsapp_verify_token" in hints, "stored (encrypted)" if "whatsapp_verify_token" in hints else "missing"),
        _check("Last validation with Meta", None if ok is None else bool(ok), s["wa_last_check_detail"] or "never validated"),
    ]
    return {"state": state, "label": label, "detail": detail, "last_check_at": s["wa_last_check_at"], "checks": checks,
            "mode": "mock" if gym["is_demo"] else mode,
            "config": {"phone_number_id": s["wa_phone_number_id"], "waba_id": s["wa_waba_id"],
                       "access_token_set": "whatsapp_access_token" in hints, "access_token_hint": hints.get("whatsapp_access_token", ""),
                       "app_secret_set": "whatsapp_app_secret" in hints, "app_secret_hint": hints.get("whatsapp_app_secret", ""),
                       "verify_token_set": "whatsapp_verify_token" in hints, "verify_token_hint": hints.get("whatsapp_verify_token", "")}}


def sheets_card(rt, db, gym_id: int) -> dict:
    s = _settings_row(rt, db, gym_id)
    gym = msvc.get_gym_row(db, gym_id)
    sid, last = s["sheets_spreadsheet_id"], s["sheets_last_sync_at"]
    if gym["is_demo"]:
        state, label, detail = "demo", "Demo", "Sheets sync is not used for the demo gym."
    elif not sid:
        state, label, detail = "disconnected", "Not connected", "Add the Google Sheet ID, then let n8n sync."
    elif not last:
        state, label, detail = "pending", "Waiting for first sync", "Sheet ID saved; no sync has been reported by n8n yet."
    elif _stale(rt, last):
        state, label, detail = "misconfigured", "Sync is stale", f"Last sync reported {last}; n8n should sync every 15 minutes."
    else:
        state, label, detail = "connected", "Connected", f"Last sync reported by n8n at {last}."
    checks = [_check("Spreadsheet ID", bool(sid), "set" if sid else "missing"),
              _check("Sync reported by n8n", bool(last) and not _stale(rt, last), last or "never")]
    return {"state": state, "label": label, "detail": detail, "last_check_at": s["sheets_last_check_at"], "checks": checks,
            "spreadsheet_id": sid, "last_sync_at": last}


def form_card(rt, db, gym_id: int) -> dict:
    s = _settings_row(rt, db, gym_id)
    gym = msvc.get_gym_row(db, gym_id)
    has_key, seen = bool(s["form_key_hash"]), s["form_last_seen_at"]
    if gym["is_demo"]:
        state, label, detail = "demo", "Demo", "Form intake is not used for the demo gym."
    elif not has_key:
        state, label, detail = "disconnected", "No intake key", "Generate an intake key and put it in the Apps Script / n8n workflow."
    elif not seen:
        state, label, detail = "pending", "Waiting for first submission", "Intake key active; no valid submission received yet."
    else:
        state, label, detail = "connected", "Connected", f"Last valid submission received at {seen}."
    return {"state": state, "label": label, "detail": detail, "last_check_at": seen,
            "checks": [_check("Intake key", has_key, ("ends with " + s["form_key_hint"]) if has_key else "not generated"),
                       _check("Submission received", bool(seen), seen or "none yet"),
                       _check("Form link", bool(s["form_url"]), s["form_url"] or "not set (optional)")],
            "form_url": s["form_url"], "key_hint": s["form_key_hint"], "intake_url": rt.cfg.base_url + "/api/intake/form"}


def n8n_card(rt, db, gym_id: int) -> dict:
    s = _settings_row(rt, db, gym_id)
    gym = msvc.get_gym_row(db, gym_id)
    ok, at, url = s["n8n_last_check_ok"], s["n8n_last_check_at"], s["n8n_webhook_url"]
    if gym["is_demo"]:
        state, label, detail = "demo", "Demo", "n8n automation is not used for the demo gym."
    elif ok == 1 and not _stale(rt, at):
        state, label, detail = "connected", "Connected", f"{s['n8n_last_check_detail']} ({at})"
    elif ok == 1:
        state, label, detail = "misconfigured", "No recent activity", f"Last evidence from n8n was {at}; scheduled runs should arrive every 15 minutes."
    elif ok == 0:
        state, label, detail = "misconfigured", "Needs attention", s["n8n_last_check_detail"] or "The last check failed."
    elif url:
        state, label, detail = "pending", "Not verified yet", "Webhook URL saved. Run 'Validate' to ping it."
    else:
        state, label, detail = "disconnected", "Not connected", "No scheduled run received from n8n yet."
    return {"state": state, "label": label, "detail": detail, "last_check_at": at,
            "checks": [_check("Webhook URL", bool(url), url or "not set (optional)"),
                       _check("Evidence from n8n", None if ok is None else bool(ok) and not _stale(rt, at), s["n8n_last_check_detail"] or "none yet")],
            "webhook_url": url}


def templates_card(rt, db, gym_id: int) -> dict:
    gym = msvc.get_gym_row(db, gym_id)
    rows = db.all("SELECT key, meta_name, approval_status, last_checked_at FROM message_templates WHERE gym_id=?", (gym_id,))
    st = {r["approval_status"] for r in rows}
    if gym["is_demo"]:
        state, label, detail = "demo", "Demo", "Templates are rendered locally for the demo gym."
    elif rt.cfg.whatsapp_mode == "mock":
        state, label, detail = "mock", "Mock mode", "Templates are rendered locally; Meta approval is only needed for live sending."
    elif not rows or st <= {"unknown"}:
        state, label, detail = "pending", "Approval not verified", "Submit the templates to Meta, then validate WhatsApp to read their status."
    elif st & {"rejected", "paused", "missing"}:
        state, label, detail = "misconfigured", "Needs attention", "Some templates are rejected, paused or missing at Meta."
    elif st == {"approved"}:
        state, label, detail = "connected", "All approved", "All templates are approved."
    else:
        state, label, detail = "pending", "Awaiting approval", "Some templates are not approved yet."
    return {"state": state, "label": label, "detail": detail,
            "last_check_at": max((r["last_checked_at"] for r in rows if r["last_checked_at"]), default=None),
            "checks": [_check(r["meta_name"], r["approval_status"] == "approved", r["approval_status"]) for r in rows],
            "items": [{"key": r["key"], "meta_name": r["meta_name"], "approval_status": r["approval_status"]} for r in rows]}


def get_status(rt, db, gym_id: int) -> dict:
    settings.ensure_templates(rt, db, gym_id)
    return {"whatsapp": whatsapp_card(rt, db, gym_id), "sheets": sheets_card(rt, db, gym_id), "form": form_card(rt, db, gym_id),
            "n8n": n8n_card(rt, db, gym_id), "templates": templates_card(rt, db, gym_id)}


def webhook_info(rt, db, gym_id: int) -> dict:
    gym = msvc.get_gym_row(db, gym_id)
    hints = _secret_hints(db, gym_id)
    return {"callback_url": f"{rt.cfg.base_url}/webhooks/whatsapp/{gym['slug']}",
            "verify_token_set": "whatsapp_verify_token" in hints, "verify_token_hint": hints.get("whatsapp_verify_token", ""),
            "app_secret_set": "whatsapp_app_secret" in hints, "subscribed_fields": ["messages"]}


# ------------------------------------------------------------------ validate (network, never inside a transaction)
def _record_wa(rt, db, gym_id: int, ok: bool, detail: str) -> None:
    with db.tx():
        db.run("UPDATE gym_settings SET wa_last_check_at=?, wa_last_check_ok=?, wa_last_check_detail=? WHERE gym_id=?",
               (rt.clock.now_iso(), int(ok), detail[:300], gym_id))
        audit.record(db, rt, "integration.whatsapp_validated", entity_type="integration", entity_id="whatsapp", gym_id=gym_id,
                     details={"ok": ok})


def validate_whatsapp(rt, db, gym_id: int) -> dict:
    gym = msvc.get_gym_row(db, gym_id)
    if gym["is_demo"] or rt.cfg.whatsapp_mode != "live":
        return whatsapp_card(rt, db, gym_id)        # nothing real to validate: the card says demo / mock / disabled
    cfg = whatsapp_config(rt, db, gym_id)
    if not cfg["ok"]:
        _record_wa(rt, db, gym_id, False, cfg["problem"])
        return whatsapp_card(rt, db, gym_id)
    client = WhatsAppClient(rt, cfg["phone_number_id"], cfg["access_token"], cfg["waba_id"])
    try:
        info = client.validate()
    except WhatsAppError as e:
        _record_wa(rt, db, gym_id, False, e.message)
        return whatsapp_card(rt, db, gym_id)
    detail = "Verified with Meta: " + " ".join(x for x in (info["verified_name"], info["display_phone_number"]) if x)
    extra_checks = []
    if cfg["waba_id"]:
        try:
            remote = client.list_templates()
        except WhatsAppError as e:
            extra_checks.append(_check("Template status", False, e.message))
        else:
            _apply_template_status(rt, db, gym_id, remote)
    _record_wa(rt, db, gym_id, True, detail.strip())
    card = whatsapp_card(rt, db, gym_id)
    card["checks"] += extra_checks
    card["phone"] = info
    return card


def _apply_template_status(rt, db, gym_id: int, remote: list[dict]) -> None:
    now = rt.clock.now_iso()
    with db.tx():
        for t in db.all("SELECT key, meta_name, language, approval_status FROM message_templates WHERE gym_id=?", (gym_id,)):
            match = [r for r in remote if r["name"] == t["meta_name"]]
            same_lang = [r for r in match if r["language"].split("_")[0] == t["language"].split("_")[0]] or match
            status = TEMPLATE_STATUS_MAP.get(same_lang[0]["status"], "unknown") if same_lang else "missing"
            db.run("UPDATE message_templates SET approval_status=?, last_checked_at=? WHERE gym_id=? AND key=?",
                   (status, now, gym_id, t["key"]))


def validate_sheets(rt, db, gym_id: int) -> dict:
    """No credentials to Google live here: the honest evidence is a sync reported by n8n."""
    s = _settings_row(rt, db, gym_id)
    if not s["sheets_spreadsheet_id"]:
        detail, ok = "No spreadsheet ID configured.", 0
    elif not s["sheets_last_sync_at"]:
        detail, ok = "Waiting for n8n to report the first sync.", None
    elif _stale(rt, s["sheets_last_sync_at"]):
        detail, ok = f"Last sync reported {s['sheets_last_sync_at']} is older than 24h.", 0
    else:
        detail, ok = f"n8n reported a sync at {s['sheets_last_sync_at']}.", 1
    with db.tx():
        db.run("UPDATE gym_settings SET sheets_last_check_at=?, sheets_last_check_ok=?, sheets_last_check_detail=? WHERE gym_id=?",
               (rt.clock.now_iso(), ok, detail, gym_id))
    return sheets_card(rt, db, gym_id)


def validate_n8n(rt, db, gym_id: int) -> dict:
    gym = msvc.get_gym_row(db, gym_id)
    s = _settings_row(rt, db, gym_id)
    url = s["n8n_webhook_url"]
    if gym["is_demo"]:
        return n8n_card(rt, db, gym_id)
    if not url:
        ok, detail = 0, "No webhook URL configured."
    else:
        try:
            resp = rt.http("POST", url, json={"event": "gymos.ping", "gym": gym["slug"], "ts": rt.clock.now_iso()}, timeout=10)
            code = getattr(resp, "status_code", 0)
            ok, detail = (1, f"Webhook answered HTTP {code}.") if 200 <= code < 300 else (0, f"Webhook answered HTTP {code}.")
        except Exception as e:
            ok, detail = 0, f"Could not reach the webhook ({type(e).__name__})."
    with db.tx():
        db.run("UPDATE gym_settings SET n8n_last_check_at=?, n8n_last_check_ok=?, n8n_last_check_detail=? WHERE gym_id=?",
               (rt.clock.now_iso(), ok, detail, gym_id))
    return n8n_card(rt, db, gym_id)
