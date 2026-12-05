"""Authentication, sessions, RBAC, tenant isolation, input hardening and secret handling.
Everything uses dummy data and the fake HTTP client: nothing leaves the process."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from .conftest import PASSWORD, Api, make_admin, make_gym, make_plan
from .core_helpers import err, phone, reg_ok


# ------------------------------------------------------------------ login & passwords
def test_wrong_password_and_unknown_user_get_the_same_generic_answer(app, gym_a):
    c = app.test_client()
    a = c.post("/api/auth/login", json={"email": gym_a["email"], "password": "wrong-password-1"})
    b = c.post("/api/auth/login", json={"email": "nobody@nowhere.test", "password": "wrong-password-1"})
    assert a.status_code == b.status_code == 401
    assert a.json["error"]["message"] == b.json["error"]["message"]             # no account enumeration


@pytest.mark.parametrize("payload", [{}, {"email": 5, "password": 6}, {"email": "a@b.test"}, {"email": "a@b.test", "password": "x" * 600}, []])
def test_login_survives_malformed_input(app, payload):
    r = app.test_client().post("/api/auth/login", json=payload)
    assert r.status_code in (400, 401, 422) and r.json["error"]["code"]


def test_account_locks_after_repeated_failures_even_with_the_right_password(app, gym_a, rt):
    c = app.test_client()
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": gym_a["email"], "password": "wrong-password-1"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD}).status_code == 401   # locked
    rt.clock.set(rt.clock.now() + timedelta(minutes=16))
    assert c.post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD}).status_code == 200


def test_login_is_rate_limited_per_client(app, gym_a, rt):
    rt.cfg.login_rate_per_min = 3
    c = app.test_client()
    codes = [c.post("/api/auth/login", json={"email": f"x{i}@y.test", "password": "wrong-password-1"}).status_code for i in range(6)]
    assert codes[:3] == [401, 401, 401] and 429 in codes[3:]
    r = c.post("/api/auth/login", json={"email": "x@y.test", "password": "wrong-password-1"})
    assert r.status_code == 429 and r.headers.get("Retry-After")


def test_passwords_are_stored_hashed_and_never_returned(app, db, gym_a, owner_a):
    row = db.one("SELECT password_hash FROM users WHERE email=?", (gym_a["email"],))
    assert row["password_hash"].startswith("scrypt$") and PASSWORD not in row["password_hash"]
    blob = json.dumps([owner_a.get("/api/auth/me").json, owner_a.get("/api/gym").json])
    assert "password" not in blob.lower().replace("must_change_password", "") and "scrypt" not in blob


@pytest.mark.parametrize("bad", ["short1", "onlyletterslong", "1234567890123", "password123", "Welcome@2026", "Qwerty12345", ""])
def test_password_policy_rejects_weak_passwords(owner_a, bad):
    r = owner_a.post("/api/auth/change-password", {"current_password": PASSWORD, "new_password": bad})
    assert r.status_code == 422


def test_change_password_requires_current_password_and_revokes_other_sessions(app, owner_a, gym_a):
    other = Api(app, gym_a["email"])                                                 # a second device
    assert other.get("/api/auth/me").status_code == 200
    err(owner_a.post("/api/auth/change-password", {"current_password": "nope-nope-1", "new_password": "Brand-New-Pass-9"}), 422)
    assert owner_a.post("/api/auth/change-password", {"current_password": PASSWORD, "new_password": "Brand-New-Pass-9"}).status_code == 200
    assert other.get("/api/auth/me").status_code == 401                              # other devices signed out
    assert owner_a.get("/api/auth/me").status_code == 200                            # this one stays
    c = app.test_client()
    assert c.post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD}).status_code == 401
    assert c.post("/api/auth/login", json={"email": gym_a["email"], "password": "Brand-New-Pass-9"}).status_code == 200


def test_temporary_password_blocks_everything_but_the_password_change(app, db, rt, gym_a):
    db.run("UPDATE users SET must_change_password=1 WHERE email=?", (gym_a["email"],))
    api = Api(app, gym_a["email"])
    assert api.get("/api/members").status_code in (403, 428)
    assert api.get("/api/gym").status_code in (403, 428)
    assert api.get("/api/auth/me").status_code == 200
    assert api.post("/api/auth/change-password", {"current_password": PASSWORD, "new_password": "Fresh-Passw0rd-7"}).status_code == 200
    assert api.get("/api/members").status_code == 200


# ------------------------------------------------------------------ sessions & CSRF
def test_logout_invalidates_the_session_cookie(app, gym_a):
    api = Api(app, gym_a["email"])
    assert api.get("/api/members").status_code == 200
    assert api.post("/api/auth/logout").status_code == 200
    assert api.get("/api/members").status_code == 401


def test_session_expires_when_idle_and_at_the_absolute_limit(app, gym_a, rt):
    api = Api(app, gym_a["email"])
    rt.clock.set(rt.clock.now() + timedelta(minutes=rt.cfg.session_idle_minutes + 1))
    assert api.get("/api/members").status_code == 401
    api2 = Api(app, gym_a["email"])
    for _ in range(rt.cfg.session_absolute_hours + 1):                               # stay active every hour
        rt.clock.set(rt.clock.now() + timedelta(hours=1))
        if api2.get("/api/auth/me").status_code == 401:
            break
    else:
        pytest.fail("session outlived the absolute limit")


def test_cookie_flags_and_security_headers(app, gym_a):
    r = app.test_client().post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD})
    cookie = r.headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie
    h = r.headers
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
    assert "script-src 'self'" in h["Content-Security-Policy"] and "unsafe-inline'" not in h["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert h["Cache-Control"] == "no-store"


def test_state_changing_requests_need_the_csrf_token(app, gym_a, owner_a):
    plan = gym_a["plan_monthly"]
    body = {"full_name": "Csrf Test", "phone": phone(90), "plan_id": plan}
    assert owner_a.c.post("/api/members", json=body).status_code == 403                                  # no header
    assert owner_a.c.post("/api/members", json=body, headers={"X-CSRF-Token": "forged"}).status_code == 403
    assert owner_a.post("/api/members", body).status_code == 201


def test_secure_cookie_is_required_in_production(monkeypatch):
    from gymos.config import load_config
    monkeypatch.setenv("GYMOS_ENV", "production")
    monkeypatch.delenv("GYMOS_ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ENCRYPTION_KEY"):
        load_config("production")
    from cryptography.fernet import Fernet
    monkeypatch.setenv("GYMOS_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("GYMOS_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="COOKIE_SECURE"):
        load_config("production")


# ------------------------------------------------------------------ RBAC
@pytest.mark.parametrize("method,url", [("get", "/api/platform/gyms"), ("get", "/api/platform/overview"), ("get", "/api/platform/audit"),
                                        ("post", "/api/platform/gyms"), ("post", "/api/platform/tokens"), ("get", "/api/platform/tokens"),
                                        ("get", "/api/platform/events")])
def test_gym_owner_cannot_use_platform_endpoints(owner_a, method, url):
    r = getattr(owner_a, method)(url) if method == "get" else getattr(owner_a, method)(url, {})
    assert r.status_code == 403


def test_platform_endpoints_require_login(app):
    c = app.test_client()
    for url in ("/api/platform/gyms", "/api/platform/overview", "/api/members", "/api/gym", "/api/payments", "/api/reports/summary"):
        assert c.get(url).status_code == 401


def test_admin_has_no_gym_until_acting_as_and_acting_is_audited(admin, gym_a, owner_a, db):
    assert admin.get("/api/members").status_code in (400, 403, 404, 409)             # no gym context
    assert admin.post(f"/api/platform/gyms/{gym_a['id']}/act-as").status_code == 200
    assert admin.get("/api/members").status_code == 200
    admin.post("/api/members", {"full_name": "Added By Admin", "phone": phone(91), "plan_id": gym_a["plan_monthly"]})
    rows = db.all("SELECT action, actor_label FROM audit_logs WHERE gym_id=? ORDER BY id", (gym_a["id"],))
    assert any(r["action"] == "platform.act_as_started" for r in rows)
    assert admin.post("/api/platform/act-as/stop").status_code == 200
    assert admin.get("/api/members").status_code in (400, 403, 404, 409)


def test_suspended_gym_locks_out_its_owner_immediately(app, admin, gym_a, owner_a):
    assert owner_a.get("/api/members").status_code == 200
    assert admin.patch(f"/api/platform/gyms/{gym_a['id']}", {"status": "suspended"}).status_code == 200
    assert owner_a.get("/api/members").status_code in (401, 403)
    assert app.test_client().post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD}).status_code == 401
    assert admin.patch(f"/api/platform/gyms/{gym_a['id']}", {"status": "active"}).status_code == 200
    assert Api(app, gym_a["email"]).get("/api/members").status_code == 200


def test_admin_reset_password_forces_change_and_old_password_dies(app, admin, gym_a, owner_a):
    r = admin.post(f"/api/platform/gyms/{gym_a['id']}/reset-owner-password")
    assert r.status_code == 200
    temp = r.json.get("temporary_password") or r.json.get("password")
    assert temp and temp != PASSWORD
    assert app.test_client().post("/api/auth/login", json={"email": gym_a["email"], "password": PASSWORD}).status_code == 401
    fresh = Api(app, gym_a["email"], temp)
    assert fresh.get("/api/members").status_code in (403, 428)                         # must change first


# ------------------------------------------------------------------ tenant isolation (every id-bearing endpoint)
def test_other_gyms_ids_are_never_readable_or_writable(db, owner_a, owner_b, gym_a, gym_b):
    mb = reg_ok(owner_b, gym_b["plan_monthly"], "Bee Member", 5, initial_payment=300, payment_method="cash")
    pay = db.one("SELECT id FROM payments WHERE gym_id=?", (gym_b["id"],))["id"]
    mid = mb["id"]
    checks = [
        owner_a.get(f"/api/members/{mid}"),
        owner_a.put(f"/api/members/{mid}", {"full_name": "Hijacked"}),
        owner_a.delete(f"/api/members/{mid}", {"confirm": mb["member_code"]}),
        owner_a.post(f"/api/members/{mid}/renew", {"amount_paid": 100}),
        owner_a.post(f"/api/members/{mid}/payments", {"amount": 50, "method": "cash"}),
        owner_a.post(f"/api/payments/{pay}/void", {"reason": "evil"}),
    ]
    for r in checks:
        assert r.status_code == 404, (r.request.method, r.request.path, r.status_code)
    # nothing changed
    row = db.one("SELECT full_name, paid_paise FROM members WHERE id=? AND gym_id=?", (mid, gym_b["id"]))
    assert row["full_name"] == "Bee Member" and row["paid_paise"] == 30000
    assert db.scalar("SELECT voided_at IS NULL FROM payments WHERE id=?", (pay,)) == 1


def test_other_gyms_plan_cannot_be_used_for_a_member(owner_a, gym_a, gym_b):
    r = owner_a.post("/api/members", {"full_name": "Cross Plan", "phone": phone(60), "plan_id": gym_b["plan_monthly"]})
    assert r.status_code in (404, 422)


def test_lists_search_and_exports_only_contain_the_callers_gym(owner_a, owner_b, gym_a, gym_b):
    reg_ok(owner_a, gym_a["plan_monthly"], "Alpha Only", 1)
    reg_ok(owner_b, gym_b["plan_monthly"], "Bravo Only", 2)
    for url in ("/api/members?limit=200", "/api/members?q=Bravo", "/api/payments", "/api/members/export.csv", "/api/reports/summary"):
        assert "Bravo" not in owner_a.get(url).get_data(as_text=True), url
        assert "Alpha" not in owner_b.get(url).get_data(as_text=True), url


def test_demo_reset_only_touches_the_demo_gym_and_only_for_its_users(app, db, rt, owner_a, gym_a):
    reg_ok(owner_a, gym_a["plan_monthly"], "Real Member", 3)
    r = owner_a.post("/api/demo/reset")
    err(r, 403, "not_demo_gym")
    assert db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gym_a["id"],)) == 1
    # a demo gym's reset affects only that gym
    demo = make_gym(db, rt, name="Demo Gym", slug="demo-gym", prefix="DMO", demo=True)
    make_plan(db, rt, demo["id"], name="Monthly")
    d = Api(app, demo["email"])
    assert d.post("/api/demo/reset").status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gym_a["id"],)) == 1


# ------------------------------------------------------------------ input hardening
@pytest.mark.parametrize("raw,ctype", [("{not json", "application/json"), ("[1,2,3]", "application/json"), ("null", "application/json"),
                                       ("name=x", "application/x-www-form-urlencoded"), ("", "application/json")])
def test_malformed_bodies_give_clean_client_errors_not_500s(owner_a, raw, ctype):
    r = owner_a.c.post("/api/members", data=raw, headers={"Content-Type": ctype, "X-CSRF-Token": owner_a.csrf})
    assert 400 <= r.status_code < 500 and r.json["error"]["code"]


def test_injection_strings_are_inert(owner_a, gym_a, db):
    nasty = "Robert'); DROP TABLE members;--"
    m = reg_ok(owner_a, gym_a["plan_monthly"], nasty, 7)
    assert m["full_name"] == nasty
    assert owner_a.get("/api/members", query_string={"q": "' OR 1=1 --"}).status_code == 200
    assert owner_a.get("/api/members", query_string={"q": "%_"}).status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM members") == 1
    xss = reg_ok(owner_a, gym_a["plan_monthly"], "<img src=x onerror=alert(1)>", 8)
    r = owner_a.get(f"/api/members/{xss['id']}")
    assert r.content_type.startswith("application/json")                              # never served as HTML


@pytest.mark.parametrize("field,value", [("full_name", "A" * 500), ("phone", "12"), ("phone", "+91" + "9" * 30), ("notes", "n" * 5000),
                                         ("initial_payment", -5), ("initial_payment", "abc"), ("initial_payment", 10 ** 12), ("joining_date", "2099-01-01"),
                                         ("joining_date", "31/02/2026"), ("plan_id", "1 OR 1=1"), ("plan_id", None)])
def test_registration_rejects_out_of_range_values(owner_a, gym_a, field, value):
    body = {"full_name": "Valid Person", "phone": phone(77), "plan_id": gym_a["plan_monthly"], field: value}
    r = owner_a.post("/api/members", body)
    assert r.status_code == 422 and (field in r.json["error"].get("fields", {}) or r.json["error"]["fields"])


def test_unknown_routes_and_methods_return_json_errors(owner_a):
    r = owner_a.get("/api/nope")
    assert r.status_code == 404 and r.json["error"]["code"]
    assert owner_a.c.put("/api/auth/login", json={}).status_code == 405


def test_every_error_carries_a_request_id_and_hides_internals(owner_a):
    r = owner_a.get("/api/members/999999")
    assert r.status_code == 404
    e = r.json["error"]
    assert e.get("request_id") and "Traceback" not in json.dumps(r.json) and ".py" not in json.dumps(r.json)


# ------------------------------------------------------------------ secrets
def test_no_endpoint_returns_stored_secrets(owner_a, admin, gym_a):
    owner_a.put("/api/integrations/whatsapp", {"phone_number_id": "123456789", "waba_id": "987654321",
                                               "access_token": "EAAB" + "S" * 40, "app_secret": "appsecret-value-1", "verify_token": "verify-token-xyz"})
    key = owner_a.post("/api/integrations/form/rotate-key").json["key"]
    blob = ""
    for url in ("/api/integrations", "/api/integrations/webhook-info", "/api/gym", "/api/auth/me", "/api/automation/settings"):
        blob += owner_a.get(url).get_data(as_text=True)
    assert "S" * 40 not in blob and "appsecret-value-1" not in blob and "verify-token-xyz" not in blob
    again = owner_a.get("/api/integrations").get_data(as_text=True)
    assert key not in again                                                           # intake key is shown only once


def test_secrets_are_encrypted_in_the_database(owner_a, db, gym_a):
    owner_a.put("/api/integrations/whatsapp", {"phone_number_id": "123456789", "access_token": "EAAB" + "T" * 40})
    raw = " ".join(str(v) for r in db.all("SELECT * FROM gym_secrets") for v in dict(r).values())
    assert raw and "T" * 40 not in raw


def test_audit_log_never_contains_secrets(owner_a, db):
    owner_a.put("/api/integrations/whatsapp", {"phone_number_id": "123456789", "access_token": "EAAB" + "U" * 40})
    blob = json.dumps([dict(r) for r in db.all("SELECT * FROM audit_logs")], default=str)
    assert "U" * 40 not in blob


def test_platform_token_is_hashed_at_rest_and_revocable(app, admin, db):
    tok = admin.post("/api/platform/tokens", {"name": "ci token"}).json
    raw = tok["token"]
    assert raw and raw.startswith("gos_")
    assert raw not in " ".join(str(v) for r in db.all("SELECT * FROM api_tokens") for v in dict(r).values())
    c = app.test_client()
    H = {"Authorization": "Bearer " + raw}
    assert c.get("/api/n8n/gyms", headers=H).status_code == 200
    tid = tok["item"]["id"]
    assert admin.delete(f"/api/platform/tokens/{tid}").status_code == 200
    assert c.get("/api/n8n/gyms", headers=H).status_code == 401
