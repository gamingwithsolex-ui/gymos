"""CSV export / import of members, and the CSV helpers shared with the payments report.

CSV formula-injection guard: any text cell starting with = + - @ (or a tab/CR) gets a leading
apostrophe so spreadsheet software shows it as text instead of evaluating it. The only exemption is
the Phone column, whose value is already validated E.164 ('+' and digits only) and cannot be a formula.
On import one leading apostrophe in front of those characters is removed again so an export
round-trips."""
from __future__ import annotations

import csv
import io
import re
from datetime import datetime

from .. import audit
from ..errors import ApiError, ValidationError
from ..validation import normalize_name
from . import members as msvc

MAX_IMPORT_BYTES = 1024 * 1024
MAX_IMPORT_ROWS = 2000
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_E164 = re.compile(r"\+\d{8,15}")


# ---------------------------------------------------------------- csv helpers
def csv_cell(v, *, phone: bool = False):
    if isinstance(v, str) and v:
        if phone and _E164.fullmatch(v):
            return v
        if v[0] in _FORMULA:
            return "'" + v
    return v


def csv_text(headers: list[str], rows: list[list], *, phone_cols: tuple[int, ...] = ()) -> str:
    """UTF-8 CSV (with BOM so Excel reads non-ASCII names correctly), formula-injection safe."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(headers)
    for r in rows:
        w.writerow([csv_cell(v, phone=(i in phone_cols)) for i, v in enumerate(r)])
    return "﻿" + buf.getvalue()


def _unguard(s: str) -> str:
    return s[1:] if len(s) > 1 and s[0] == "'" and s[1] in "=+-@" else s


# ---------------------------------------------------------------- export
EXPORT_HEADERS = ["Member Code", "Full Name", "Phone", "Plan", "Joining Date", "Start Date", "Expiry Date", "Status",
                  "Days Left", "Total Fee", "Amount Paid", "Balance", "Payment Status", "WhatsApp Opt-in", "Notes", "Source"]


def export_members_csv(rt, db, gym_id: int, args) -> str:
    res = msvc.list_members(rt, db, gym_id, args, 10 ** 6, 0)
    rows = [[m["member_code"], m["full_name"], m["phone"], m["plan_name"], m["joining_date"], m["start_date"],
             m["expiry_date"], m["status"], m["days_left"], m["total_fee"], m["amount_paid"], m["balance"],
             m["payment_status"], "yes" if m["whatsapp_opt_in"] else "no", m["notes"], m["source"]] for m in res["items"]]
    return csv_text(EXPORT_HEADERS, rows, phone_cols=(2,))


# ---------------------------------------------------------------- import
ALIASES = {
    "full_name": ("full_name", "name", "member_name", "member", "customer_name"),
    "phone": ("phone", "mobile", "whatsapp", "whatsapp_number", "phone_number", "mobile_number", "contact"),
    "plan": ("plan", "plan_name", "membership", "membership_plan", "package"),
    "joining_date": ("joining_date", "join_date", "date_of_joining", "joined", "joined_on", "doj"),
    "start_date": ("start_date", "membership_start", "plan_start"),
    "amount_paid": ("amount_paid", "paid", "initial_payment", "payment", "amount"),
    "payment_method": ("payment_method", "method", "mode"),
    "notes": ("notes", "note", "remarks", "comments"),
    "whatsapp_opt_in": ("whatsapp_opt_in", "opt_in", "whatsapp_opt-in"),
}
REQUIRED = ("full_name", "phone", "plan")


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (h or "").strip().lower().lstrip("﻿")).strip("_")


def _norm_date(v: str) -> str:
    """Accept ISO plus the DD/MM/YYYY and DD-MM-YYYY forms common in Indian spreadsheets."""
    s = (v or "").strip()
    m = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    if m:
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1])).strftime("%Y-%m-%d")
        except ValueError:
            return s
    return s


def _problem(exc) -> tuple[str, dict]:
    fields = getattr(exc, "fields", None) or {}
    if fields:
        return "; ".join(f"{k}: {v}" for k, v in fields.items()), fields
    return getattr(exc, "message", str(exc)), {}


def run_import(rt, db, gym_id: int, text, *, dry_run: bool = True, actor_user_id: int | None = None) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ValidationError({"csv": "Paste or upload a CSV with a header row."})
    if len(text.encode("utf-8", "ignore")) > MAX_IMPORT_BYTES:
        raise ValidationError({"csv": "CSV is too large (limit 1 MB)."})
    text = text.lstrip("﻿")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = max((",", ";", "\t"), key=first.count)
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    try:
        header = next(reader)
    except StopIteration:
        raise ValidationError({"csv": "The CSV is empty."})
    colmap: dict[str, int] = {}
    norm = [_norm_header(h) for h in header]
    for canon, names in ALIASES.items():
        for n in names:
            if n in norm:
                colmap[canon] = norm.index(n)
                break
    missing = [c for c in REQUIRED if c not in colmap]
    if missing:
        raise ValidationError({"csv": "Missing required column(s): " + ", ".join(missing) +
                               ". Expected headers like: full_name, phone, plan, joining_date, amount_paid."})

    plans = {p["name_key"]: p["id"] for p in db.all("SELECT id, name_key FROM plans WHERE gym_id=? AND is_active=1", (gym_id,))}
    created, skipped, errors = 0, [], []
    seen: dict[tuple, int] = {}
    n_rows = 0
    for lineno, raw in enumerate(reader, start=2):          # row 1 = header, as spreadsheets number it
        if not any((c or "").strip() for c in raw):
            continue
        n_rows += 1
        if n_rows > MAX_IMPORT_ROWS:
            raise ValidationError({"csv": f"Too many rows (limit {MAX_IMPORT_ROWS} per import)."})

        def cell(key):
            i = colmap.get(key)
            return _unguard(raw[i].strip()) if i is not None and i < len(raw) else ""

        data = {"full_name": cell("full_name"), "phone": cell("phone")}
        plan_name = cell("plan")
        pid = plans.get(normalize_name(plan_name))
        if not plan_name:
            errors.append({"row": lineno, "reason": "plan: Plan is required.", "fields": {"plan": "Plan is required."}})
            continue
        if pid is None:
            msg = f'Unknown or inactive plan "{plan_name[:40]}".'
            errors.append({"row": lineno, "reason": "plan: " + msg, "fields": {"plan": msg}})
            continue
        data["plan_id"] = pid
        if cell("joining_date"):
            data["joining_date"] = _norm_date(cell("joining_date"))
        if cell("start_date"):
            data["start_date"] = _norm_date(cell("start_date"))
        if cell("amount_paid"):
            data["initial_payment"] = cell("amount_paid")
        if cell("payment_method"):
            data["payment_method"] = cell("payment_method").lower().replace(" ", "_")
        if cell("notes"):
            data["notes"] = cell("notes")
        oi = cell("whatsapp_opt_in").lower()
        if oi:
            data["whatsapp_opt_in"] = oi not in ("0", "no", "false", "n", "off")
        try:
            if dry_run:
                p = msvc.prepare_registration(rt, db, gym_id, data, source="import")
                key = (p["phone"], p["name_key"])
                dup = msvc.find_duplicate(db, gym_id, *key)
                if dup:
                    skipped.append({"row": lineno, "reason": f"Already registered as {dup['member_code']}."})
                    continue
                if key in seen:
                    skipped.append({"row": lineno, "reason": f"Duplicate of row {seen[key]} in this file."})
                    continue
                seen[key] = lineno
                created += 1
            else:
                p = msvc.prepare_registration(rt, db, gym_id, data, source="import")
                key = (p["phone"], p["name_key"])
                if key in seen:
                    skipped.append({"row": lineno, "reason": f"Duplicate of row {seen[key]} in this file."})
                    continue
                msvc.register_member(rt, db, gym_id, data, source="import", actor_user_id=actor_user_id, notify=False)
                seen[key] = lineno
                created += 1
        except ApiError as e:
            if e.code == "duplicate_member":
                skipped.append({"row": lineno, "reason": e.message})
            else:
                reason, fields = _problem(e)
                errors.append({"row": lineno, "reason": reason, "fields": fields})
    if not dry_run:
        with db.tx():
            audit.record(db, rt, "members.imported", entity_type="member", gym_id=gym_id,
                         details={"created": created, "skipped": len(skipped), "errors": len(errors)})
    return {"dry_run": dry_run, "total_rows": n_rows, "created": created, "skipped": skipped, "errors": errors}
