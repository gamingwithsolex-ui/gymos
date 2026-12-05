"""Members: registration, renewal, listing, status sync.

Rules enforced here (not in the API layer): unique member codes, duplicate prevention,
expiry maths via `dates`, money in integer paise, every query filtered by gym_id."""
from __future__ import annotations

import logging
import re
from datetime import date, timedelta

from .. import audit, dates
from ..errors import ApiError, Conflict, NotFound, ValidationError
from ..validation import (Fields, mask_phone, normalize_name, opt_text, req_bool, req_date, req_int, req_money,
                          req_phone, req_text, to_rupees)

log = logging.getLogger("gymos.members")

METHODS = ("cash", "upi", "card", "bank_transfer", "other")
SOURCES = ("dashboard", "form", "import", "demo")


# ---------------------------------------------------------------- helpers
def get_gym_row(db, gym_id: int) -> dict:
    gym = db.one("SELECT * FROM gyms WHERE id=?", (gym_id,))
    if not gym:
        raise NotFound("Gym not found.")
    return gym


def windows(rt, db, gym_id: int) -> tuple[int, int]:
    """(expiring_window_days, recent_expired_days) from automation settings (defaults 7/7)."""
    try:
        from . import settings
        a = settings.get_automation(db, gym_id)
        return int(a.get("expiring_window_days", 7)), int(a.get("recent_expired_days", 7))
    except Exception:
        return 7, 7


def enqueue_message(rt, db, gym_id: int, kind: str, **kw):
    """Queue a WhatsApp message inside the caller's transaction. Never lets a messaging
    problem abort the business operation; never does network I/O."""
    try:
        from . import messages
    except ImportError:
        return None
    try:
        with db.tx():
            return messages.enqueue(rt, db, gym_id, kind, **kw)
    except Exception:
        log.exception("could not enqueue %s message", kind)
        return None


def dispatch_soon_safe(rt, db, gym_id: int) -> None:
    """Best-effort send after the request's work is committed."""
    try:
        from . import messages
    except ImportError:
        return
    try:
        messages.dispatch_soon(rt, db, gym_id)
    except Exception:
        log.exception("dispatch_soon failed")


def get_member_row(db, gym_id: int, member_id: int) -> dict | None:
    return db.one("SELECT * FROM members WHERE gym_id=? AND id=?", (gym_id, member_id))


def row_to_api(row: dict, today: date, expiring_window_days: int = 7) -> dict:
    expiry = date.fromisoformat(row["expiry_date"])
    left = dates.days_left(expiry, today)
    status = dates.membership_state(expiry, today)
    total, paid = int(row["total_fee_paise"]), int(row["paid_paise"])
    balance = total - paid
    pstat = "paid" if balance <= 0 else ("partial" if paid > 0 else "unpaid")
    return {
        "id": row["id"], "member_code": row["member_code"], "full_name": row["full_name"], "phone": row["phone"],
        "plan_id": row["plan_id"], "plan_name": row["plan_name"], "joining_date": row["joining_date"],
        "start_date": row["start_date"], "expiry_date": row["expiry_date"],
        "total_fee": to_rupees(total), "amount_paid": to_rupees(paid), "balance": to_rupees(max(balance, 0)),
        "payment_status": pstat, "status": status, "days_left": left,
        "expiring_soon": status == "active" and left <= expiring_window_days,
        "whatsapp_opt_in": bool(row["whatsapp_opt_in"]), "notes": row["notes"], "source": row["source"],
        "registered_at": row["registered_at"],
    }


def get_member_api(rt, db, gym_id: int, member_id: int) -> dict:
    """API shape of one member (404 if it is not in this gym)."""
    row = get_member_row(db, gym_id, member_id)
    if not row:
        raise NotFound("Member not found.")
    gym = get_gym_row(db, gym_id)
    return row_to_api(row, rt.clock.today(gym["timezone"]), windows(rt, db, gym_id)[0])


def period_to_api(p: dict) -> dict:
    return {"id": p["id"], "plan_name": p["plan_name"], "start_date": p["start_date"], "end_date": p["end_date"],
            "fee": to_rupees(p["fee_paise"]), "kind": p["kind"], "created_at": p["created_at"]}


