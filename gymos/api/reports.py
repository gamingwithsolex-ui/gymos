"""Reports (gym-scoped): daily summary, period summary, payments CSV."""
from __future__ import annotations

from datetime import timedelta

from flask import Blueprint, Response, g, request

from .. import auth
from ..app import current_rt, get_db
from ..errors import ValidationError
from ..services import importer, payments as psvc, stats
from ..services.members import windows
from ..validation import Fields, req_date, to_rupees
from .util import ok

bp = Blueprint("reports_api", __name__, url_prefix="/api/reports")
MAX_RANGE_DAYS = 400


def _range(rt, default_from_month_start: bool = True):
    today = rt.clock.today(g.gym["timezone"])
    f = Fields()
    d_to = req_date(f, request.args, "to", "To date", required=False, default=today)
    d_from = req_date(f, request.args, "from", "From date", required=False,
                      default=today.replace(day=1) if default_from_month_start else today)
    f.check()
    if d_from > d_to:
        raise ValidationError({"from": "From date must not be after the To date."})
    if (d_to - d_from).days > MAX_RANGE_DAYS:
        raise ValidationError({"to": f"Choose a range of at most {MAX_RANGE_DAYS} days."})
    return d_from, d_to


@bp.get("/daily")
@auth.require_gym
def daily():
    rt, db = current_rt(), get_db()
    f = Fields()
    d = req_date(f, request.args, "date", "Date", required=False, default=rt.clock.today(g.gym["timezone"]))
    f.check()
    window, recent = windows(rt, db, g.gym_id)
    s = stats.daily_summary(rt, db, g.gym_id, d, expiring_window_days=window, recent_expired_days=recent)
    day = {"from": d.isoformat(), "to": d.isoformat(), "include_voided": "1"}
    pays = psvc.list_payments(db, g.gym_id, day, 1000, 0)["items"]
    out = {"date": s["date"], "total_members": s["total_members"], "active_members": s["active_members"],
           "expiring_soon": s["expiring_soon"], "recently_expired": s["recently_expired"], "new_today": s["new_today"],
           "collected_today": to_rupees(s["collected_today_paise"]), "outstanding_total": to_rupees(s["outstanding_total_paise"]),
           "renewals_today": s["renewals_today"], "payments": pays}
    return ok(out)


@bp.get("/summary")
@auth.require_gym
def summary():
    rt, db = current_rt(), get_db()
    d_from, d_to = _range(rt)
    return ok(stats.summary_report(rt, db, g.gym_id, d_from, d_to))


@bp.get("/payments.csv")
@auth.require_gym
def payments_csv():
    rt, db = current_rt(), get_db()
    d_from, d_to = _range(rt)
    args = {"from": d_from.isoformat(), "to": d_to.isoformat(), "method": request.args.get("method", ""),
            "q": request.args.get("q", ""), "include_voided": request.args.get("include_voided", "0")}
    items = psvc.list_payments(db, g.gym_id, args, 10 ** 6, 0)["items"]
    headers = ["Date", "Member Code", "Member Name", "Amount", "Method", "Purpose", "Reference", "Note", "Status",
               "Void Reason", "Recorded At"]
    rows = [[p["paid_on"], p["member_code"], p["member_name"], p["amount"], p["method"], p["purpose"], p["reference"],
             p["note"], "voided" if p["voided_at"] else "valid", p["void_reason"], p["created_at"]] for p in items]
    resp = Response(importer.csv_text(headers, rows), mimetype="text/csv")
    resp.headers["Content-Type"] = "text/csv; charset=utf-8"
    resp.headers["Content-Disposition"] = (
        f'attachment; filename="payments-{g.gym["slug"]}-{d_from.isoformat()}_to_{d_to.isoformat()}.csv"')
    return resp
