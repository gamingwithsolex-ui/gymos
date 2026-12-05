"""Dashboard, reports, CSV export/import (incl. formula-injection guard), own-gym audit log."""
from __future__ import annotations

import csv
import io

import pytest

from gymos.services import stats
from .core_helpers import err, phone, reg_ok


def rows(resp):
    assert resp.status_code == 200, resp.get_data(as_text=True)
    text = resp.get_data(as_text=True)
    assert text.startswith("﻿")
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


# ---------------------------------------------------------------- export + injection guard
def test_members_export_basic(owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Aarav Sharma", 1, initial_payment=500, notes="Morning, batch")
    r = owner_a.get("/api/members/export.csv")
    assert r.mimetype == "text/csv" and "attachment" in r.headers["Content-Disposition"]
    assert "members-iron-forge-2026-03-10.csv" in r.headers["Content-Disposition"]
    data = rows(r)
    assert data[0][:4] == ["Member Code", "Full Name", "Phone", "Plan"]
    row = dict(zip(data[0], data[1]))
    assert row["Member Code"] == "IFG-0001" and row["Phone"] == phone(1) and row["Balance"] == "1000"
    assert row["Notes"] == "Morning, batch" and row["Expiry Date"] == "2026-04-09" and row["WhatsApp Opt-in"] == "yes"


@pytest.mark.parametrize("evil", ["=HYPERLINK(\"http://evil\",\"x\")", "+1+1", "-2+3", "@SUM(A1)", "=cmd|' /C calc'!A0"])
def test_export_csv_formula_injection_guard(owner_a, gym_a, evil):
    reg_ok(owner_a, gym_a["plan_monthly"], "Safe Name", 1, notes=evil)
    reg_ok(owner_a, gym_a["plan_monthly"], "=EVIL() Person", 2)
    data = rows(owner_a.get("/api/members/export.csv"))
    by = {r[1]: dict(zip(data[0], r)) for r in data[1:]}
    assert by["Safe Name"]["Notes"] == "'" + evil
    assert "'=EVIL() Person" in by
    # no cell in the whole file starts with a formula character (phones are validated E.164: '+' + digits only)
    for r in data[1:]:
        for i, cell in enumerate(r):
            if data[0][i] == "Phone":
                assert cell.startswith("+") and cell[1:].isdigit()
            else:
                assert not cell or cell[0] not in "=+-@\t\r", (data[0][i], cell)


def test_payments_csv_formula_injection_guard(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "=DDE(\"calc\")", 1)
    owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 100, "method": "upi", "reference": "@ref", "note": "-note"})
    data = rows(owner_a.get("/api/reports/payments.csv"))
    row = dict(zip(data[0], data[1]))
    assert row["Member Name"] == "'=DDE(\"calc\")" and row["Reference"] == "'@ref" and row["Note"] == "'-note"
    assert row["Amount"] == "100" and row["Status"] == "valid" and row["Member Code"] == "IFG-0001"


def test_csv_helper_guard_unit():
    from gymos.services.importer import csv_cell
    assert csv_cell("=1+1") == "'=1+1" and csv_cell("+91") == "'+91" and csv_cell("-1") == "'-1" and csv_cell("@a") == "'@a"
    assert csv_cell("\t=1") == "'\t=1" and csv_cell("plain") == "plain" and csv_cell("") == "" and csv_cell(5) == 5 and csv_cell(None) is None
    assert csv_cell("+919876543210", phone=True) == "+919876543210"
    assert csv_cell("+1+1", phone=True) == "'+1+1"                       # phone exemption is only for real E.164