def find_duplicate(db, gym_id: int, phone: str, name_key: str, exclude_id: int | None = None) -> dict | None:
    return db.one("SELECT id, member_code FROM members WHERE gym_id=? AND phone=? AND name_key=? AND id IS NOT ?",
                  (gym_id, phone, name_key, exclude_id))


def _duplicate_error(code: str) -> Conflict:
    return Conflict(f"This member is already registered as {code}.", code="duplicate_member",
                    extra={"existing_member_code": code})


def _overpayment(field: str, balance_paise: int) -> ApiError:
    return ApiError(f"Amount is more than the outstanding balance of Rs {to_rupees(balance_paise)}.",
                    code="overpayment", status=422, fields={field: "Amount is more than the balance due."})


def _payment_row_api(p: dict, member_name: str = "") -> dict:
    return {"id": p["id"], "member_id": p["member_id"], "member_code": p["member_code"], "member_name": member_name,
            "amount": to_rupees(p["amount_paise"]), "method": p["method"], "purpose": p["purpose"],
            "paid_on": p["paid_on"], "reference": p["reference"], "note": p["note"], "created_at": p["created_at"],
            "voided_at": p["voided_at"], "void_reason": p["void_reason"]}


# ---------------------------------------------------------------- registration
def prepare_registration(rt, db, gym_id: int, data: dict, *, source: str = "dashboard") -> dict:
    """Validate + normalise a registration payload (no writes). Raises ValidationError / ApiError(overpayment)."""
    gym = get_gym_row(db, gym_id)
    today = rt.clock.today(gym["timezone"])
    f = Fields()
    name = req_text(f, data, "full_name", "Full name", min_len=2, max_len=100)
    phone = req_phone(f, data, "phone")
    plan_id = req_int(f, data, "plan_id", "Plan", lo=1, hi=2 ** 62, required=True)
    plan = None
    if plan_id:
        plan = db.one("SELECT * FROM plans WHERE gym_id=? AND id=?", (gym_id, plan_id))
        if not plan or not plan["is_active"]:
            f.add("plan_id", "Select a valid, active plan.")
    joining = req_date(f, data, "joining_date", "Joining date", required=False, default=today)
    if joining and joining > today:
        f.add("joining_date", "Joining date cannot be in the future.")
    start = req_date(f, data, "start_date", "Start date", required=False, default=joining)
    if start and joining and start < joining:
        f.add("start_date", "Start date cannot be before the joining date.")
    pay_key = "amount_paid" if (data.get("initial_payment") in (None, "") and data.get("amount_paid") not in (None, "")) else "initial_payment"
    initial = req_money(f, data, pay_key, "Initial payment", required=False, default=0) or 0
    method = data.get("payment_method", data.get("method"))
    if method in (None, ""):
        method = "cash" if source == "dashboard" else "other"
    elif method not in METHODS:
        f.add("payment_method", "Choose one of: " + ", ".join(METHODS) + ".")
    notes = opt_text(f, data, "notes", "Notes", max_len=500, multiline=True)
    opt_in = req_bool(data, "whatsapp_opt_in", True)
    if source not in SOURCES:
        raise ValueError(f"bad source {source}")
    f.check()
    fee = int(plan["price_paise"])
    if initial > fee:
        raise _overpayment(pay_key, fee)
    expiry = dates.compute_expiry(start, plan["duration_unit"], plan["duration_count"])
    return {"gym": gym, "today": today, "name": name, "name_key": normalize_name(name), "phone": phone, "plan": plan,
            "joining": joining, "start": start, "expiry": expiry, "fee": fee, "initial": initial,
            "method": method, "notes": notes, "opt_in": opt_in}


