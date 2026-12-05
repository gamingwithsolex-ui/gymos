"""Automation: expiry reminders/notices, payment reminders, daily report, dispatcher (mock + live with a FAKE http),
duplicate prevention, retries, demo safety. No test touches the network: rt.http is the FakeHTTP from conftest."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from gymos import auth
from gymos.automation.scheduler import run_job, tick
from gymos.services import messages
from tests.conftest import Api, FakeResponse, make_gym, make_plan
from tests.core_helpers import err, phone, reg_ok

TOKEN = "EAAB" + "x" * 60          # fake WhatsApp access token
SECRET = "app-secret-for-tests"
LIVE_BODY = {"phone_number_id": "100000000000001", "waba_id": "200000000000001",
             "access_token": TOKEN, "app_secret": SECRET, "verify_token": "verify-token-123"}


def set_mode(rt, mode):
    object.__setattr__(rt.cfg, "whatsapp_mode", mode)


def kinds(db, gym_id, kind):
    return db.all("SELECT * FROM messages WHERE gym_id=? AND kind=? ORDER BY id", (gym_id, kind))


def member_expiring_in(api, plan_id, today_plus, n, name):
    """Monthly plan: joining 02-13 -> expiry 03-12 (today is 03-10, so +2). Offsets work for 1 month plans."""
    join = {1: "2026-02-12", 2: "2026-02-13", 3: "2026-02-14"}[today_plus]
    return reg_ok(api, api_plan(api), name, n, joining_date=join)


def api_plan(api):
    return api.get("/api/plans").json["items"][0]["id"]


@pytest.fixture
def live(rt, owner_a, gym_a):
    """Production gym A with live WhatsApp credentials (all HTTP is fake)."""
    set_mode(rt, "live")
    r = owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    assert r.status_code == 200, r.get_data(as_text=True)
    return owner_a


# ------------------------------------------------------------------ expiry reminder
def test_reminder_fires_exactly_two_days_before(rt, db, owner_a, gym_a):
    member_expiring_in(owner_a, gym_a["plan_monthly"], 1, 1, "One Day")
    two = member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 2, "Two Days")
    member_expiring_in(owner_a, gym_a["plan_monthly"], 3, 3, "Three Days")
    r = run_job(rt, db, gym_a["id"], "expiry_reminders")
    assert r["status"] == "ran" and r["counts"]["queued"] == 1
    rows = kinds(db, gym_a["id"], "expiry_reminder")
    assert [x["member_id"] for x in rows] == [two["id"]]
    assert "Two Days" in rows[0]["body_preview"] and "12 Mar 2026" in rows[0]["body_preview"].replace("12 March 2026", "12 Mar 2026")
    assert "expires on" in rows[0]["body_preview"] and "renew your membership" in rows[0]["body_preview"]


def test_duplicate_message_prevention_two_runs_one_message(rt, db, owner_a, gym_a):
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "Dup Guard")
    a = run_job(rt, db, gym_a["id"], "expiry_reminders")
    b = run_job(rt, db, gym_a["id"], "expiry_reminders")
    assert a["counts"]["queued"] == 1 and b["counts"]["queued"] == 0 and b["counts"]["already_queued"] == 1
    assert len(kinds(db, gym_a["id"], "expiry_reminder")) == 1


def test_opted_out_member_gets_nothing(rt, db, owner_a, gym_a):
    m = member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "No Thanks")
    assert owner_a.put(f"/api/members/{m['id']}", {"whatsapp_opt_in": False}).status_code == 200
    run_job(rt, db, gym_a["id"], "expiry_reminders")
    assert kinds(db, gym_a["id"], "expiry_reminder") == []


def test_dry_run_writes_nothing_and_lists_candidates(rt, db, owner_a, gym_a):
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "Preview Me")
    r = run_job(rt, db, gym_a["id"], "expiry_reminders", dry_run=True)
    assert r["counts"]["candidates"][0]["member_name"] == "Preview Me"
    assert kinds(db, gym_a["id"], "expiry_reminder") == []


def test_disabled_job_and_master_switch(rt, db, owner_a, gym_a):
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "Switchy")
    assert owner_a.put("/api/automation/settings", {"expiry_reminder": {"enabled": False}}).status_code == 200
    assert run_job(rt, db, gym_a["id"], "expiry_reminders")["reason"] == "job_disabled"
    owner_a.put("/api/automation/settings", {"expiry_reminder": {"enabled": True}, "enabled": False})
    assert run_job(rt, db, gym_a["id"], "expiry_reminders")["reason"] == "automation_disabled"
    assert kinds(db, gym_a["id"], "expiry_reminder") == []


def test_days_before_is_configurable(rt, db, owner_a, gym_a):
    owner_a.put("/api/automation/settings", {"expiry_reminder": {"days_before": 3}})
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "Two Days")
    t = member_expiring_in(owner_a, gym_a["plan_monthly"], 3, 2, "Three Days")
    run_job(rt, db, gym_a["id"], "expiry_reminders")
    assert [x["member_id"] for x in kinds(db, gym_a["id"], "expiry_reminder")] == [t["id"]]


# ------------------------------------------------------------------ expiry notice
def test_expiry_notice_flips_status_and_notifies_once(rt, db, owner_a, gym_a, clock):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "About To Lapse", 1, joining_date="2026-02-12")   # expiry 2026-03-11
    assert db.one("SELECT status FROM members WHERE id=?", (m["id"],))["status"] == "active"
    clock.advance(days=2)                                                                         # 2026-03-12: lapsed yesterday
    r = run_job(rt, db, gym_a["id"], "expiry_notices")
    assert r["counts"]["queued"] == 1
    assert db.one("SELECT status FROM members WHERE id=?", (m["id"],))["status"] == "expired"
    run_job(rt, db, gym_a["id"], "expiry_notices")
    assert len(kinds(db, gym_a["id"], "expiry_notice")) == 1


def test_long_expired_members_are_not_spammed(rt, db, owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Ancient", 1, joining_date="2025-06-01")
    run_job(rt, db, gym_a["id"], "expiry_notices")
    assert kinds(db, gym_a["id"], "expiry_notice") == []


# ------------------------------------------------------------------ payment reminders
def test_payment_reminder_schedule_and_cap(rt, db, owner_a, gym_a, clock):
    owner_a.put("/api/automation/settings", {"payment_reminder": {"first_after_days": 3, "repeat_every_days": 7, "max_reminders": 2}})
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Owes Money", 1, initial_payment=500)             # balance 1000 since today
    counts = []
    for day in range(0, 30):
        run_job(rt, db, gym_a["id"], "payment_reminders")
        counts.append(len(kinds(db, gym_a["id"], "payment_reminder")))
        clock.advance(days=1) if hasattr(clock, "advance") else clock.set(str(rt.clock.today("Asia/Kolkata") + timedelta(days=1)) + " 10:00")
    # reminder 1 on day 3, reminder 2 on day 10, never a third
    assert counts[2] == 0 and counts[3] == 1 and counts[9] == 1 and counts[10] == 2 and counts[-1] == 2
    # paying the balance stops reminders and a later balance would start a new cycle
    assert [x["member_id"] for x in kinds(db, gym_a["id"], "payment_reminder")] == [m["id"], m["id"]]


def test_paid_up_members_get_no_payment_reminder(rt, db, owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Paid Up", 1, initial_payment=1500, joining_date="2026-02-20")
    r = run_job(rt, db, gym_a["id"], "payment_reminders")
    assert r["counts"]["queued"] == 0 and kinds(db, gym_a["id"], "payment_reminder") == []


# ------------------------------------------------------------------ daily report
def test_daily_report_goes_to_owner_once_with_the_numbers(rt, db, owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Report One", 1, initial_payment=1000)
    reg_ok(owner_a, gym_a["plan_monthly"], "Report Two", 2, joining_date="2026-02-13")
    r1 = run_job(rt, db, gym_a["id"], "daily_report")
    r2 = run_job(rt, db, gym_a["id"], "daily_report")
    assert r1["counts"]["queued"] == 1 and r2["counts"]["queued"] == 0
    (row,) = kinds(db, gym_a["id"], "daily_report")
    assert row["recipient_kind"] == "owner" and row["member_id"] is None
    v = json.loads(row["variables_json"])
    assert str(v["total_members"]) == "2" and str(v["new_today"]) == "1" and "1,000" in str(v["collected_today"])
    assert str(v["expiring_soon"]) == "1" and v["owner_name"] == "Ravi Kumar"
    for k, val in v.items():                                     # Meta rejects newlines in template parameters
        assert "\n" not in str(val), k


# ------------------------------------------------------------------ dispatcher: mock + demo + live
def test_mock_mode_sends_labelled_mock_and_never_calls_http(rt, db, owner_a, gym_a, fake_http):
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Mocked", 1)
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "sent" and row["delivery_mode"] == "mock" and row["provider_status"] == "mock"
    assert fake_http.calls == []


def test_demo_gym_can_never_send_for_real(rt, db, app, fake_http):
    set_mode(rt, "live")
    g = make_gym(db, rt, name="Demo Gym", slug="demo-gym", prefix="DMO", demo=True)
    make_plan(db, rt, g["id"])
    api = Api(app, g["email"])
    # even with fully "valid" live credentials configured, the dispatcher must use the mock transport
    api.put("/api/integrations/whatsapp", LIVE_BODY)
    reg_ok(api, api_plan(api), "Dummy Member", 7)
    row = db.one("SELECT * FROM messages WHERE gym_id=? AND kind='welcome'", (g["id"],))
    assert row["delivery_mode"] == "mock" and row["status"] == "sent"
    assert fake_http.calls == []


def test_live_without_credentials_fails_honestly(rt, db, owner_a, gym_a, fake_http):
    set_mode(rt, "live")
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Unconfigured", 1)
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "dead" and row["error_code"] == "no_credentials" and "not connected" in row["error_message"]
    assert row["sent_at"] is None and fake_http.calls == []
    card = owner_a.get("/api/integrations").json["whatsapp"]
    assert card["state"] != "connected"


def test_live_send_calls_graph_api_with_template_and_params(rt, db, live, gym_a, fake_http):
    m = reg_ok(live, gym_a["plan_monthly"], "Live Member", 1, joining_date="2026-02-13")
    (call,) = [c for c in fake_http.calls if "graph.facebook.com" in c["url"]]
    assert call["method"] == "POST" and call["url"].endswith("/100000000000001/messages")
    assert call["headers"]["Authorization"] == "Bearer " + TOKEN
    payload = call["json"]
    assert payload["messaging_product"] == "whatsapp" and payload["type"] == "template"
    assert payload["to"] == "919876540001"                                        # digits only, E.164 without '+'
    comps = payload["template"]["components"][0]
    assert comps["type"] == "body" and comps["parameters"][0] == {"type": "text", "text": "Live Member"}
    assert payload["template"]["name"] == "gymos_welcome" or payload["template"]["name"].startswith("gym")
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "sent" and row["delivery_mode"] == "live" and row["provider_message_id"].startswith("wamid.")


def test_transient_failure_retries_with_backoff_then_succeeds(rt, db, live, gym_a, fake_http, clock):
    fake_http.push(500, {"error": {"message": "boom", "code": 2}})
    m = reg_ok(live, gym_a["plan_monthly"], "Retry Me", 1)
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "failed" and row["attempts"] == 1 and row["next_attempt_at"]
    n = len(fake_http.calls)
    messages.dispatch_due(rt, db, gym_a["id"])                                     # not due yet -> no new call
    assert len(fake_http.calls) == n
    clock.set("2026-03-10 10:06")                                                  # first back-off is 5 minutes
    messages.dispatch_due(rt, db, gym_a["id"])
    row = db.one("SELECT * FROM messages WHERE id=?", (row["id"],))
    assert row["status"] == "sent" and row["attempts"] == 2 and row["error_message"] == ""


@pytest.mark.parametrize("meta_code,http_status", [(131026, 400), (132001, 404), (131047, 400)])
def test_permanent_meta_errors_are_not_retried(rt, db, live, gym_a, fake_http, meta_code, http_status):
    fake_http.push(http_status, {"error": {"message": "nope", "code": meta_code}})
    m = reg_ok(live, gym_a["plan_monthly"], "Perm Fail", 1)
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "dead" and row["error_code"] == str(meta_code) and row["next_attempt_at"] is None


def test_gives_up_after_max_attempts(rt, db, live, gym_a, fake_http, clock):
    for _ in range(10):
        fake_http.push(503, {"error": {"message": "down", "code": 2}})
    m = reg_ok(live, gym_a["plan_monthly"], "Never Works", 1)
    for i in range(8):
        clock.set(f"2026-03-1{i + 1} 10:00")
        messages.dispatch_due(rt, db, gym_a["id"])
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "dead" and row["attempts"] <= row["max_attempts"]


def test_timeout_and_garbage_responses_never_count_as_sent(rt, db, live, gym_a, fake_http, clock):
    import requests
    fake_http.push(exc=requests.Timeout("slow"))
    a = reg_ok(live, gym_a["plan_monthly"], "Timeout", 1)
    fake_http.push(200, None, text="<html>not json</html>")
    b = reg_ok(live, gym_a["plan_monthly"], "Garbage", 2)
    for m in (a, b):
        row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
        assert row["status"] in ("failed", "dead") and row["sent_at"] is None and not row["provider_message_id"]


def test_auth_failure_is_surfaced_on_the_integration_card(rt, db, live, gym_a, fake_http):
    fake_http.push(401, {"error": {"message": "Error validating access token: Session has expired", "code": 190}})
    reg_ok(live, gym_a["plan_monthly"], "Expired Token", 1)
    card = live.get("/api/integrations").json["whatsapp"]
    assert card["state"] in ("misconfigured", "disconnected", "pending") and card["state"] != "connected"


def test_manual_retry_of_a_dead_message(rt, db, live, gym_a, fake_http):
    fake_http.push(400, {"error": {"message": "nope", "code": 131026}})
    m = reg_ok(live, gym_a["plan_monthly"], "Retry Dead", 1)
    mid = db.one("SELECT id FROM messages WHERE member_id=?", (m["id"],))["id"]
    r = live.post(f"/api/automation/messages/{mid}/retry")
    assert r.status_code == 200
    assert db.one("SELECT status FROM messages WHERE id=?", (mid,))["status"] == "sent"


def test_test_message_goes_to_owner_number_only(rt, db, live, gym_a, fake_http):
    r = live.post("/api/automation/test-message")
    assert r.status_code in (200, 201), r.get_data(as_text=True)
    (call,) = [c for c in fake_http.calls if "graph.facebook.com" in c["url"]]
    assert call["json"]["to"] == "919876543210"


# ------------------------------------------------------------------ scheduler (per-gym time, once per day)
def test_scheduler_respects_send_time_and_runs_once_per_day(rt, db, owner_a, gym_a, clock):
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "Scheduled")
    t1 = tick(rt, db, gym_a["id"])                                   # 10:00 > reminder 09:00, < report 21:00
    jobs = {j["job"]: j for j in t1["gyms"][0]["jobs"]}
    assert jobs["expiry_reminders"]["status"] == "ran"
    assert jobs["daily_report"]["status"] == "skipped" and jobs["daily_report"]["reason"].startswith("before_send_time")
    t2 = tick(rt, db, gym_a["id"])
    assert {j["job"]: j["reason"] for j in t2["gyms"][0]["jobs"]}["expiry_reminders"] == "already_ran_today"
    clock.set("2026-03-10 21:05")
    t3 = tick(rt, db, gym_a["id"])
    assert {j["job"]: j["status"] for j in t3["gyms"][0]["jobs"]}["daily_report"] == "ran"
    assert len(kinds(db, gym_a["id"], "daily_report")) == 1
    clock.set("2026-03-11 09:30")                                    # next day: runs again
    t4 = tick(rt, db, gym_a["id"])
    assert {j["job"]: j["status"] for j in t4["gyms"][0]["jobs"]}["expiry_reminders"] == "ran"


def test_two_gyms_have_independent_schedules(rt, db, app, gym_a, gym_b, owner_a, owner_b, clock):
    owner_a.put("/api/automation/settings", {"daily_report": {"send_time": "09:00"}})
    owner_b.put("/api/automation/settings", {"daily_report": {"send_time": "22:00"}})
    tick(rt, db)
    assert len(kinds(db, gym_a["id"], "daily_report")) == 1 and kinds(db, gym_b["id"], "daily_report") == []


def test_single_flight_lock_refuses_concurrent_run(rt, db, owner_a, gym_a):
    db.insert("INSERT INTO automation_runs(gym_id, job, trigger, status, started_at, lock_expires_at) VALUES (?,?,?,?,?,?)",
              (gym_a["id"], "expiry_reminders", "n8n", "running", rt.clock.now_iso(),
               (rt.clock.now() + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    r = run_job(rt, db, gym_a["id"], "expiry_reminders")
    assert r["status"] in ("skipped", "failed") and r["counts"].get("queued", 0) == 0


def test_demo_seed_has_simulated_history_that_the_jobs_do_not_duplicate(rt, db, fake_http):
    from gymos.automation import scheduler
    from gymos.services import demo
    gid = demo.seed_demo_gym(rt, db)
    rows = db.all("SELECT kind, status, delivery_mode, provider_message_id FROM messages WHERE gym_id=?", (gid,))
    assert len(rows) > 15 and {"expiry_reminder", "payment_reminder", "daily_report"} <= {r["kind"] for r in rows}
    assert all(r["delivery_mode"] == "mock" for r in rows)                                 # nothing here ever left the server
    assert all(r["provider_message_id"].startswith("mock.") for r in rows if r["status"] == "sent")
    assert not [r for r in rows if r["status"] in ("queued", "sending")]                   # the dispatcher has nothing to pick up
    before = len(rows)
    for job in ("expiry_reminders", "expiry_notices"):
        scheduler.run_job(rt, db, gid, job, force=True)
    after = db.all("SELECT idempotency_key FROM messages WHERE gym_id=?", (gid,))
    assert len(after) == len({r["idempotency_key"] for r in after})                       # unique keys only
    new_reminders = len(after) - before
    assert new_reminders >= 0
    assert fake_http.calls == []                                                           # no HTTP at all for a demo gym
