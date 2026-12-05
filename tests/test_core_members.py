"""Members: registration, duplicates, expiry maths, renewal, payments, void, delete, validation, listing."""
from __future__ import annotations

import pytest

from .conftest import Api, make_plan
from .core_helpers import err, phone, reg, reg_ok, stub_messages


# ---------------------------------------------------------------- registration
def test_register_member_basic(owner_a, gym_a, clock):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "  aarav   sharma ", 1, initial_payment=500, payment_method="upi", notes="Morning batch")
    assert m["member_code"] == "IFG-0001"
    assert m["full_name"] == "aarav sharma"                    # whitespace collapsed, case kept
    assert m["phone"] == phone(1)
    assert m["plan_name"] == "Monthly"
    assert (m["joining_date"], m["start_date"], m["expiry_date"]) == ("2026-03-10", "2026-03-10", "2026-04-09")
    assert m["total_fee"] == 1500 and m["amount_paid"] == 500 and m["balance"] == 1000
    assert m["payment_status"] == "partial" and m["status"] == "active" and m["days_left"] == 30
    assert m["whatsapp_opt_in"] is True and m["source"] == "dashboard" and m["expiring_soon"] is False


def test_register_normalises_phone_and_accepts_10_digits(owner_a, gym_a):
    r = owner_a.post("/api/members", {"full_name": "Priya Patel", "phone": "98765 43210", "plan_id": gym_a["plan_monthly"]})
    assert r.status_code == 201 and r.json["member"]["phone"] == "+919876543210"


def test_member_codes_unique_sequential_and_never_reused(owner_a, gym_a, db):
    codes = [reg_ok(owner_a, gym_a["plan_monthly"], f"Member Number{i}", i)["member_code"] for i in range(1, 6)]
    assert codes == [f"IFG-000{i}" for i in range(1, 6)]
    mid = owner_a.get("/api/members?q=IFG-0005").json["items"][0]["id"]
    assert owner_a.delete(f"/api/members/{mid}", {"confirm": "IFG-0005"}).status_code == 200
    assert reg_ok(owner_a, gym_a["plan_monthly"], "Next Person", 9)["member_code"] == "IFG-0006"
    assert db.scalar("SELECT member_seq FROM gyms WHERE id=?", (gym_a["id"],)) == 6


def test_duplicate_phone_and_name_rejected_409(owner_a, gym_a):
    first = reg_ok(owner_a, gym_a["plan_monthly"], "Rohan Mehta", 7)
    e = err(reg(owner_a, gym_a["plan_monthly"], "ROHAN   mehta", 7), 409, "duplicate_member")
    assert e["existing_member_code"] == first["member_code"]
    assert owner_a.get("/api/members").json["total"] == 1


def test_same_phone_different_name_allowed_family_sharing(owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Rohan Mehta", 7)
    reg_ok(owner_a, gym_a["plan_monthly"], "Riya Mehta", 7)
    assert owner_a.get("/api/members").json["total"] == 2


def test_same_person_can_exist_in_two_gyms(owner_a, owner_b, gym_a, gym_b):
    reg_ok(owner_a, gym_a["plan_monthly"], "Rohan Mehta", 7)
    m = reg_ok(owner_b, gym_b["plan_monthly"], "Rohan Mehta", 7)
    assert m["member_code"] == "PKF-0001"


@pytest.mark.parametrize("plan_unit,count,joining,expiry", [
    ("month", 1, "2026-01-15", "2026-02-14"),         # plain month
    ("month", 3, "2026-01-31", "2026-04-29"),         # month-end clamps (Jan 31 + 3 months = Apr 30, minus 1 day)
    ("month", 1, "2024-02-29", "2024-03-28"),         # leap day
    ("month", 12, "2024-02-29", "2025-02-27"),        # leap day + a year
    ("month", 1, "2026-01-31", "2026-02-27"),         # Jan 31 + 1 month clamps to Feb 28
    ("day", 10, "2026-03-01", "2026-03-10"),          # day unit: inclusive of the start day
    ("day", 1, "2026-03-10", "2026-03-10"),
])
def test_expiry_calculation_via_api(owner_a, db, rt, gym_a, plan_unit, count, joining, expiry):
    pid = make_plan(db, rt, gym_a["id"], name=f"P-{plan_unit}-{count}", unit=plan_unit, count=count, price=100)
    m = reg_ok(owner_a, pid, joining_date=joining)
    assert m["expiry_date"] == expiry


def test_start_date_can_differ_from_joining_date(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], joining_date="2026-03-01", start_date="2026-03-05")
    assert (m["joining_date"], m["start_date"], m["expiry_date"]) == ("2026-03-01", "2026-03-05", "2026-04-04")
    err(reg(owner_a, gym_a["plan_monthly"], "Other Person", 2, joining_date="2026-03-05", start_date="2026-03-01"), 422)