def register_member(rt, db, gym_id: int, data: dict, *, source: str = "dashboard", actor_user_id: int | None = None,
                    external_ref: str | None = None, notify: bool = True) -> dict:
    with db.tx():
        p = prepare_registration(rt, db, gym_id, data, source=source)
        dup = find_duplicate(db, gym_id, p["phone"], p["name_key"])
        if dup:
            raise _duplicate_error(dup["member_code"])
        if external_ref:
            ex = db.one("SELECT member_code FROM members WHERE gym_id=? AND external_ref=?", (gym_id, external_ref))
            if ex:
                raise _duplicate_error(ex["member_code"])
        now = rt.clock.now_iso()
        # atomic code allocation: we hold the write lock (BEGIN IMMEDIATE) for the whole transaction
        db.run("UPDATE gyms SET member_seq = member_seq + 1, updated_at=? WHERE id=?", (now, gym_id))
        gym = db.one("SELECT member_prefix, member_seq FROM gyms WHERE id=?", (gym_id,))
        code = f"{gym['member_prefix']}-{gym['member_seq']:04d}"
        plan, fee, initial = p["plan"], p["fee"], p["initial"]
        balance = fee - initial
        mid = db.insert(
            "INSERT INTO members(gym_id, member_code, full_name, name_key, phone, plan_id, plan_name, joining_date, start_date,"
            " expiry_date, total_fee_paise, paid_paise, status, balance_since, whatsapp_opt_in, opted_out_at, notes, source,"
            " external_ref, registered_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gym_id, code, p["name"], p["name_key"], p["phone"], plan["id"], plan["name"], p["joining"].isoformat(),
             p["start"].isoformat(), p["expiry"].isoformat(), fee, initial,
             dates.membership_state(p["expiry"], p["today"]),
             p["joining"].isoformat() if balance > 0 else None,
             int(p["opt_in"]), None if p["opt_in"] else now, p["notes"], source, external_ref, now, now))
        db.insert(
            "INSERT INTO membership_periods(gym_id, member_id, plan_id, plan_name, start_date, end_date, fee_paise, kind,"
            " created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (gym_id, mid, plan["id"], plan["name"], p["start"].isoformat(), p["expiry"].isoformat(), fee,
             "registration", actor_user_id, now))
        if initial > 0:
            paid_on = p["joining"] if source == "import" else p["today"]
            db.insert(
                "INSERT INTO payments(gym_id, member_id, member_code, amount_paise, method, purpose, paid_on, recorded_by,"
                " created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (gym_id, mid, code, initial, p["method"], "registration", paid_on.isoformat(), actor_user_id, now))
        audit.record(db, rt, "member.created", entity_type="member", entity_id=mid, gym_id=gym_id,
                     details={"member_code": code, "plan": plan["name"], "fee": to_rupees(fee), "initial_payment": to_rupees(initial),
                              "source": source, "phone": mask_phone(p["phone"])})
        if notify:
            enqueue_message(rt, db, gym_id, "welcome", member_id=mid, idempotency_key=f"welcome:{mid}")
        row = get_member_row(db, gym_id, mid)
    return row_to_api(row, p["today"], windows(rt, db, gym_id)[0])


# ---------------------------------------------------------------- renewal
def renew_member(rt, db, gym_id: int, member_id: int, data: dict, *, actor_user_id: int | None = None,
                 notify: bool = True) -> dict:
    with db.tx():
        member = get_member_row(db, gym_id, member_id)
        if not member:
            raise NotFound("Member not found.")
        gym = get_gym_row(db, gym_id)
        today = rt.clock.today(gym["timezone"])
        f = Fields()
        plan_id = req_int(f, data, "plan_id", "Plan", lo=1, hi=2 ** 62, default=member["plan_id"])
        plan = None
        if plan_id:
            plan = db.one("SELECT * FROM plans WHERE gym_id=? AND id=?", (gym_id, plan_id))
            if not plan or (not plan["is_active"] and plan["id"] != member["plan_id"]):
                f.add("plan_id", "Select a valid, active plan.")
        else:
            f.add("plan_id", "Plan is required.")
        old_expiry = date.fromisoformat(member["expiry_date"])
        start = req_date(f, data, "start_date", "Start date", required=False, default=dates.renewal_start(old_expiry, today))
        paid = req_money(f, data, "amount_paid", "Amount paid", required=False, default=0) or 0
        discount = req_money(f, data, "discount", "Discount", required=False, default=0) or 0
        method = data.get("method", data.get("payment_method"))
        if method in (None, ""):
            method = "cash"
        elif method not in METHODS:
            f.add("method", "Choose one of: " + ", ".join(METHODS) + ".")
        reference = opt_text(f, data, "reference", "Reference", max_len=100)
        f.check()
        price = int(plan["price_paise"])
        if discount > price:
            raise ValidationError({"discount": "Discount cannot be more than the plan price."})
        fee = price - discount
        new_expiry = dates.compute_expiry(start, plan["duration_unit"], plan["duration_count"])
        if new_expiry <= old_expiry:
            raise ValidationError({"start_date": "That start date would not extend the membership."})
        old_balance = int(member["total_fee_paise"]) - int(member["paid_paise"])
        new_balance = old_balance + fee
        if paid > new_balance:
            raise _overpayment("amount_paid", new_balance)
        now = rt.clock.now_iso()
        pid = db.insert(
            "INSERT INTO membership_periods(gym_id, member_id, plan_id, plan_name, start_date, end_date, fee_paise, kind,"
            " created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (gym_id, member_id, plan["id"], plan["name"], start.isoformat(), new_expiry.isoformat(), fee, "renewal",
             actor_user_id, now))
        pay_id = None
        if paid > 0:
            pay_id = db.insert(
                "INSERT INTO payments(gym_id, member_id, member_code, amount_paise, method, purpose, paid_on, reference,"
                " recorded_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (gym_id, member_id, member["member_code"], paid, method, "renewal", today.isoformat(), reference,
                 actor_user_id, now))
        after = new_balance - paid
        since = member["balance_since"] if old_balance > 0 else (today.isoformat() if after > 0 else None)
        if after <= 0:
            since = None
        db.run("UPDATE members SET plan_id=?, plan_name=?, start_date=?, expiry_date=?, status=?,"
               " total_fee_paise=total_fee_paise+?, paid_paise=paid_paise+?, balance_since=?, updated_at=?"
               " WHERE gym_id=? AND id=?",
               (plan["id"], plan["name"], start.isoformat(), new_expiry.isoformat(),
                dates.membership_state(new_expiry, today), fee, paid, since, now, gym_id, member_id))
        audit.record(db, rt, "member.renewed", entity_type="member", entity_id=member_id, gym_id=gym_id,
                     details={"member_code": member["member_code"], "plan": plan["name"], "start_date": start.isoformat(),
                              "new_expiry": new_expiry.isoformat(), "fee": to_rupees(fee), "discount": to_rupees(discount),
                              "paid": to_rupees(paid)})
        if notify:
            enqueue_message(rt, db, gym_id, "renewal_confirmation", member_id=member_id,
                            extra={"period_id": pid, "amount_paid_paise": paid}, idempotency_key=f"renewal:{pid}")
        row = get_member_row(db, gym_id, member_id)
        period = db.one("SELECT * FROM membership_periods WHERE gym_id=? AND id=?", (gym_id, pid))
        payment = db.one("SELECT * FROM payments WHERE gym_id=? AND id=?", (gym_id, pay_id)) if pay_id else None
    return {"member": row_to_api(row, today, windows(rt, db, gym_id)[0]), "period": period_to_api(period),
            "payment": _payment_row_api(payment, row["full_name"]) if payment else None}