def test_export_respects_filters(owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Active One", 1)
    reg_ok(owner_a, gym_a["plan_monthly"], "Expired One", 2, joining_date="2026-01-01")
    data = rows(owner_a.get("/api/members/export.csv?status=expired"))
    assert [r[1] for r in data[1:]] == ["Expired One"]


# ---------------------------------------------------------------- import
GOOD = ("full_name,phone,plan,joining_date,amount_paid,notes\n"
        "Karan Malhotra,9876540101,Monthly,2026-03-01,1000,From referral\n"
        "Sunita Rao,+91 98765 40102,quarterly,05/02/2026,,\n"
        "Imran Ali,9876540103,Monthly,,1500,\n")


def test_import_dry_run_writes_nothing(owner_a, gym_a):
    r = owner_a.post("/api/members/import", {"csv": GOOD, "dry_run": True})
    assert r.status_code == 200 and r.json["created"] == 3 and r.json["dry_run"] is True
    assert r.json["skipped"] == [] and r.json["errors"] == []
    assert owner_a.get("/api/members").json["total"] == 0


def test_import_default_is_dry_run(owner_a):
    assert owner_a.post("/api/members/import", {"csv": GOOD}).json["dry_run"] is True
    assert owner_a.get("/api/members").json["total"] == 0


def test_import_creates_members_without_notifications(owner_a, gym_a, monkeypatch):
    from .core_helpers import stub_messages
    stub = stub_messages(monkeypatch)
    r = owner_a.post("/api/members/import", {"csv": GOOD, "dry_run": False})
    assert r.status_code == 200 and r.json["created"] == 3 and r.json["dry_run"] is False
    assert stub.enqueued == []                                         # import never triggers welcome messages
    lst = owner_a.get("/api/members?sort=name").json["items"]
    by = {m["full_name"]: m for m in lst}
    assert set(by) == {"Karan Malhotra", "Sunita Rao", "Imran Ali"}
    assert by["Karan Malhotra"]["source"] == "import" and by["Karan Malhotra"]["amount_paid"] == 1000
    assert by["Karan Malhotra"]["balance"] == 500 and by["Karan Malhotra"]["expiry_date"] == "2026-03-31"
    assert by["Sunita Rao"]["plan_name"] == "Quarterly" and by["Sunita Rao"]["joining_date"] == "2026-02-05"   # DD/MM/YYYY accepted
    assert by["Sunita Rao"]["phone"] == "+919876540102"
    assert by["Imran Ali"]["joining_date"] == "2026-03-10" and by["Imran Ali"]["payment_status"] == "paid"
    pays = owner_a.get("/api/payments").json["items"]
    assert sorted(p["paid_on"] for p in pays) == ["2026-03-01", "2026-03-10"]                 # paid on the joining date
    assert owner_a.get("/api/audit?action=members.imported").json["total"] == 1


def test_import_reports_skipped_and_errors_with_row_numbers(owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Existing Person", 5)
    text = ("Full Name,Mobile,Plan\n"
            "Existing Person,9876540005,Monthly\n"           # row 2: duplicate of existing
            "New Person,9876540006,Monthly\n"                # row 3: ok
            "new person,9876540006,Monthly\n"                # row 4: duplicate inside the file
            "Bad Phone,123,Monthly\n"                        # row 5: error
            "No Plan Person,9876540007,Platinum\n"           # row 6: unknown plan
            "X,9876540008,Monthly\n"                         # row 7: name too short
            ",,\n"                                           # blank row ignored
            "Overpaid,9876540009,Monthly\n")                 # row 9 ok
    for dry in (True, False):
        r = owner_a.post("/api/members/import", {"csv": text, "dry_run": dry}).json
        assert r["created"] == 2 and r["total_rows"] == 7
        assert [(s["row"]) for s in r["skipped"]] == [2, 4]
        assert "IFG-0001" in r["skipped"][0]["reason"] and "row 3" in r["skipped"][1]["reason"]
        assert [e["row"] for e in r["errors"]] == [5, 6, 7]
        assert "phone" in r["errors"][0]["fields"] and "plan" in r["errors"][1]["fields"] and "full_name" in r["errors"][2]["fields"]
        if dry:
            assert owner_a.get("/api/members").json["total"] == 1
    assert owner_a.get("/api/members").json["total"] == 3
    # running the same import again creates nothing new
    again = owner_a.post("/api/members/import", {"csv": text, "dry_run": False}).json
    assert again["created"] == 0 and len(again["skipped"]) == 4


def test_import_overpayment_row_is_an_error(owner_a):
    r = owner_a.post("/api/members/import", {"csv": "name,phone,plan,paid\nBig Payer,9876540010,Monthly,99999\n", "dry_run": False}).json
    assert r["created"] == 0 and r["errors"][0]["row"] == 2 and "initial_payment" in r["errors"][0]["fields"]


@pytest.mark.parametrize("payload", [
    {}, {"csv": ""}, {"csv": "   "}, {"csv": 5}, {"csv": "name,phone\nA B,9876540001\n"},      # missing plan column
    {"csv": "foo,bar\n1,2\n"},
])
def test_import_rejects_bad_files(owner_a, payload):
    assert "csv" in err(owner_a.post("/api/members/import", payload), 422)["fields"]


def test_import_row_limit(owner_a):
    text = "name,phone,plan\n" + "".join(f"Person Number{i},9876{i:06d},Monthly\n" for i in range(2001))
    assert "csv" in err(owner_a.post("/api/members/import", {"csv": text}), 422)["fields"]


def test_import_semicolon_delimiter_and_bom(owner_a):
    text = "﻿Name;Phone;Plan\nSemi Colon;9876540011;Monthly\n"
    assert owner_a.post("/api/members/import", {"csv": text, "dry_run": False}).json["created"] == 1


def test_import_stores_formula_text_verbatim_but_export_guards_it(owner_a):
    text = 'name,phone,plan,notes\nTest Person,9876540012,Monthly,"=1+1"\n'
    assert owner_a.post("/api/members/import", {"csv": text, "dry_run": False}).json["created"] == 1
    m = owner_a.get("/api/members").json["items"][0]
    assert m["notes"] == "=1+1"
    assert rows(owner_a.get("/api/members/export.csv"))[1][14] == "'=1+1"


def test_export_import_roundtrip(owner_a, owner_b, gym_a, gym_b):
    reg_ok(owner_a, gym_a["plan_monthly"], "Round Trip", 1, initial_payment=700, notes="=risky")
    csv_text = owner_a.get("/api/members/export.csv").get_data(as_text=True)
    # import it into the OTHER gym (which has only a 'Monthly' plan): quarterly rows would fail, monthly ones pass
    r = owner_b.post("/api/members/import", {"csv": csv_text, "dry_run": False}).json
    assert r["created"] == 1 and r["errors"] == [], r
    m = owner_b.get("/api/members").json["items"][0]
    assert m["notes"] == "=risky" and m["phone"] == phone(1) and m["member_code"] == "PKF-0001"


# ---------------------------------------------------------------- dashboard
def test_dashboard_overview_shape_and_numbers(owner_a, gym_a, clock):
    a = reg_ok(owner_a, gym_a["plan_monthly"], "Fresh Joiner", 1, initial_payment=1000)
    reg_ok(owner_a, gym_a["plan_monthly"], "Soon Expiring", 2, joining_date="2026-02-12", initial_payment=1500)   # exp 03-11
    reg_ok(owner_a, gym_a["plan_monthly"], "Just Expired", 3, joining_date="2026-02-05")                         # exp 03-04, unpaid
    reg_ok(owner_a, gym_a["plan_monthly"], "Long Gone", 4, joining_date="2025-10-01")                            # exp 2025-10-31
    owner_a.post(f"/api/members/{a['id']}/renew", {"amount_paid": 500})
    o = owner_a.get("/api/dashboard/overview").json
    k = o["kpis"]
    assert k["total_members"] == 4 and k["active_members"] == 2 and k["expiring_soon"] == 1 and k["expired_recent"] == 1
    assert k["renewals_today"] == 1 and k["collected_today"] == 3000 and k["collected_month"] == 3000
    # outstanding: Fresh 1500+1500-1000-500=1500, Soon 0, Just Expired 1500, Long Gone 1500
    assert k["outstanding_total"] == 4500
    assert len(o["growth"]) == 12 and o["growth"][-1] == {"month": "2026-03", "new_members": 1, "total_members": 4}
    assert o["growth"][0]["month"] == "2025-04"
    assert len(o["collections"]) == 30 and o["collections"][-1] == {"date": "2026-03-10", "amount": 3000}
    assert o["collections"][0]["date"] == "2026-02-09"
    assert 1 <= len(o["recent_activity"]) <= 15 and set(o["recent_activity"][0]) == {"ts", "type", "text"}
    assert [m["full_name"] for m in o["expiring_preview"]] == ["Soon Expiring"]
    assert o["mode"] == "production"


def test_dashboard_empty_gym(owner_a):
    o = owner_a.get("/api/dashboard/overview").json
    assert o["kpis"]["total_members"] == 0 and o["kpis"]["collected_month"] == 0 and o["recent_activity"] == []
    assert len(o["growth"]) == 12 and len(o["collections"]) == 30 and o["expiring_preview"] == []


def test_daily_summary_service_contract(rt, db, owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Today Person", 1, initial_payment=1500)
    reg_ok(owner_a, gym_a["plan_monthly"], "Two Days", 2, joining_date="2026-02-13")             # exp 2026-03-12
    s = stats.daily_summary(rt, db, gym_a["id"], rt.clock.today("Asia/Kolkata"))
    assert set(s) == {"date", "total_members", "active_members", "expiring_soon", "recently_expired", "new_today",
                      "collected_today_paise", "outstanding_total_paise", "renewals_today"}
    assert s == {"date": "2026-03-10", "total_members": 2, "active_members": 2, "expiring_soon": 1, "recently_expired": 0,
                 "new_today": 1, "collected_today_paise": 150000, "outstanding_total_paise": 150000, "renewals_today": 0}


# ---------------------------------------------------------------- reports
def test_reports_daily(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Daily Person", 1, initial_payment=1000, payment_method="upi")
    j = owner_a.get("/api/reports/daily").json
    assert j["date"] == "2026-03-10" and j["total_members"] == 1 and j["new_today"] == 1
    assert j["collected_today"] == 1000 and j["outstanding_total"] == 500 and j["renewals_today"] == 0
    assert [p["amount"] for p in j["payments"]] == [1000] and j["payments"][0]["member_name"] == "Daily Person"
    other = owner_a.get("/api/reports/daily?date=2026-03-09").json
    assert other["collected_today"] == 0 and other["payments"] == [] and other["new_today"] == 0
    assert "date" in err(owner_a.get("/api/reports/daily?date=junk"), 422)["fields"]


def test_reports_summary(owner_a, gym_a, clock):
    a = reg_ok(owner_a, gym_a["plan_monthly"], "Sum One", 1, initial_payment=1500, payment_method="cash")
    b = reg_ok(owner_a, gym_a["plan_quarterly"], "Sum Two", 2, initial_payment=2000, payment_method="upi")
    owner_a.post(f"/api/members/{a['id']}/renew", {"amount_paid": 1500, "method": "upi"})
    pid = owner_a.get("/api/payments?method=cash").json["items"][0]["id"]
    owner_a.post(f"/api/payments/{pid}/void", {"reason": "bounced"})
    j = owner_a.get("/api/reports/summary?from=2026-03-01&to=2026-03-31").json
    assert j["from"] == "2026-03-01" and j["to"] == "2026-03-31"
    assert j["totals"]["collected"] == 3500 and j["totals"]["count"] == 2 and j["totals"]["voided_count"] == 1
    assert {(x["method"], x["amount"]) for x in j["by_method"]} == {("upi", 3500)}
    assert j["by_day"] == [{"date": "2026-03-10", "amount": 3500, "count": 2}]
    plans = {x["plan_name"]: x for x in j["by_plan"]}
    assert plans["Monthly"]["memberships"] == 2 and plans["Monthly"]["renewals"] == 1 and plans["Quarterly"]["new"] == 1
    assert j["new_members"] == 2 and j["renewals"] == 1
    default = owner_a.get("/api/reports/summary").json                         # month to date
    assert default["from"] == "2026-03-01" and default["to"] == "2026-03-10"


@pytest.mark.parametrize("q", ["from=2026-04-01&to=2026-03-01", "from=x", "to=2026-13-01", "from=2020-01-01&to=2026-03-01"])
def test_reports_range_validation(owner_a, q):
    err(owner_a.get("/api/reports/summary?" + q), 422)
    err(owner_a.get("/api/reports/payments.csv?" + q), 422)


def test_payments_csv_download(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Csv Person", 1, initial_payment=1500)
    r = owner_a.get("/api/reports/payments.csv?from=2026-03-01&to=2026-03-31")
    assert r.mimetype == "text/csv" and "payments-iron-forge-2026-03-01_to_2026-03-31.csv" in r.headers["Content-Disposition"]
    data = rows(r)
    assert data[0][:5] == ["Date", "Member Code", "Member Name", "Amount", "Method"] and len(data) == 2
    assert owner_a.get("/api/reports/payments.csv?from=2026-02-01&to=2026-02-28").get_data(as_text=True).count("\n") == 1


# ---------------------------------------------------------------- audit
def test_audit_log_records_changes_without_secrets(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Audited Person", 1, initial_payment=500)
    owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 500, "method": "cash"})
    owner_a.put(f"/api/members/{m['id']}", {"notes": "x"})
    j = owner_a.get("/api/audit").json
    actions = [i["action"] for i in j["items"]]
    assert {"member.created", "payment.recorded", "member.updated", "auth.login"} <= set(actions)
    assert j["items"][0]["ts"] >= j["items"][-1]["ts"] and j["total"] == len(actions)
    created = [i for i in j["items"] if i["action"] == "member.created"][0]
    assert created["actor"] == gym_a["email"] and created["entity_type"] == "member" and created["details"]["member_code"] == "IFG-0001"
    assert "9876540001" not in str(created) and created["details"]["phone"].startswith("+91") and "*" in created["details"]["phone"]
    f = owner_a.get("/api/audit?action=member").json                            # prefix filter on entity
    assert {i["action"] for i in f["items"]} == {"member.created", "member.updated"}
    assert owner_a.get("/api/audit?action=payment.recorded").json["total"] == 1
    assert owner_a.get("/api/audit?limit=1&offset=1").json["items"][0]["id"] != j["items"][0]["id"]