def test_expired_membership_shows_negative_days_left(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], joining_date="2026-01-01")        # expired 2026-01-31
    assert m["status"] == "expired" and m["days_left"] == -38 and m["expiring_soon"] is False


def test_expiring_soon_flag_uses_window(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], joining_date="2026-02-05")        # expires 2026-03-04 -> expired
    assert m["status"] == "expired"
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Second Person", 2, joining_date="2026-02-15")   # expires 2026-03-14
    assert m["days_left"] == 4 and m["expiring_soon"] is True


# ---------------------------------------------------------------- validation
@pytest.mark.parametrize("payload,field", [
    ({"phone": phone(1), "plan_id": 1}, "full_name"),
    ({"full_name": "A", "phone": phone(1), "plan_id": 1}, "full_name"),
    ({"full_name": "Valid Name", "plan_id": 1}, "phone"),
    ({"full_name": "Valid Name", "phone": "12345", "plan_id": 1}, "phone"),
    ({"full_name": "Valid Name", "phone": "5876543210", "plan_id": 1}, "phone"),      # Indian mobiles start with 6-9
    ({"full_name": "Valid Name", "phone": phone(1)}, "plan_id"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": "abc"}, "plan_id"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "joining_date": "10/03/2026"}, "joining_date"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "joining_date": "2026-02-30"}, "joining_date"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "joining_date": "2026-03-11"}, "joining_date"),   # future
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "initial_payment": "12.345"}, "initial_payment"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "initial_payment": "-5"}, "initial_payment"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "initial_payment": "abc"}, "initial_payment"),
    ({"full_name": "Valid Name", "phone": phone(1), "plan_id": 1, "payment_method": "bitcoin"}, "payment_method"),
    ({"full_name": "x" * 101, "phone": phone(1), "plan_id": 1}, "full_name"),
])
def test_register_validation_errors(owner_a, gym_a, payload, field):
    if payload.get("plan_id") == 1:
        payload = dict(payload, plan_id=gym_a["plan_monthly"])
    e = err(owner_a.post("/api/members", payload), 422, "validation_error")
    assert field in e["fields"]
    assert owner_a.get("/api/members").json["total"] == 0


def test_register_rejects_non_object_body_and_inactive_or_unknown_plan(owner_a, gym_a):
    err(owner_a.c.post("/api/members", data="[1,2]", headers={"X-CSRF-Token": owner_a.csrf, "Content-Type": "application/json"}), 422)
    assert "plan_id" in err(reg(owner_a, 999999), 422)["fields"]
    owner_a.put(f"/api/plans/{gym_a['plan_quarterly']}", {"is_active": False})
    assert "plan_id" in err(reg(owner_a, gym_a["plan_quarterly"]), 422)["fields"]


def test_initial_payment_more_than_fee_is_422_overpayment(owner_a, gym_a):
    e = err(reg(owner_a, gym_a["plan_monthly"], initial_payment=1500.01), 422, "overpayment")
    assert "initial_payment" in e["fields"]
    assert owner_a.get("/api/members").json["total"] == 0              # nothing half-written


def test_initial_payment_equal_to_fee_is_paid(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment="1500")
    assert m["payment_status"] == "paid" and m["balance"] == 0