# ---------------------------------------------------------------- edit / delete
def update_member(rt, db, gym_id: int, member_id: int, data: dict) -> dict:
    with db.tx():
        m = get_member_row(db, gym_id, member_id)
        if not m:
            raise NotFound("Member not found.")
        gym = get_gym_row(db, gym_id)
        today = rt.clock.today(gym["timezone"])
        f = Fields()
        name = req_text(f, data, "full_name", "Full name", min_len=2, max_len=100) if "full_name" in data else m["full_name"]
        phone = req_phone(f, data, "phone") if "phone" in data else m["phone"]
        notes = opt_text(f, data, "notes", "Notes", max_len=500, multiline=True) if "notes" in data else m["notes"]
        opt_in = req_bool(data, "whatsapp_opt_in", bool(m["whatsapp_opt_in"])) if "whatsapp_opt_in" in data else bool(m["whatsapp_opt_in"])
        joining = m["joining_date"]
        if "joining_date" in data:
            d = req_date(f, data, "joining_date", "Joining date")
            if d and d > today:
                f.add("joining_date", "Joining date cannot be in the future.")
            elif d:
                joining = d.isoformat()
        f.check()
        key = normalize_name(name)
        dup = find_duplicate(db, gym_id, phone, key, exclude_id=member_id)
        if dup:
            raise _duplicate_error(dup["member_code"])
        now = rt.clock.now_iso()
        opted_out_at = m["opted_out_at"]
        if opt_in:
            opted_out_at = None
        elif m["whatsapp_opt_in"]:
            opted_out_at = now
        db.run("UPDATE members SET full_name=?, name_key=?, phone=?, notes=?, whatsapp_opt_in=?, opted_out_at=?,"
               " joining_date=?, updated_at=? WHERE gym_id=? AND id=?",
               (name, key, phone, notes, int(opt_in), opted_out_at, joining, now, gym_id, member_id))
        changed = [k for k, a, b in (("full_name", m["full_name"], name), ("phone", m["phone"], phone), ("notes", m["notes"], notes),
                                     ("whatsapp_opt_in", bool(m["whatsapp_opt_in"]), opt_in), ("joining_date", m["joining_date"], joining))
                   if a != b]
        audit.record(db, rt, "member.updated", entity_type="member", entity_id=member_id, gym_id=gym_id,
                     details={"member_code": m["member_code"], "changed": changed})
        row = get_member_row(db, gym_id, member_id)
    return row_to_api(row, today, windows(rt, db, gym_id)[0])


