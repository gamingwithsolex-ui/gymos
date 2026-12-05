"""Automation settings (gym_settings.automation_json) and WhatsApp message templates (message_templates).

Template bodies use internal named placeholders ({{name}}). The Cloud API needs positional
{{1}}..{{n}} - the position of a variable is its index in VARIABLES[key] (ARCHITECTURE.md section 8)."""
from __future__ import annotations

import copy
import json
import re

from .. import audit
from ..errors import NotFound, ValidationError
from ..validation import Fields, parse_time_hhmm

# ------------------------------------------------------------------ automation settings
DEFAULT_AUTOMATION = {
    "enabled": True, "expiring_window_days": 7, "recent_expired_days": 7,
    "welcome": {"enabled": True},
    "renewal_confirmation": {"enabled": True},
    "expiry_reminder": {"enabled": True, "days_before": 2, "send_time": "09:00"},
    "expiry_notice": {"enabled": True, "send_time": "09:00"},
    "payment_reminder": {"enabled": True, "first_after_days": 3, "repeat_every_days": 7, "max_reminders": 3,
                         "min_balance": 1, "send_time": "10:00"},
    "daily_report": {"enabled": True, "send_time": "21:00"},
}
SECTION_KEYS = ("welcome", "renewal_confirmation", "expiry_reminder", "expiry_notice", "payment_reminder", "daily_report")
INT_RULES = {  # (section, key): (label, lo, hi)
    ("expiry_reminder", "days_before"): ("Days before expiry", 1, 30),
    ("payment_reminder", "first_after_days"): ("First reminder after (days)", 0, 365),
    ("payment_reminder", "repeat_every_days"): ("Repeat every (days)", 1, 365),
    ("payment_reminder", "max_reminders"): ("Maximum reminders", 1, 20),
}


def _merge(defaults: dict, stored) -> dict:
    out = copy.deepcopy(defaults)
    if not isinstance(stored, dict):
        return out
    for k, v in stored.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k].update({kk: vv for kk, vv in v.items() if kk in out[k]})
        elif k in out and not isinstance(out[k], dict):
            out[k] = v
    return out


def get_automation(db, gym_id: int) -> dict:
    row = db.one("SELECT automation_json FROM gym_settings WHERE gym_id=?", (gym_id,))
    try:
        stored = json.loads(row["automation_json"]) if row else {}
    except (ValueError, TypeError):
        stored = {}
    return _merge(DEFAULT_AUTOMATION, stored)


def validate_automation(data: dict, current: dict) -> dict:
    """Validate a (partial) settings payload on top of `current`; returns the new full settings dict."""
    f = Fields()
    new = copy.deepcopy(current)
    if not isinstance(data, dict):
        raise ValidationError({"_body": "Settings must be a JSON object."})
    for k in data:
        if k not in DEFAULT_AUTOMATION:
            f.add(k, "Unknown setting.")
    for k in ("enabled",):
        if k in data:
            if isinstance(data[k], bool):
                new[k] = data[k]
            else:
                f.add(k, "Must be true or false.")
    for k, label in (("expiring_window_days", "Expiring window (days)"), ("recent_expired_days", "Recently expired window (days)")):
        if k in data:
            v = data[k]
            if isinstance(v, bool) or not isinstance(v, int) or not (1 <= v <= 60):
                f.add(k, f"{label} must be a whole number between 1 and 60.")
            else:
                new[k] = v
    for sec in SECTION_KEYS:
        if sec not in data:
            continue
        sd = data[sec]
        if not isinstance(sd, dict):
            f.add(sec, "Must be an object.")
            continue
        for k, v in sd.items():
            path = f"{sec}.{k}"
            if k not in DEFAULT_AUTOMATION[sec]:
                f.add(path, "Unknown setting.")
            elif k == "enabled":
                if isinstance(v, bool):
                    new[sec][k] = v
                else:
                    f.add(path, "Must be true or false.")
            elif k == "send_time":
                try:
                    new[sec][k] = parse_time_hhmm(v)
                except ValueError as e:
                    f.add(path, str(e))
            elif k == "min_balance":
                if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0 or v > 10_000_000:
                    f.add(path, "Minimum balance must be a number of rupees, 0 or more.")
                else:
                    new[sec][k] = int(v) if float(v).is_integer() else float(v)
            else:
                label, lo, hi = INT_RULES[(sec, k)]
                if isinstance(v, bool) or not isinstance(v, int) or not (lo <= v <= hi):
                    f.add(path, f"{label} must be a whole number between {lo} and {hi}.")
                else:
                    new[sec][k] = v
    f.check()
    return new


