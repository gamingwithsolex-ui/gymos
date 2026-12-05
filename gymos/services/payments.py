"""Payments: record (partial/full), void, list. Balance = total_fee - paid; overpayment is rejected."""
from __future__ import annotations

from datetime import date

from .. import audit
from ..errors import ApiError, Conflict, NotFound, ValidationError
from ..validation import Fields, normalize_name, opt_text, req_date, req_money, req_text, to_rupees
from .members import METHODS, _overpayment, _payment_row_api, get_gym_row, get_member_row


def record_payment(rt, db, gym_id: int, member_id: int, data: dict, *, actor_user_id: int | None = None,
                   purpose: str = "balance") -> dict:
    """Record a payment against a member's outstanding balance. Returns the payment (API shape)."""
    if purpose not in ("registration", "renewal", "balance"):
        raise ValueError("bad purpose")
    with db.tx():
        m = get_member_row(db, gym_id, member_id)
        if not m:
            raise NotFound("Member not found.")
        gym = get_gym_row(db, gym_id)
        today = rt.clock.today(gym["timezone"])
        f = Fields()
        amount = req_money(f, data, "amount", "Amount", allow_zero=False)
        method = data.get("method")
        if method in (None, ""):
            f.add("method", "Payment method is required.")
        elif method not in METHODS:
            f.add("method", "Choose one of: " + ", ".join(METHODS) + ".")
        paid_on = req_date(f, data, "paid_on", "Payment date", required=False, default=today)
        if paid_on and paid_on > today:
            f.add("paid_on", "Payment date cannot be in the future.")
        reference = opt_text(f, data, "reference", "Reference", max_len=100)
        note = opt_text(f, data, "note", "Note", max_len=300)
        f.check()
        balance = int(m["total_fee_paise"]) - int(m["paid_paise"])
        if amount > balance:
            raise _overpayment("amount", max(balance, 0))
        now = rt.clock.now_iso()
        pid = db.insert(
            "INSERT INTO payments(gym_id, member_id, member_code, amount_paise, method, purpose, paid_on, reference, note,"
            " recorded_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (gym_id, member_id, m["member_code"], amount, method, purpose, paid_on.isoformat(), reference, note,
             actor_user_id, now))
        remaining = balance - amount
        db.run("UPDATE members SET paid_paise=paid_paise+?, balance_since=?, updated_at=? WHERE gym_id=? AND id=?",
               (amount, None if remaining <= 0 else m["balance_since"] or today.isoformat(), now, gym_id, member_id))
        audit.record(db, rt, "payment.recorded", entity_type="payment", entity_id=pid, gym_id=gym_id,
                     details={"member_code": m["member_code"], "amount": to_rupees(amount), "method": method,
                              "balance_after": to_rupees(remaining)})
        p = db.one("SELECT * FROM payments WHERE gym_id=? AND id=?", (gym_id, pid))
    return _payment_row_api(p, m["full_name"])


def void_payment(rt, db, gym_id: int, payment_id: int, data: dict, *, actor_user_id: int | None = None) -> dict:
    with db.tx():
        p = db.one("SELECT * FROM payments WHERE gym_id=? AND id=?", (gym_id, payment_id))
        if not p:
            raise NotFound("Payment not found.")
        f = Fields()
        reason = req_text(f, data, "reason", "Reason", min_len=3, max_len=200)
        f.check()
        if p["voided_at"]:
            raise Conflict("This payment has already been voided.", code="already_voided")
        gym = get_gym_row(db, gym_id)
        today = rt.clock.today(gym["timezone"])
        now = rt.clock.now_iso()
        db.run("UPDATE payments SET voided_at=?, voided_by=?, void_reason=? WHERE gym_id=? AND id=?",
               (now, actor_user_id, reason, gym_id, payment_id))
        name = ""
        if p["member_id"] is not None:
            m = get_member_row(db, gym_id, p["member_id"])
            name = m["full_name"] if m else ""
            db.run("UPDATE members SET paid_paise=paid_paise-?, balance_since=COALESCE(balance_since, ?), updated_at=?"
                   " WHERE gym_id=? AND id=?", (p["amount_paise"], today.isoformat(), now, gym_id, p["member_id"]))
        audit.record(db, rt, "payment.voided", entity_type="payment", entity_id=payment_id, gym_id=gym_id,
                     details={"member_code": p["member_code"], "amount": to_rupees(p["amount_paise"]), "reason": reason})
        row = db.one("SELECT * FROM payments WHERE gym_id=? AND id=?", (gym_id, payment_id))
    return _payment_row_api(row, name)


def list_payments(db, gym_id: int, args, limit: int, offset: int) -> dict:
    f = Fields()
    frm = req_date(f, args, "from", "From date", required=False)
    to = req_date(f, args, "to", "To date", required=False)
    method = args.get("method") or ""
    if method and method not in METHODS:
        f.add("method", "Choose one of: " + ", ".join(METHODS) + ".")
    include_voided = str(args.get("include_voided", "0")).lower() in ("1", "true", "yes")
    f.check()
    conds, params = ["p.gym_id=?"], [gym_id]
    if frm:
        conds.append("p.paid_on>=?"); params.append(frm.isoformat())
    if to:
        conds.append("p.paid_on<=?"); params.append(to.isoformat())
    if method:
        conds.append("p.method=?"); params.append(method)
    q = (args.get("q") or "").strip()[:100]
    if q:
        def esc(x):
            return "%" + x.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        conds.append("(p.member_code LIKE ? ESCAPE '\\' OR p.reference LIKE ? ESCAPE '\\' OR m.name_key LIKE ? ESCAPE '\\')")
        params += [esc(q.upper()), esc(q), esc(normalize_name(q))]
    join = "FROM payments p LEFT JOIN members m ON m.gym_id=p.gym_id AND m.id=p.member_id"
    base = " AND ".join(conds)
    cp = list(params)
    where = base if include_voided else base + " AND p.voided_at IS NULL"
    total = db.scalar(f"SELECT COUNT(*) {join} WHERE {where}", cp)
    tot = db.one(f"SELECT COALESCE(SUM(p.amount_paise),0) AS s, COUNT(*) AS n {join} WHERE {base} AND p.voided_at IS NULL", cp)
    rows = db.all(f"SELECT p.*, m.full_name AS member_name {join} WHERE {where} ORDER BY p.paid_on DESC, p.id DESC LIMIT ? OFFSET ?",
                  cp + [limit, offset])
    return {"items": [_payment_row_api(r, r["member_name"] or "") for r in rows], "total": total, "limit": limit,
            "offset": offset, "totals": {"collected": to_rupees(tot["s"]), "count": tot["n"]}}