def delete_member(rt, db, gym_id: int, member_id: int, confirm) -> None:
    with db.tx():
        m = get_member_row(db, gym_id, member_id)
        if not m:
            raise NotFound("Member not found.")
        if not isinstance(confirm, str) or confirm.strip() != m["member_code"]:
            raise ValidationError({"confirm": f"Type the member code ({m['member_code']}) to confirm deletion."})
        n_pay = db.scalar("SELECT COUNT(*) FROM payments WHERE gym_id=? AND member_id=?", (gym_id, member_id))
        # ledger rows survive (member_code kept) but lose the link to the person
        db.run("UPDATE payments SET member_id=NULL WHERE gym_id=? AND member_id=?", (gym_id, member_id))
        db.run("DELETE FROM messages WHERE gym_id=? AND member_id=?", (gym_id, member_id))
        db.run("DELETE FROM membership_periods WHERE gym_id=? AND member_id=?", (gym_id, member_id))
        db.run("DELETE FROM members WHERE gym_id=? AND id=?", (gym_id, member_id))
        audit.record(db, rt, "member.deleted", entity_type="member", entity_id=member_id, gym_id=gym_id,
                     details={"member_code": m["member_code"], "payments_kept": n_pay})


# ---------------------------------------------------------------- status sync
def sync_statuses(rt, db, gym_id: int) -> list[dict]:
    gym = get_gym_row(db, gym_id)
    today = rt.clock.today(gym["timezone"]).isoformat()
    with db.tx():
        rows = db.all("SELECT * FROM members WHERE gym_id=? AND status='active' AND expiry_date < ? ORDER BY expiry_date, id",
                      (gym_id, today))
        if rows:
            db.run("UPDATE members SET status='expired', updated_at=? WHERE gym_id=? AND status='active' AND expiry_date < ?",
                   (rt.clock.now_iso(), gym_id, today))
            for r in rows:
                r["status"] = "expired"
    return rows