def update_automation(rt, db, gym_id: int, data: dict) -> dict:
    with db.tx():
        current = get_automation(db, gym_id)
        new = validate_automation(data, current)
        _ensure_row(rt, db, gym_id)
        db.run("UPDATE gym_settings SET automation_json=?, updated_at=? WHERE gym_id=?",
               (json.dumps(new, separators=(",", ":")), rt.clock.now_iso(), gym_id))
        if new != current:
            audit.record(db, rt, "automation.settings_updated", entity_type="gym_settings", entity_id=gym_id,
                         gym_id=gym_id, details={"changed": sorted(k for k in new if new[k] != current[k])})
    return new


def _ensure_row(rt, db, gym_id: int) -> None:
    db.run("INSERT OR IGNORE INTO gym_settings(gym_id, automation_json, updated_at) VALUES (?,?,?)",
           (gym_id, json.dumps(DEFAULT_AUTOMATION, separators=(",", ":")), rt.clock.now_iso()))


# ------------------------------------------------------------------ templates
VARIABLES = {
    "welcome": ["name", "gym_name", "plan_name", "expiry_date", "member_code"],
    "expiry_reminder": ["name", "expiry_date"],
    "expiry_notice": ["name", "expiry_date", "gym_name", "gym_phone"],
    "payment_reminder": ["name", "balance", "gym_name", "gym_phone"],
    "renewal_confirmation": ["name", "plan_name", "new_expiry_date", "amount_paid", "balance", "gym_name"],
    "daily_report": ["owner_name", "report_date", "gym_name", "total_members", "active_members", "expiring_soon",
                     "recently_expired", "new_today", "collected_today", "outstanding_total", "renewals_today"],
}
SAMPLES = {
    "name": "Aarav Sharma", "owner_name": "Ravi Kumar", "gym_name": "Iron Forge Gym", "gym_phone": "+91 98765 00000",
    "plan_name": "Monthly", "expiry_date": "14 Mar 2026", "new_expiry_date": "14 Apr 2026", "report_date": "10 Mar 2026",
    "member_code": "IFG-0042", "balance": "500", "amount_paid": "1,500", "total_members": "120", "active_members": "104",
    "expiring_soon": "9", "recently_expired": "6", "new_today": "2", "collected_today": "4,500",
    "outstanding_total": "12,000", "renewals_today": "3",
}
DEFAULT_BODIES = {
    "welcome": ("Hello {{name}}, welcome to {{gym_name}}! Your {{plan_name}} membership is active until {{expiry_date}}. "
                "Your member ID is {{member_code}}. We look forward to seeing you at the gym!"),
    "expiry_reminder": ("Hello {{name}}, your gym membership expires on {{expiry_date}}. Please renew your membership to "
                        "continue enjoying your training sessions. Contact us for renewal details."),
    "expiry_notice": ("Hello {{name}}, your gym membership expired on {{expiry_date}}. Please renew your membership to "
                      "resume your training sessions. Contact {{gym_name}} on {{gym_phone}} for renewal details. "
                      "We would love to have you back!"),
    "payment_reminder": ("Hello {{name}}, this is a friendly reminder that a balance of Rs {{balance}} is pending on your "
                         "gym membership. Please clear the dues at your earliest convenience. "
                         "Contact {{gym_name}} on {{gym_phone}} for any questions. Thank you!"),
    "renewal_confirmation": ("Hello {{name}}, thank you for renewing your {{plan_name}} membership. It is now valid until "
                             "{{new_expiry_date}}. Amount received: Rs {{amount_paid}}. Balance due: Rs {{balance}}. "
                             "See you at {{gym_name}} soon!"),
    "daily_report": ("Hello {{owner_name}}, here is your daily summary for {{report_date}} at {{gym_name}}.\n"
                     "Total members: {{total_members}}\nActive members: {{active_members}}\nExpiring soon: {{expiring_soon}}\n"
                     "Recently expired: {{recently_expired}}\nNew members today: {{new_today}}\n"
                     "Collected today: Rs {{collected_today}}\nOutstanding dues: Rs {{outstanding_total}}\n"
                     "Renewals today: {{renewals_today}}\nHave a great evening!"),
}
TEMPLATE_KEYS = tuple(VARIABLES)
CATEGORIES = ("UTILITY", "MARKETING", "AUTHENTICATION")
APPROVAL = ("unknown", "draft", "pending", "approved", "rejected", "paused", "missing")
LANGS = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$")
META_NAME = re.compile(r"^[a-z][a-z0-9_]{0,511}$")
_PH = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
_ANY_BRACES = re.compile(r"\{\{(.*?)\}\}", re.S)


def default_meta_name(key: str) -> str:
    return f"gymos_{key}"


def placeholders(body: str) -> list[str]:
    return _PH.findall(body or "")