def test_no_initial_payment_is_unpaid_and_creates_no_payment_row(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"])
    assert m["payment_status"] == "unpaid" and m["balance"] == 1500
    assert owner_a.get("/api/payments").json["total"] == 0


# ---------------------------------------------------------------- notifications contract (A <-> B)
def test_register_and_renew_enqueue_messages_and_dispatch_after_commit(owner_a, gym_a, monkeypatch):
    stub = stub_messages(monkeypatch)
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    assert [e["kind"] for e in stub.enqueued] == ["welcome"]
    assert stub.enqueued[0]["key"] == f"welcome:{m['id']}" and stub.dispatched == 1
    r = owner_a.post(f"/api/members/{m['id']}/renew", {"amount_paid": 1500})
    assert r.status_code == 200
    ren = stub.enqueued[1]
    assert ren["kind"] == "renewal_confirmation" and ren["extra"]["amount_paid_paise"] == 150000
    assert ren["key"] == f"renewal:{r.json['period']['id']}" and stub.dispatched == 2


def test_messaging_failure_never_breaks_registration(owner_a, gym_a, monkeypatch):
    from .core_helpers import install_stub

    def boom(*a, **k):
        raise RuntimeError("provider exploded")
    install_stub(monkeypatch, "messages", enqueue=boom, dispatch_soon=boom)
    assert reg(owner_a, gym_a["plan_monthly"]).status_code == 201


def test_demo_style_registration_can_skip_notifications(rt, db, gym_a, monkeypatch):
    from gymos.services import members
    stub = stub_messages(monkeypatch)
    members.register_member(rt, db, gym_a["id"], {"full_name": "No Notify", "phone": phone(5), "plan_id": gym_a["plan_monthly"]},
                            notify=False)
    assert stub.enqueued == []


# ---------------------------------------------------------------- get / edit
def test_get_member_detail(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=700, payment_method="cash")
    d = owner_a.get(f"/api/members/{m['id']}").json
    assert d["member"]["id"] == m["id"]
    assert len(d["periods"]) == 1 and d["periods"][0]["kind"] == "registration" and d["periods"][0]["fee"] == 1500
    assert d["periods"][0]["end_date"] == "2026-04-09"
    assert [p["amount"] for p in d["payments"]] == [700] and d["payments"][0]["purpose"] == "registration"
    assert [x["kind"] for x in d["messages"]] == ["welcome"] and d["messages"][0]["status"] == "sent"


def test_edit_member(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"])
    r = owner_a.put(f"/api/members/{m['id']}", {"full_name": "Aarav S. Sharma", "phone": "9876543299", "notes": "VIP",
                                                "whatsapp_opt_in": False, "joining_date": "2026-03-01"})
    assert r.status_code == 200
    u = r.json["member"]
    assert (u["full_name"], u["phone"], u["notes"], u["whatsapp_opt_in"], u["joining_date"]) == \
           ("Aarav S. Sharma", "+919876543299", "VIP", False, "2026-03-01")
    assert u["expiry_date"] == m["expiry_date"]                      # editing details never moves the expiry


def test_edit_member_cannot_create_duplicate_and_validates(owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "First Person", 1)
    b = reg_ok(owner_a, gym_a["plan_monthly"], "Second Person", 2)
    err(owner_a.put(f"/api/members/{b['id']}", {"full_name": "First Person", "phone": phone(1)}), 409, "duplicate_member")
    assert "phone" in err(owner_a.put(f"/api/members/{b['id']}", {"phone": "1"}), 422)["fields"]
    assert "full_name" in err(owner_a.put(f"/api/members/{b['id']}", {"full_name": ""}), 422)["fields"]
    assert "joining_date" in err(owner_a.put(f"/api/members/{b['id']}", {"joining_date": "2030-01-01"}), 422)["fields"]
    # editing a member without changing identity is not a "duplicate of itself"
    assert owner_a.put(f"/api/members/{b['id']}", {"notes": "ok"}).status_code == 200


# ---------------------------------------------------------------- renewal
def test_renew_early_continues_from_old_expiry(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)          # expires 2026-04-09
    r = owner_a.post(f"/api/members/{m['id']}/renew", {"amount_paid": 1500, "method": "upi"})
    assert r.status_code == 200
    assert r.json["member"]["start_date"] == "2026-04-10" and r.json["member"]["expiry_date"] == "2026-05-09"
    assert r.json["period"]["kind"] == "renewal" and r.json["period"]["fee"] == 1500
    assert r.json["payment"]["amount"] == 1500 and r.json["payment"]["purpose"] == "renewal"
    assert r.json["member"]["total_fee"] == 3000 and r.json["member"]["amount_paid"] == 3000
    assert r.json["member"]["payment_status"] == "paid"


def test_renew_on_expiry_day_still_continues_without_gap(owner_a, gym_a, clock):
    m = reg_ok(owner_a, gym_a["plan_monthly"])
    clock.set("2026-04-09 18:00")                                              # last valid day
    owner_a.login(gym_a["email"])
    r = owner_a.post(f"/api/members/{m['id']}/renew", {})
    assert r.json["member"]["start_date"] == "2026-04-10"


def test_renew_late_restarts_from_today(owner_a, gym_a, clock):
    m = reg_ok(owner_a, gym_a["plan_monthly"])                                 # expires 2026-04-09
    clock.set("2026-06-01 10:00")
    owner_a.login(gym_a["email"])
    r = owner_a.post(f"/api/members/{m['id']}/renew", {"amount_paid": 1500})
    assert r.json["member"]["start_date"] == "2026-06-01" and r.json["member"]["expiry_date"] == "2026-06-30"
    assert r.json["member"]["status"] == "active"
    assert r.json["payment"]["amount"] == 1500
    # the old unpaid month stays on the books: balance = 1500 (old, unpaid) + 1500 - 1500
    assert r.json["member"]["total_fee"] == 3000 and r.json["member"]["balance"] == 1500


def test_renew_with_different_plan_discount_and_custom_start(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    r = owner_a.post(f"/api/members/{m['id']}/renew", {"plan_id": gym_a["plan_quarterly"], "discount": 500,
                                                      "amount_paid": 1000, "reference": "UPI-123", "start_date": "2026-04-10"})
    assert r.status_code == 200
    mem = r.json["member"]
    assert mem["plan_name"] == "Quarterly" and mem["expiry_date"] == "2026-07-09"
    assert r.json["period"]["fee"] == 3500                                    # 4000 - 500 discount
    assert mem["total_fee"] == 5000 and mem["amount_paid"] == 2500 and mem["balance"] == 2500
    assert mem["payment_status"] == "partial"
    assert r.json["payment"]["method"] == "cash"                              # default method


def test_renew_without_payment_returns_null_payment(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    r = owner_a.post(f"/api/members/{m['id']}/renew", {})
    assert r.json["payment"] is None and r.json["member"]["balance"] == 1500


def test_renew_validation(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    base = f"/api/members/{m['id']}/renew"
    err(owner_a.post(base, {"amount_paid": 99999}), 422, "overpayment")
    assert "discount" in err(owner_a.post(base, {"discount": 99999}), 422)["fields"]
    assert "plan_id" in err(owner_a.post(base, {"plan_id": 424242}), 422)["fields"]
    assert "method" in err(owner_a.post(base, {"method": "cheque"}), 422)["fields"]
    assert "start_date" in err(owner_a.post(base, {"start_date": "2026-03-01"}), 422)["fields"]   # would not extend
    assert owner_a.get(f"/api/members/{m['id']}").json["member"]["expiry_date"] == "2026-04-09"   # nothing changed


# ---------------------------------------------------------------- payments / balance math
def test_partial_then_full_payment_balance_math(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_quarterly"], initial_payment=1000)         # fee 4000
    base = f"/api/members/{m['id']}/payments"
    r = owner_a.post(base, {"amount": "1500.50", "method": "upi", "reference": "UTR1", "note": "part 2"})
    assert r.status_code == 201
    assert r.json["payment"]["amount"] == 1500.5 and r.json["payment"]["purpose"] == "balance"
    assert r.json["member"]["amount_paid"] == 2500.5 and r.json["member"]["balance"] == 1499.5
    assert r.json["member"]["payment_status"] == "partial"
    r = owner_a.post(base, {"amount": 1499.5, "method": "cash"})
    assert r.status_code == 201 and r.json["member"]["balance"] == 0 and r.json["member"]["payment_status"] == "paid"


def test_overpayment_rejected_and_nothing_recorded(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1000)           # balance 500
    e = err(owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 500.01, "method": "cash"}), 422, "overpayment")
    assert "amount" in e["fields"]
    assert owner_a.get(f"/api/members/{m['id']}").json["member"]["amount_paid"] == 1000
    # a fully paid member cannot be paid more either
    owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 500, "method": "cash"})
    err(owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 1, "method": "cash"}), 422, "overpayment")