# ---------------------------------------------------------------- listing
def _like(s: str) -> str:
    return "%" + s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def list_members(rt, db, gym_id: int, args, limit: int, offset: int) -> dict:
    gym = get_gym_row(db, gym_id)
    today = rt.clock.today(gym["timezone"])
    window = windows(rt, db, gym_id)[0]
    t0, t1 = today.isoformat(), (today + timedelta(days=window)).isoformat()
    f = Fields()
    status = args.get("status", "all") or "all"
    payment = args.get("payment", "all") or "all"
    sort = args.get("sort", "name") or "name"
    direction = (args.get("dir", "asc") or "asc").lower()
    if status not in ("all", "active", "expiring", "expired"):
        f.add("status", "Use one of: all, active, expiring, expired.")
    if payment not in ("all", "paid", "partial", "unpaid", "due"):
        f.add("payment", "Use one of: all, paid, partial, unpaid, due.")
    sort_cols = {"name": "name_key", "expiry": "expiry_date", "joined": "joining_date", "balance": "balance_paise"}
    if sort not in sort_cols:
        f.add("sort", "Use one of: name, expiry, joined, balance.")
    if direction not in ("asc", "desc"):
        f.add("dir", "Use asc or desc.")
    plan_id = None
    if args.get("plan_id") not in (None, ""):
        try:
            plan_id = int(args.get("plan_id"))
        except (TypeError, ValueError):
            f.add("plan_id", "Plan id must be a number.")
    f.check()

    base, params = ["gym_id=?"], [gym_id]
    q = (args.get("q") or "").strip()[:100]
    if q:
        conds, qp = ["name_key LIKE ? ESCAPE '\\'", "member_code LIKE ? ESCAPE '\\'"], [_like(normalize_name(q)), _like(q.upper())]
        digits = re.sub(r"\D", "", q)
        if digits and not re.search(r"[A-Za-z]", q):
            conds.append("phone LIKE ? ESCAPE '\\'")
            qp.append(_like(digits))
        base.append("(" + " OR ".join(conds) + ")")
        params += qp
    if plan_id is not None:
        base.append("plan_id=?")
        params.append(plan_id)
    where_counts = " AND ".join(base)
    c = db.one("SELECT COUNT(*) AS n_all, SUM(expiry_date>=?) AS n_active, SUM(expiry_date>=? AND expiry_date<=?) AS n_exp,"
               " SUM(expiry_date<?) AS n_expired, SUM(balance_paise>0) AS n_due FROM members WHERE " + where_counts,
               [t0, t0, t1, t0] + params)
    counts = {"all": c["n_all"] or 0, "active": c["n_active"] or 0, "expiring": c["n_exp"] or 0,
              "expired": c["n_expired"] or 0, "due": c["n_due"] or 0}

    conds, cp = list(base), list(params)
    if status == "active":
        conds.append("expiry_date>=?"); cp.append(t0)
    elif status == "expiring":
        conds.append("expiry_date>=? AND expiry_date<=?"); cp += [t0, t1]
    elif status == "expired":
        conds.append("expiry_date<?"); cp.append(t0)
    if payment == "due":
        conds.append("balance_paise>0")
    elif payment != "all":
        conds.append("payment_status=?"); cp.append(payment)
    where = " AND ".join(conds)
    total = db.scalar("SELECT COUNT(*) FROM members WHERE " + where, cp)
    rows = db.all(f"SELECT * FROM members WHERE {where} ORDER BY {sort_cols[sort]} {direction.upper()}, id {direction.upper()}"
                  " LIMIT ? OFFSET ?", cp + [limit, offset])
    return {"items": [row_to_api(r, today, window) for r in rows], "total": total, "limit": limit, "offset": offset,
            "counts": counts}


def member_detail(rt, db, gym_id: int, member_id: int) -> dict:
    gym = get_gym_row(db, gym_id)
    today = rt.clock.today(gym["timezone"])
    m = get_member_row(db, gym_id, member_id)
    if not m:
        raise NotFound("Member not found.")
    periods = db.all("SELECT * FROM membership_periods WHERE gym_id=? AND member_id=? ORDER BY start_date DESC, id DESC",
                     (gym_id, member_id))
    pays = db.all("SELECT * FROM payments WHERE gym_id=? AND member_id=? ORDER BY paid_on DESC, id DESC", (gym_id, member_id))
    msgs = db.all("SELECT id, kind, status, sent_at, body_preview FROM messages WHERE gym_id=? AND member_id=?"
                  " ORDER BY id DESC LIMIT 20", (gym_id, member_id))
    return {"member": row_to_api(m, today, windows(rt, db, gym_id)[0]),
            "periods": [period_to_api(p) for p in periods],
            "payments": [_payment_row_api(p, m["full_name"]) for p in pays],
            "messages": msgs}