def to_meta_body(key: str, body: str) -> str:
    """Internal named placeholders -> Meta positional {{1}}.. (by canonical variable order)."""
    order = VARIABLES[key]
    return _PH.sub(lambda m: "{{%d}}" % (order.index(m.group(1)) + 1) if m.group(1) in order else m.group(0), body)


def body_problems(key: str, body: str) -> list[str]:
    """Hard errors: unknown / missing / malformed placeholders (block saving)."""
    probs = []
    order = VARIABLES[key]
    if not isinstance(body, str) or not body.strip():
        return ["Template body is required."]
    if len(body) > 1024:
        probs.append("Body must be at most 1024 characters.")
    stripped = _PH.sub("", body)
    if "{{" in stripped or "}}" in stripped:
        probs.append("Malformed placeholder: use {{name}} with letters and underscores only.")
    found = placeholders(body)
    unknown = sorted({p for p in found if p not in order})
    if unknown:
        probs.append("Unknown placeholder(s): " + ", ".join("{{%s}}" % p for p in unknown)
                     + ". Allowed: " + ", ".join("{{%s}}" % p for p in order) + ".")
    missing = [p for p in order if p not in found]
    if missing:
        probs.append("Missing placeholder(s): " + ", ".join("{{%s}}" % p for p in missing)
                     + ". Every variable of this template must be used.")
    return probs


def compliance_problems(key: str, body: str, meta_name: str, language: str, category: str) -> list[str]:
    """Meta template-review rules we can check locally (warnings shown by /check; a real review still happens at Meta)."""
    probs = []
    s = (body or "")
    if not META_NAME.match(meta_name or ""):
        probs.append("Template name must be lowercase letters, digits and underscores, starting with a letter.")
    if not LANGS.match(language or ""):
        probs.append("Language code looks invalid (e.g. en, en_US, hi).")
    if category != "UTILITY":
        probs.append(f"Category is {category}: these are operational messages and should be UTILITY (MARKETING is costlier and needs opt-in).")
    if re.match(r"^\s*\{\{", s):
        probs.append("Body must not start with a variable.")
    if re.search(r"\}\}\s*[.!?]*\s*$", s):
        probs.append("Body must not end with a variable.")
    if re.search(r"\}\}\s*\{\{", s):
        probs.append("Variables must not be adjacent; put text between them.")
    if re.search(r"\n{3,}", s) or re.search(r" {5,}", s) or "\t" in s:
        probs.append("Body must not contain tabs, more than 2 consecutive newlines or 4+ consecutive spaces.")
    order = VARIABLES.get(key, [])
    found = placeholders(s)
    seen = []
    for p in found:
        if p in order and p not in seen:
            seen.append(p)
    if seen != [p for p in order if p in seen]:
        probs.append("Placeholders appear out of order: Meta numbers variables {{1}}, {{2}}... so they should appear in the order "
                     + ", ".join(order) + ".")
    text_len = len(_PH.sub("", s).strip())
    if found and text_len < 12 * len(set(found)) // 3:
        probs.append("Too many variables for the amount of text; Meta rejects templates that are mostly variables.")
    return probs


def render(body: str, values: dict) -> str:
    return _PH.sub(lambda m: str(values.get(m.group(1), m.group(0))), body)


def clean_param(v) -> str:
    """Meta text parameters: no newlines/tabs, no 4+ spaces, not empty, at most 1024 chars."""
    s = re.sub(r"\s+", " ", "" if v is None else str(v)).strip()
    return (s or "-")[:1024]


def init_gym_defaults(rt, db, gym_id: int) -> None:
    """Idempotent: create the gym_settings row and the six default templates."""
    now = rt.clock.now_iso()
    with db.tx():
        _ensure_row(rt, db, gym_id)
        for key in TEMPLATE_KEYS:
            db.run("INSERT OR IGNORE INTO message_templates(gym_id, key, meta_name, language, category, body, approval_status, updated_at)"
                   " VALUES (?,?,?,?, 'UTILITY', ?, 'unknown', ?)",
                   (gym_id, key, default_meta_name(key), "en", DEFAULT_BODIES[key], now))


def ensure_templates(rt, db, gym_id: int) -> None:
    if db.scalar("SELECT COUNT(*) FROM message_templates WHERE gym_id=?", (gym_id,)) < len(TEMPLATE_KEYS):
        init_gym_defaults(rt, db, gym_id)