@pytest.mark.parametrize("payload,field", [
    ({"method": "cash"}, "amount"),
    ({"amount": 0, "method": "cash"}, "amount"),
    ({"amount": -10, "method": "cash"}, "amount"),
    ({"amount": "abc", "method": "cash"}, "amount"),
    ({"amount": 10.123, "method": "cash"}, "amount"),
    ({"amount": 10}, "method"),
    ({"amount": 10, "method": "paypal"}, "method"),
    ({"amount": 10, "method": "cash", "paid_on": "2030-01-01"}, "paid_on"),
    ({"amount": 10, "method": "cash", "paid_on": "yesterday"}, "paid_on"),
])
def test_record_payment_validation(owner_a, gym_a, payload, field):
    m = reg_ok(owner_a, gym_a["plan_monthly"])
    assert field in err(owner_a.post(f"/api/members/{m['id']}/payments", payload), 422)["fields"]


def test_backdated_payment_and_all_methods(owner_a, gym_a, db):
    m = reg_ok(owner_a, gym_a["plan_quarterly"])
    for i, meth in enumerate(("cash", "upi", "card", "bank_transfer", "other")):
        r = owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 100, "method": meth, "paid_on": "2026-03-01"})
        assert r.status_code == 201 and r.json["payment"]["paid_on"] == "2026-03-01"
    assert owner_a.get(f"/api/payments?method=upi").json["total"] == 1


