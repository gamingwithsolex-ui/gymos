"""Statistics for the dashboard, daily report (B's WhatsApp daily summary) and reports API."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .. import dates
from ..clock import get_tz, utc_iso
from ..validation import to_rupees
from .members import get_gym_row, row_to_api, windows


def local_bounds(tzname: str, d1: date, d2: date) -> tuple[str, str]:
    """UTC ISO [start, end) covering gym-local dates d1..d2 inclusive."""
    tz = get_tz(tzname)
    start = datetime.combine(d1, time.min, tz)
    end = datetime.combine(d2 + timedelta(days=1), time.min, tz)
    return utc_iso(start), utc_iso(end)


def daily_summary(rt, db, gym_id: int, on_date: date, *, expiring_window_days: int = 7,
                  recent_expired_days: int = 7) -> dict:
    gym = get_gym_row(db, gym_id)
    d0 = on_date.isoformat()
    d_soon = (on_date + timedelta(days=expiring_window_days)).isoformat()
    d_recent = (on_date - timedelta(days=recent_expired_days)).isoformat()
    c = db.one(
        "SELECT COUNT(*) AS total, COALESCE(SUM(expiry_date>=?),0) AS active,"
        " COALESCE(SUM(expiry_date>=? AND expiry_date<=?),0) AS soon,"
        " COALESCE(SUM(expiry_date<? AND expiry_date>=?),0) AS recent,"
        " COALESCE(SUM(joining_date=?),0) AS new_today,"
        " COALESCE(SUM(CASE WHEN balance_paise>0 THEN balance_paise ELSE 0 END),0) AS outstanding"
        " FROM members WHERE gym_id=?", (d0, d0, d_soon, d0, d_recent, d0, gym_id))
    collected = db.scalar("SELECT COALESCE(SUM(amount_paise),0) FROM payments WHERE gym_id=? AND paid_on=? AND voided_at IS NULL",
                          (gym_id, d0))
    lo, hi = local_bounds(gym["timezone"], on_date, on_date)
    renewals = db.scalar("SELECT COUNT(*) FROM membership_periods WHERE gym_id=? AND kind='renewal' AND created_at>=? AND created_at<?",
                         (gym_id, lo, hi))
    return {"date": d0, "total_members": int(c["total"]), "active_members": int(c["active"]),
            "expiring_soon": int(c["soon"]), "recently_expired": int(c["recent"]), "new_today": int(c["new_today"]),
            "collected_today_paise": int(collected), "outstanding_total_paise": int(c["outstanding"]),
            "renewals_today": int(renewals)}


def _month_start(d: date) -> date:
    return d.replace(day=1)


def growth_series(db, gym_id: int, today: date, months: int = 12) -> list[dict]:
    out = []
    first = dates.add_months(_month_start(today), -(months - 1))
    for i in range(months):
        ms = dates.add_months(first, i)
        nxt = dates.add_months(ms, 1)
        new = db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=? AND joining_date>=? AND joining_date<?",
                        (gym_id, ms.isoformat(), nxt.isoformat()))
        total = db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=? AND joining_date<?", (gym_id, nxt.isoformat()))
        out.append({"month": ms.strftime("%Y-%m"), "new_members": new, "total_members": total})
    return out


def collections_series(db, gym_id: int, today: date, days: int = 30) -> list[dict]:
    start = today - timedelta(days=days - 1)
    rows = db.all("SELECT paid_on, SUM(amount_paise) AS s FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=?"
                  " AND voided_at IS NULL GROUP BY paid_on", (gym_id, start.isoformat(), today.isoformat()))
    by = {r["paid_on"]: r["s"] for r in rows}
    return [{"date": (start + timedelta(days=i)).isoformat(), "amount": to_rupees(by.get((start + timedelta(days=i)).isoformat(), 0))}
            for i in range(days)]


def recent_activity(db, gym_id: int, limit: int = 15) -> list[dict]:
    items = []
    for r in db.all("SELECT full_name, member_code, registered_at FROM members WHERE gym_id=? ORDER BY registered_at DESC, id DESC LIMIT ?",
                    (gym_id, limit)):
        items.append({"ts": r["registered_at"], "type": "member_joined", "text": f"{r['full_name']} ({r['member_code']}) joined"})
    for r in db.all("SELECT p.created_at, p.amount_paise, p.member_code, p.voided_at, m.full_name FROM payments p"
                    " LEFT JOIN members m ON m.gym_id=p.gym_id AND m.id=p.member_id WHERE p.gym_id=?"
                    " ORDER BY p.created_at DESC, p.id DESC LIMIT ?", (gym_id, limit)):
        who = r["full_name"] or r["member_code"]
        verb = "voided" if r["voided_at"] else "received"
        items.append({"ts": r["voided_at"] or r["created_at"], "type": "payment_voided" if r["voided_at"] else "payment",
                      "text": f"Payment of Rs {to_rupees(r['amount_paise'])} {verb} ({who})"})
    for r in db.all("SELECT pe.created_at, pe.plan_name, m.full_name, m.member_code FROM membership_periods pe"
                    " JOIN members m ON m.gym_id=pe.gym_id AND m.id=pe.member_id WHERE pe.gym_id=? AND pe.kind='renewal'"
                    " ORDER BY pe.created_at DESC, pe.id DESC LIMIT ?", (gym_id, limit)):
        items.append({"ts": r["created_at"], "type": "renewal", "text": f"{r['full_name']} ({r['member_code']}) renewed {r['plan_name']}"})
    items.sort(key=lambda i: i["ts"], reverse=True)
    return items[:limit]


def overview(rt, db, gym_id: int) -> dict:
    gym = get_gym_row(db, gym_id)
    today = rt.clock.today(gym["timezone"])
    window, recent = windows(rt, db, gym_id)
    s = daily_summary(rt, db, gym_id, today, expiring_window_days=window, recent_expired_days=recent)
    month = db.scalar("SELECT COALESCE(SUM(amount_paise),0) FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=?"
                      " AND voided_at IS NULL", (gym_id, _month_start(today).isoformat(), today.isoformat()))
    soon = db.all("SELECT * FROM members WHERE gym_id=? AND expiry_date>=? AND expiry_date<=? ORDER BY expiry_date, id LIMIT 5",
                  (gym_id, today.isoformat(), (today + timedelta(days=window)).isoformat()))
    return {
        "kpis": {"total_members": s["total_members"], "active_members": s["active_members"],
                 "expiring_soon": s["expiring_soon"], "expired_recent": s["recently_expired"],
                 "new_today": s["new_today"], "collected_today": to_rupees(s["collected_today_paise"]),
                 "collected_month": to_rupees(month), "outstanding_total": to_rupees(s["outstanding_total_paise"]),
                 "renewals_today": s["renewals_today"]},
        "growth": growth_series(db, gym_id, today, 12),
        "collections": collections_series(db, gym_id, today, 30),
        "recent_activity": recent_activity(db, gym_id, 15),
        "expiring_preview": [row_to_api(r, today, window) for r in soon],
        "mode": "demo" if gym["is_demo"] else "production",
    }


def summary_report(rt, db, gym_id: int, d_from: date, d_to: date) -> dict:
    gym = get_gym_row(db, gym_id)
    a, b = d_from.isoformat(), d_to.isoformat()
    lo, hi = local_bounds(gym["timezone"], d_from, d_to)
    tot = db.one("SELECT COALESCE(SUM(amount_paise),0) AS s, COUNT(*) AS n FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=?"
                 " AND voided_at IS NULL", (gym_id, a, b))
    voided = db.scalar("SELECT COUNT(*) FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=? AND voided_at IS NOT NULL",
                       (gym_id, a, b))
    by_method = [{"method": r["method"], "amount": to_rupees(r["s"]), "count": r["n"]} for r in db.all(
        "SELECT method, SUM(amount_paise) AS s, COUNT(*) AS n FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=?"
        " AND voided_at IS NULL GROUP BY method ORDER BY s DESC", (gym_id, a, b))]
    by_day = [{"date": r["paid_on"], "amount": to_rupees(r["s"]), "count": r["n"]} for r in db.all(
        "SELECT paid_on, SUM(amount_paise) AS s, COUNT(*) AS n FROM payments WHERE gym_id=? AND paid_on>=? AND paid_on<=?"
        " AND voided_at IS NULL GROUP BY paid_on ORDER BY paid_on", (gym_id, a, b))]
    by_plan = [{"plan_name": r["plan_name"], "memberships": r["n"], "billed": to_rupees(r["s"]),
                "new": r["new"], "renewals": r["ren"]} for r in db.all(
        "SELECT plan_name, COUNT(*) AS n, SUM(fee_paise) AS s, SUM(kind='registration') AS new, SUM(kind='renewal') AS ren"
        " FROM membership_periods WHERE gym_id=? AND created_at>=? AND created_at<? GROUP BY plan_name ORDER BY n DESC",
        (gym_id, lo, hi))]
    new_members = db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=? AND joining_date>=? AND joining_date<=?", (gym_id, a, b))
    renewals = db.scalar("SELECT COUNT(*) FROM membership_periods WHERE gym_id=? AND kind='renewal' AND created_at>=? AND created_at<?",
                         (gym_id, lo, hi))
    return {"from": a, "to": b,
            "totals": {"collected": to_rupees(tot["s"]), "count": tot["n"], "voided_count": voided,
                       "outstanding": to_rupees(db.scalar(
                           "SELECT COALESCE(SUM(CASE WHEN balance_paise>0 THEN balance_paise ELSE 0 END),0) FROM members WHERE gym_id=?",
                           (gym_id,)))},
            "by_method": by_method, "by_day": by_day, "by_plan": by_plan, "new_members": new_members, "renewals": renewals}