def template_to_api(row: dict) -> dict:
    key = row["key"]
    probs = compliance_problems(key, row["body"], row["meta_name"], row["language"], row["category"]) + \
        [p for p in body_problems(key, row["body"])]
    return {"key": key, "meta_name": row["meta_name"], "language": row["language"], "category": row["category"],
            "body": row["body"], "meta_body": to_meta_body(key, row["body"]), "variables": VARIABLES[key],
            "sample_values": {v: SAMPLES[v] for v in VARIABLES[key]},
            "approval_status": row["approval_status"], "last_checked_at": row["last_checked_at"],
            "is_default": row["body"] == DEFAULT_BODIES[key], "compliant": not probs, "problems": probs,
            "updated_at": row["updated_at"]}


def get_template_row(rt, db, gym_id: int, key: str) -> dict:
    if key not in VARIABLES:
        raise NotFound("Unknown template.")
    ensure_templates(rt, db, gym_id)
    row = db.one("SELECT * FROM message_templates WHERE gym_id=? AND key=?", (gym_id, key))
    if not row:
        raise NotFound("Unknown template.")
    return row


def list_templates(rt, db, gym_id: int) -> list[dict]:
    ensure_templates(rt, db, gym_id)
    rows = db.all("SELECT * FROM message_templates WHERE gym_id=?", (gym_id,))
    rows.sort(key=lambda r: TEMPLATE_KEYS.index(r["key"]))
    return [template_to_api(r) for r in rows]


def update_template(rt, db, gym_id: int, key: str, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValidationError({"_body": "Body must be a JSON object."})
    with db.tx():
        row = get_template_row(rt, db, gym_id, key)
        f = Fields()
        body, meta_name, lang, cat, appr = (row["body"], row["meta_name"], row["language"], row["category"],
                                            row["approval_status"])
        if "body" in data:
            if not isinstance(data["body"], str):
                f.add("body", "Body must be text.")
            else:
                body = data["body"].replace("\r\n", "\n").strip()
                probs = body_problems(key, body)
                if probs:
                    f.add("body", " ".join(probs))
        if "meta_name" in data:
            meta_name = str(data["meta_name"]).strip()
            if not META_NAME.match(meta_name):
                f.add("meta_name", "Use lowercase letters, digits and underscores, starting with a letter.")
        if "language" in data:
            lang = str(data["language"]).strip()
            if not LANGS.match(lang):
                f.add("language", "Use a language code like en, en_US or hi.")
        if "category" in data:
            cat = data["category"]
            if cat not in CATEGORIES:
                f.add("category", "Choose one of: " + ", ".join(CATEGORIES) + ".")
        if "approval_status" in data:
            appr = data["approval_status"]
            if appr not in APPROVAL:
                f.add("approval_status", "Choose one of: " + ", ".join(APPROVAL) + ".")
        f.check()
        changed_text = (body, meta_name, lang) != (row["body"], row["meta_name"], row["language"])
        if changed_text and "approval_status" not in data and appr == "approved":
            appr = "unknown"          # edited text/name is no longer the approved version
        db.run("UPDATE message_templates SET body=?, meta_name=?, language=?, category=?, approval_status=?, updated_at=?"
               " WHERE gym_id=? AND key=?", (body, meta_name, lang, cat, appr, rt.clock.now_iso(), gym_id, key))
        audit.record(db, rt, "template.updated", entity_type="message_template", entity_id=key, gym_id=gym_id,
                     details={"key": key, "meta_name": meta_name, "approval_status": appr})
        row = db.one("SELECT * FROM message_templates WHERE gym_id=? AND key=?", (gym_id, key))
    return template_to_api(row)


def check_template(rt, db, gym_id: int, key: str, data: dict | None = None) -> dict:
    """Validate the stored template (or an unsaved draft passed in `data`) against our rules and Meta's."""
    row = get_template_row(rt, db, gym_id, key)
    data = data or {}
    body = data.get("body", row["body"])
    meta_name = data.get("meta_name", row["meta_name"])
    lang = data.get("language", row["language"])
    cat = data.get("category", row["category"])
    if not isinstance(body, str):
        raise ValidationError({"body": "Body must be text."})
    errors = body_problems(key, body)
    warnings = compliance_problems(key, body, str(meta_name), str(lang), str(cat))
    order = VARIABLES[key]
    samples = [SAMPLES[v] for v in order]
    return {"key": key, "ok": not errors and not warnings, "valid": not errors, "errors": errors,
            "problems": errors + warnings, "meta_body": to_meta_body(key, body), "parameter_order": order,
            "sample_values": [{"index": i + 1, "name": v, "sample": SAMPLES[v]} for i, v in enumerate(order)],
            "preview": render(body, {v: SAMPLES[v] for v in order}), "meta_name": meta_name, "language": lang,
            "category": cat, "approval_status": row["approval_status"],
            "meta_payload_example": {"name": meta_name, "language": {"code": lang},
                                     "components": [{"type": "body", "parameters": [{"type": "text", "text": s} for s in samples]}]}}