def test_void_payment_reverses_balance_and_is_audited(owner_a, gym_a, db):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    pid = owner_a.get("/api/payments").json["items"][0]["id"]
    e = err(owner_a.post(f"/api/payments/{pid}/void", {}), 422)
    assert "reason" in e["fields"]
    r = owner_a.post(f"/api/payments/{pid}/void", {"reason": "Entered twice by mistake"})
    assert r.status_code == 200 and r.json["payment"]["voided_at"] and r.json["payment"]["void_reason"].startswith("Entered")
    assert r.json["member"]["amount_paid"] == 0 and r.json["member"]["balance"] == 1500 and r.json["member"]["payment_status"] == "unpaid"
    err(owner_a.post(f"/api/payments/{pid}/void", {"reason": "again please"}), 409, "already_voided")
    # row is kept (ledger), hidden by default, totals exclude it
    lst = owner_a.get("/api/payments").json
    assert lst["total"] == 0 and lst["totals"] == {"collected": 0, "count": 0}
    lst = owner_a.get("/api/payments?include_voided=1").json
    assert lst["total"] == 1 and lst["items"][0]["voided_at"] and lst["totals"]["collected"] == 0
    assert db.scalar("SELECT COUNT(*) FROM audit_logs WHERE action='payment.voided' AND gym_id=?", (gym_a["id"],)) == 1
    # after voiding, the member can be paid again
    assert owner_a.post(f"/api/members/{m['id']}/payments", {"amount": 1500, "method": "upi"}).status_code == 201


def test_payments_list_filters_and_totals(owner_a, gym_a, clock):
    a = reg_ok(owner_a, gym_a["plan_monthly"], "Alpha Person", 1, initial_payment=1500, payment_method="cash")
    clock.set("2026-03-12 10:00")
    owner_a.login(gym_a["email"])
    b = reg_ok(owner_a, gym_a["plan_monthly"], "Bravo Person", 2, initial_payment=1000, payment_method="upi")
    assert owner_a.post(f"/api/members/{b['id']}/payments", {"amount": 500, "method": "upi", "reference": "UTR-777"}).status_code == 201
    j = owner_a.get("/api/payments").json
    assert j["total"] == 3 and j["totals"] == {"collected": 3000, "count": 3}
    assert owner_a.get("/api/payments?from=2026-03-11").json["total"] == 2
    assert owner_a.get("/api/payments?to=2026-03-10").json["total"] == 1
    assert owner_a.get("/api/payments?method=upi").json["totals"]["collected"] == 1500
    assert owner_a.get("/api/payments?q=utr-777").json["total"] == 1
    assert owner_a.get("/api/payments?q=bravo").json["total"] == 2
    assert owner_a.get("/api/payments?q=IFG-0001").json["items"][0]["member_name"] == "Alpha Person"
    assert owner_a.get("/api/payments?limit=1&offset=1").json["items"][0]["id"] is not None
    assert "from" in err(owner_a.get("/api/payments?from=bad"), 422)["fields"]
    assert "method" in err(owner_a.get("/api/payments?method=gold"), 422)["fields"]
    p = j["items"][0]
    assert set(p) >= {"id", "member_id", "member_code", "member_name", "amount", "method", "purpose", "paid_on", "reference",
                      "note", "created_at", "voided_at", "void_reason"}


# ---------------------------------------------------------------- delete
def test_delete_requires_exact_member_code(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"])
    url = f"/api/members/{m['id']}"
    assert "confirm" in err(owner_a.delete(url), 422)["fields"]
    assert "confirm" in err(owner_a.delete(url, {"confirm": "ifg-0002"}), 422)["fields"]
    assert "confirm" in err(owner_a.delete(url, {"confirm": 12}), 422)["fields"]
    assert owner_a.get(url).status_code == 200
    assert owner_a.delete(url, {"confirm": m["member_code"]}).status_code == 200
    err(owner_a.get(url), 404)


def test_delete_keeps_ledger_rows_with_member_code(owner_a, gym_a, db):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    owner_a.delete(f"/api/members/{m['id']}", {"confirm": m["member_code"]})
    rows = db.all("SELECT member_id, member_code, amount_paise FROM payments WHERE gym_id=?", (gym_a["id"],))
    assert rows == [{"member_id": None, "member_code": "IFG-0001", "amount_paise": 150000}]
    assert db.scalar("SELECT COUNT(*) FROM membership_periods WHERE gym_id=?", (gym_a["id"],)) == 0
    lst = owner_a.get("/api/payments").json
    assert lst["total"] == 1 and lst["items"][0]["member_code"] == "IFG-0001" and lst["items"][0]["member_id"] is None
    assert db.scalar("SELECT COUNT(*) FROM audit_logs WHERE action='member.deleted'") == 1
    # a payment of a deleted member can still be voided
    pid = lst["items"][0]["id"]
    assert owner_a.post(f"/api/payments/{pid}/void", {"reason": "member left, refund"}).status_code == 200


# ---------------------------------------------------------------- listing
@pytest.fixture
def roster(owner_a, gym_a, clock):
    """Five members in different states (today = 2026-03-10)."""
    pm, pq = gym_a["plan_monthly"], gym_a["plan_quarterly"]
    out = {}
    out["fresh"] = reg_ok(owner_a, pm, "Charlie Fresh", 1, initial_payment=1500)                       # active, paid, exp 04-09
    out["soon"] = reg_ok(owner_a, pm, "Bella Soon", 2, joining_date="2026-02-15", initial_payment=500)   # exp 03-14, partial
    out["today"] = reg_ok(owner_a, pm, "Alice Today", 3, joining_date="2026-02-12")                     # exp 03-11 (tomorrow), unpaid
    out["gone"] = reg_ok(owner_a, pm, "Dinesh Gone", 4, joining_date="2026-01-01", initial_payment=1500)  # expired
    out["quarter"] = reg_ok(owner_a, pq, "Esha Quarter", 5, initial_payment=4000)                        # active, paid
    return out


def test_list_counts_and_status_filters(owner_a, roster):
    j = owner_a.get("/api/members").json
    assert j["total"] == 5 and j["limit"] == 25 and j["offset"] == 0
    assert j["counts"] == {"all": 5, "active": 4, "expiring": 2, "expired": 1, "due": 2}
    names = lambda r: [m["full_name"] for m in r.json["items"]]
    assert names(owner_a.get("/api/members?status=active")) == ["Alice Today", "Bella Soon", "Charlie Fresh", "Esha Quarter"]
    assert names(owner_a.get("/api/members?status=expiring&sort=expiry")) == ["Alice Today", "Bella Soon"]
    assert names(owner_a.get("/api/members?status=expired")) == ["Dinesh Gone"]
    assert owner_a.get("/api/members?status=expired").json["counts"]["all"] == 5      # counts ignore the status filter


def test_list_payment_filters(owner_a, roster, gym_a):
    n = lambda q: sorted(m["full_name"] for m in owner_a.get("/api/members?" + q).json["items"])
    assert n("payment=paid") == ["Charlie Fresh", "Dinesh Gone", "Esha Quarter"]
    assert n("payment=partial") == ["Bella Soon"]
    assert n("payment=unpaid") == ["Alice Today"]
    assert n("payment=due") == ["Alice Today", "Bella Soon"]
    assert n(f"plan_id={gym_a['plan_quarterly']}") == ["Esha Quarter"]


def test_list_search_by_name_code_and_phone(owner_a, roster):
    n = lambda q: [m["full_name"] for m in owner_a.get("/api/members?q=" + q).json["items"]]
    assert n("bella") == ["Bella Soon"]
    assert n("IFG-0004") == ["Dinesh Gone"] and n("ifg-0004") == ["Dinesh Gone"]
    assert n("98765 40003") == ["Alice Today"] and n("40003") == ["Alice Today"]
    assert n("zzz") == []
    assert n("%25") == [] and n("_") == []                            # LIKE wildcards are escaped


def test_list_sorting_and_paging(owner_a, roster):
    n = lambda q: [m["full_name"] for m in owner_a.get("/api/members?" + q).json["items"]]
    assert n("sort=name&dir=desc")[0] == "Esha Quarter"
    assert n("sort=expiry")[0] == "Dinesh Gone"
    assert n("sort=balance&dir=desc")[0] == "Alice Today"
    assert n("sort=joined")[0] == "Dinesh Gone"
    j = owner_a.get("/api/members?limit=2&offset=2&sort=name").json
    assert [m["full_name"] for m in j["items"]] == ["Charlie Fresh", "Dinesh Gone"] and j["total"] == 5 and j["limit"] == 2
    assert owner_a.get("/api/members?limit=9999").json["limit"] == 200


@pytest.mark.parametrize("q", ["status=bogus", "payment=bogus", "sort=bogus", "dir=sideways", "plan_id=x"])
def test_list_rejects_bad_filters(owner_a, q):
    err(owner_a.get("/api/members?" + q), 422, "validation_error")


def test_sync_statuses_persists_expiry(rt, db, owner_a, gym_a, clock):
    from gymos.services import members
    reg_ok(owner_a, gym_a["plan_monthly"], "Short Timer", 1)
    assert members.sync_statuses(rt, db, gym_a["id"]) == []
    clock.set("2026-05-01 10:00")
    changed = members.sync_statuses(rt, db, gym_a["id"])
    assert [r["full_name"] for r in changed] == ["Short Timer"] and changed[0]["status"] == "expired"
    assert members.sync_statuses(rt, db, gym_a["id"]) == []         # only reports newly expired
    assert db.scalar("SELECT status FROM members WHERE gym_id=?", (gym_a["id"],)) == "expired"


def test_requires_login_and_csrf(app, gym_a, owner_a):
    anon = Api(app)
    err(anon.get("/api/members"), 401)
    r = owner_a.c.post("/api/members", json={"full_name": "No Csrf", "phone": phone(1), "plan_id": gym_a["plan_monthly"]})
    err(r, 403, "csrf")
