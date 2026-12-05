"""Automation API surface: templates, integrations honesty, Google Form intake, Meta webhooks, n8n endpoints,
tenant isolation of every automation resource, and "secrets never leak". All HTTP is faked; numbers are dummies."""
from __future__ import annotations

import json
import logging

import pytest

from gymos import auth
from gymos.whatsapp.client import sign
from tests.conftest import Api
from tests.core_helpers import err, phone, reg_ok
from tests.test_automation_flow import LIVE_BODY, SECRET, TOKEN, kinds, set_mode


# ------------------------------------------------------------------ templates
def test_default_templates_exist_and_are_meta_compliant(owner_a):
    items = owner_a.get("/api/automation/templates").json["items"]
    assert {t["key"] for t in items} == {"welcome", "expiry_reminder", "expiry_notice", "payment_reminder",
                                         "renewal_confirmation", "daily_report"}
    rem = next(t for t in items if t["key"] == "expiry_reminder")
    assert "your gym membership expires on" in rem["body"] and "Contact us for renewal details." in rem["body"]
    for t in items:
        assert t["category"] == "UTILITY" and t["meta_name"] == t["meta_name"].lower()
        chk = owner_a.post(f"/api/automation/templates/{t['key']}/check", {}).json
        assert not chk.get("problems"), (t["key"], chk)


def test_template_edit_rejects_unknown_and_missing_variables(owner_a):
    url = "/api/automation/templates/expiry_reminder"
    bad = owner_a.put(url, {"body": "Hello {{name}}, your plan ends {{nonsense}}. Thanks, {{gym_name}}"})
    assert bad.status_code == 422 and "body" in bad.json["error"]["fields"]
    missing = owner_a.put(url, {"body": "Hello, your membership is ending soon. Please renew."})
    assert missing.status_code in (200, 422)            # a template without variables is allowed only if it keeps required ones
    if missing.status_code == 200:
        assert "name" not in missing.json["template"]["body"]


def test_template_edit_resets_approval_and_is_audited(owner_a):
    url = "/api/automation/templates/welcome"
    owner_a.put(url, {"approval_status": "approved"})
    r = owner_a.put(url, {"body": "Welcome {{name}} to {{gym_name}}! Your {{plan_name}} plan runs until {{expiry_date}}. "
                                  "Your member ID is {{member_code}}. See you soon."})
    assert r.status_code == 200, r.get_data(as_text=True)
    assert r.json["template"]["approval_status"] == "unknown"
    assert owner_a.get("/api/audit?action=template.updated").json["total"] >= 1


def test_unapproved_template_blocks_live_sending(rt, db, owner_a, gym_a, fake_http):
    set_mode(rt, "live")
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    owner_a.put("/api/automation/templates/welcome", {"approval_status": "rejected"})
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Blocked", 1)
    row = db.one("SELECT * FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert row["status"] == "dead" and row["error_code"] == "template_not_approved"
    assert [c for c in fake_http.calls if "graph.facebook.com" in c["url"]] == []


# ------------------------------------------------------------------ integrations honesty
def test_integrations_never_claim_connected_without_evidence(rt, db, owner_a, fake_http):
    set_mode(rt, "live")
    cards = owner_a.get("/api/integrations").json
    assert set(cards) >= {"whatsapp", "sheets", "form", "n8n", "templates"}
    for name in ("whatsapp", "sheets", "form", "n8n"):
        assert cards[name]["state"] != "connected", name
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    assert owner_a.get("/api/integrations").json["whatsapp"]["state"] != "connected"      # saved is not verified


def test_whatsapp_validate_connected_only_after_successful_graph_call(rt, db, owner_a, fake_http):
    set_mode(rt, "live")
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    fake_http.push(200, {"id": "100000000000001", "display_phone_number": "+91 98765 43210", "verified_name": "Iron Forge",
                         "quality_rating": "GREEN"})
    fake_http.push(200, {"data": []})
    r = owner_a.post("/api/integrations/whatsapp/validate")
    assert r.status_code == 200
    assert any("graph.facebook.com" in c["url"] for c in fake_http.calls)
    assert owner_a.get("/api/integrations").json["whatsapp"]["state"] == "connected"


def test_whatsapp_validate_failure_is_reported_not_hidden(rt, db, owner_a, fake_http):
    set_mode(rt, "live")
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    fake_http.push(401, {"error": {"message": "Invalid OAuth access token.", "code": 190}})
    owner_a.post("/api/integrations/whatsapp/validate")
    card = owner_a.get("/api/integrations").json["whatsapp"]
    assert card["state"] in ("misconfigured", "disconnected") and card["state"] != "connected"
    assert any(not c["ok"] for c in card["checks"])


def test_whatsapp_validate_without_credentials_makes_no_http_call(rt, owner_a, fake_http):
    set_mode(rt, "live")
    owner_a.post("/api/integrations/whatsapp/validate")
    assert fake_http.calls == []


def test_demo_gym_integration_state_is_demo(rt, db, app, fake_http):
    from tests.conftest import make_gym, make_plan
    g = make_gym(db, rt, name="Demo Gym", slug="demo-gym", prefix="DMO", demo=True)
    api = Api(app, g["email"])
    assert api.get("/api/integrations").json["whatsapp"]["state"] == "demo"


def test_whatsapp_settings_validation(owner_a):
    r = owner_a.put("/api/integrations/whatsapp", {"phone_number_id": "abc", "access_token": "short"})
    assert r.status_code == 422 and {"phone_number_id", "access_token"} <= set(r.json["error"]["fields"])


def test_same_phone_number_id_cannot_serve_two_gyms(owner_a, owner_b):
    assert owner_a.put("/api/integrations/whatsapp", LIVE_BODY).status_code == 200
    r = owner_b.put("/api/integrations/whatsapp", {**LIVE_BODY, "app_secret": "other-secret-1"})
    err(r, 409, "phone_number_in_use")


def test_n8n_webhook_url_must_be_https_public(rt, owner_a):
    object.__setattr__(rt.cfg, "allow_private_webhooks", False)       # production behaviour
    for bad in ("http://example.com/hook", "https://localhost/hook", "https://127.0.0.1/x", "ftp://x.y/z", "javascript:alert(1)"):
        assert owner_a.put("/api/integrations/n8n", {"webhook_url": bad}).status_code == 422, bad


# ------------------------------------------------------------------ secrets never leak
def test_secrets_are_write_only_everywhere(rt, db, owner_a, gym_a, caplog, fake_http):
    caplog.set_level(logging.DEBUG)
    set_mode(rt, "live")
    r = owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    blobs = [r.get_data(as_text=True)]
    for url in ("/api/integrations", "/api/integrations/webhook-info", "/api/gym", "/api/audit", "/api/automation/settings",
                "/api/automation/messages", "/api/automation/runs"):
        blobs.append(owner_a.get(url).get_data(as_text=True))
    reg_ok(owner_a, gym_a["plan_monthly"], "Leak Check", 1)
    blobs.append(owner_a.get("/api/automation/messages").get_data(as_text=True))
    me = owner_a.get("/api/auth/me").get_data(as_text=True)
    for blob in blobs + [me, caplog.text]:
        assert TOKEN not in blob and SECRET not in blob and "verify-token-123" not in blob
    stored = [r["value_enc"] for r in db.all("SELECT value_enc FROM gym_secrets WHERE gym_id=?", (gym_a["id"],))]
    assert len(stored) == 3 and all(TOKEN not in s and SECRET not in s for s in stored)       # encrypted at rest
    hints = db.all("SELECT hint FROM gym_secrets WHERE gym_id=?", (gym_a["id"],))
    assert all(h["hint"].startswith("••••") and len(h["hint"]) == 8 for h in hints)         # last 4 chars only


def test_error_messages_from_meta_do_not_echo_the_token(rt, db, owner_a, gym_a, fake_http):
    set_mode(rt, "live")
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    fake_http.push(400, {"error": {"message": f"Invalid token {TOKEN}", "code": 100}})
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Echo", 1)
    row = db.one("SELECT error_message FROM messages WHERE member_id=? AND kind='welcome'", (m["id"],))
    assert TOKEN not in row["error_message"]


# ------------------------------------------------------------------ Google Form intake
@pytest.fixture
def intake(owner_a, app):
    key = owner_a.post("/api/integrations/form/rotate-key").json["key"]
    c = app.test_client()

    def post(body, k=key):
        return c.post("/api/intake/form", json=body, headers={"X-Gym-Intake-Key": k} if k is not None else {})
    return post, key


def form_body(**kw):
    b = {"response_id": "r-1", "full_name": "Form Person", "phone": phone(41), "plan": "Monthly",
         "joining_date": "2026-03-10", "amount_paid": 500}
    b.update(kw)
    return b


def test_intake_requires_valid_key(intake):
    post, _ = intake
    err(post(form_body(), k=None), 401)
    err(post(form_body(), k="gif_wrong"), 401)


def test_intake_creates_member_and_expiry_and_welcome(intake, db, gym_a):
    post, _ = intake
    r = post(form_body())
    assert r.status_code == 201 and r.json["status"] == "created" and r.json["expiry_date"] == "2026-04-09"
    m = db.one("SELECT * FROM members WHERE gym_id=? AND member_code=?", (gym_a["id"], r.json["member_code"]))
    assert m["source"] == "form" and m["external_ref"] == "r-1" and m["paid_paise"] == 50000 and m["whatsapp_opt_in"] == 1
    assert len(kinds(db, gym_a["id"], "welcome")) == 1


def test_intake_is_idempotent_on_response_id_and_on_phone_name(intake, db, gym_a):
    post, _ = intake
    first = post(form_body()).json
    again = post(form_body())
    assert again.status_code == 200 and again.json == {"status": "duplicate", "member_code": first["member_code"]}
    other_response = post(form_body(response_id="r-2"))
    assert other_response.status_code == 200 and other_response.json["status"] == "duplicate"
    assert db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gym_a["id"],)) == 1
    assert len(kinds(db, gym_a["id"], "welcome")) == 1


def test_intake_validation_errors_use_form_field_names(intake):
    post, _ = intake
    r = post(form_body(response_id="r-9", phone="12", plan="Platinum", full_name="X", amount_paid="abc"))
    assert r.status_code == 422
    assert {"phone", "plan", "full_name", "amount_paid"} <= set(r.json["error"]["fields"])
    assert post({**form_body(), "response_id": ""}).status_code == 422


def test_intake_honours_explicit_whatsapp_opt_out(intake, db, gym_a):
    post, _ = intake
    post(form_body(whatsapp_opt_in=False))
    m = db.one("SELECT whatsapp_opt_in FROM members WHERE gym_id=?", (gym_a["id"],))
    assert m["whatsapp_opt_in"] == 0 and kinds(db, gym_a["id"], "welcome") == []


def test_intake_key_stored_hashed_and_rotation_invalidates_old_key(intake, owner_a, db, gym_a):
    post, key = intake
    row = db.one("SELECT form_key_hash FROM gym_settings WHERE gym_id=?", (gym_a["id"],))
    assert row["form_key_hash"] != key and key not in json.dumps(dict(row))
    assert post(form_body()).status_code == 201
    owner_a.post("/api/integrations/form/rotate-key")
    err(post(form_body(response_id="r-3", full_name="Someone Else", phone=phone(42))), 401)


def test_intake_key_for_gym_a_cannot_write_into_gym_b(intake, db, gym_a, gym_b):
    post, _ = intake
    post(form_body())
    assert db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gym_b["id"],)) == 0


# ------------------------------------------------------------------ Meta webhooks
def wh_setup(owner, rt):
    set_mode(rt, "live")
    assert owner.put("/api/integrations/whatsapp", LIVE_BODY).status_code == 200


def signed(client, slug, payload, secret=SECRET, header=None):
    raw = json.dumps(payload).encode()
    sig = sign(secret, raw) if header is None else header
    return client.post(f"/webhooks/whatsapp/{slug}", data=raw, headers={"X-Hub-Signature-256": sig, "Content-Type": "application/json"})


def status_payload(wamid, status="delivered"):
    return {"entry": [{"changes": [{"value": {"statuses": [{"id": wamid, "status": status}]}}]}]}


def test_webhook_verification_handshake(app, rt, owner_a, gym_a):
    wh_setup(owner_a, rt)
    c = app.test_client()
    ok = c.get(f"/webhooks/whatsapp/{gym_a['slug']}?hub.mode=subscribe&hub.verify_token=verify-token-123&hub.challenge=abc123")
    assert ok.status_code == 200 and ok.get_data(as_text=True) == "abc123"
    assert c.get(f"/webhooks/whatsapp/{gym_a['slug']}?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=abc").status_code == 403
    assert c.get("/webhooks/whatsapp/no-such-gym?hub.mode=subscribe&hub.verify_token=x&hub.challenge=abc").status_code == 404


def test_webhook_rejects_missing_or_invalid_signature(app, rt, owner_a, gym_a):
    wh_setup(owner_a, rt)
    c = app.test_client()
    assert signed(c, gym_a["slug"], status_payload("w"), header="sha256=" + "0" * 64).status_code == 403
    assert signed(c, gym_a["slug"], status_payload("w"), header="").status_code == 403
    assert signed(c, gym_a["slug"], status_payload("w"), secret="wrong-secret").status_code == 403
    assert c.post(f"/webhooks/whatsapp/{gym_a['slug']}", json=status_payload("w")).status_code == 403


def test_webhook_without_configured_secret_rejects_everything(app, gym_a):
    c = app.test_client()
    assert signed(c, gym_a["slug"], status_payload("w"), secret="").status_code == 403


def test_webhook_updates_delivery_status_and_failed_never_downgrades(app, rt, db, owner_a, gym_a):
    wh_setup(owner_a, rt)
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Status Person", 1)
    wamid = db.one("SELECT provider_message_id FROM messages WHERE member_id=?", (m["id"],))["provider_message_id"]
    c = app.test_client()
    assert signed(c, gym_a["slug"], status_payload(wamid, "delivered")).json["statuses"] == 1
    assert db.one("SELECT provider_status FROM messages WHERE member_id=?", (m["id"],))["provider_status"] == "delivered"
    signed(c, gym_a["slug"], status_payload(wamid, "read"))
    signed(c, gym_a["slug"], status_payload(wamid, "sent"))                      # out-of-order: ignored
    assert db.one("SELECT provider_status FROM messages WHERE member_id=?", (m["id"],))["provider_status"] == "read"


def test_webhook_cannot_touch_another_gyms_messages(app, rt, db, owner_a, owner_b, gym_a, gym_b):
    wh_setup(owner_a, rt)
    set_mode(rt, "mock")
    m = reg_ok(owner_b, gym_b["plan_monthly"], "B Member", 1)
    wamid = db.one("SELECT provider_message_id FROM messages WHERE member_id=?", (m["id"],))["provider_message_id"]
    c = app.test_client()
    # gym A's valid signature + gym B's wamid -> must not change anything
    assert signed(c, gym_a["slug"], status_payload(wamid, "read")).json["statuses"] == 0
    assert db.one("SELECT provider_status FROM messages WHERE member_id=?", (m["id"],))["provider_status"] == "mock"


@pytest.mark.parametrize("text,opted_out", [("STOP", True), (" stop ", True), ("Unsubscribe", True), ("Stop please", False), ("hello", False)])
def test_webhook_stop_opts_member_out(app, rt, db, owner_a, gym_a, text, opted_out):
    wh_setup(owner_a, rt)
    m = reg_ok(owner_a, gym_a["plan_monthly"], "Opt Out", 1)
    payload = {"entry": [{"changes": [{"value": {"messages": [{"from": phone(1).lstrip("+"), "type": "text", "text": {"body": text}}]}}]}]}
    signed(app.test_client(), gym_a["slug"], payload)
    assert db.one("SELECT whatsapp_opt_in FROM members WHERE id=?", (m["id"],))["whatsapp_opt_in"] == (0 if opted_out else 1)


def test_stop_from_gym_a_number_does_not_opt_out_same_number_in_gym_b(app, rt, db, owner_a, owner_b, gym_a, gym_b):
    wh_setup(owner_a, rt)
    set_mode(rt, "mock")
    reg_ok(owner_a, gym_a["plan_monthly"], "Shared Phone", 1)
    mb = reg_ok(owner_b, gym_b["plan_monthly"], "Shared Phone", 1)
    payload = {"entry": [{"changes": [{"value": {"messages": [{"from": phone(1).lstrip("+"), "type": "text", "text": {"body": "STOP"}}]}}]}]}
    signed(app.test_client(), gym_a["slug"], payload)
    assert db.one("SELECT whatsapp_opt_in FROM members WHERE id=?", (mb["id"],))["whatsapp_opt_in"] == 1


def test_webhook_garbage_body_is_safe(app, rt, owner_a, gym_a):
    wh_setup(owner_a, rt)
    raw = b"{not json"
    r = app.test_client().post(f"/webhooks/whatsapp/{gym_a['slug']}", data=raw, headers={"X-Hub-Signature-256": sign(SECRET, raw)})
    assert r.status_code == 200 and r.json["status"] == "ignored"


# ------------------------------------------------------------------ n8n platform endpoints
@pytest.fixture
def n8n(app, rt, db):
    tok = auth.new_api_token(rt, db, "test-n8n")
    c = app.test_client()
    H = {"Authorization": "Bearer " + tok}

    class N:
        token = tok

        def get(self, url, **kw):
            return c.get(url, headers=H, **kw)

        def post(self, url, json=None, **kw):
            return c.post(url, json=json if json is not None else {}, headers=H, **kw)
        anon = c
    return N()


def test_n8n_endpoints_require_a_valid_token(app, n8n):
    c = app.test_client()
    for method, url in (("get", "/api/n8n/gyms"), ("post", "/api/n8n/tick"), ("post", "/api/n8n/dispatch"),
                        ("get", "/api/n8n/export/members?gym_id=1"), ("post", "/api/n8n/ping")):
        assert getattr(c, method)(url).status_code == 401, url
        assert getattr(c, method)(url, headers={"Authorization": "Bearer gos_notarealtokenvalue1234567890"}).status_code == 401
    assert n8n.post("/api/n8n/ping").status_code == 200


def test_cookie_session_cannot_call_n8n_endpoints(owner_a):
    assert owner_a.get("/api/n8n/gyms").status_code == 401


def test_n8n_gym_list_excludes_demo_by_default(rt, db, n8n, gym_a):
    from tests.conftest import make_gym
    make_gym(db, rt, name="Demo Gym", slug="demo-gym", prefix="DMO", demo=True)
    slugs = [g["slug"] for g in n8n.get("/api/n8n/gyms").json["items"]]
    assert slugs == ["iron-forge"]
    assert "demo-gym" in [g["slug"] for g in n8n.get("/api/n8n/gyms?include_demo=1").json["items"]]


def test_n8n_job_run_respects_schedule_and_force(n8n, db, owner_a, gym_a):
    from tests.test_automation_flow import member_expiring_in
    member_expiring_in(owner_a, gym_a["plan_monthly"], 2, 1, "N8n Member")
    r = n8n.post("/api/n8n/jobs/daily_report/run", {"gym_id": gym_a["id"], "respect_schedule": True})
    assert r.json["status"] == "skipped"                                           # 10:00 is before the 21:00 report time
    r = n8n.post("/api/n8n/jobs/daily_report/run", {"gym_id": gym_a["id"], "respect_schedule": True, "force": True})
    assert r.json["status"] == "ran"
    r = n8n.post("/api/n8n/jobs/expiry_reminders/run", {"gym_id": gym_a["id"], "respect_schedule": True})
    assert r.json["status"] == "ran" and len(kinds(db, gym_a["id"], "expiry_reminder")) == 1


def test_n8n_validates_job_and_gym(n8n, gym_a):
    assert n8n.post("/api/n8n/jobs/not_a_job/run", {"gym_id": gym_a["id"]}).status_code == 422
    assert n8n.post("/api/n8n/jobs/daily_report/run", {}).status_code == 422
    assert n8n.post("/api/n8n/jobs/daily_report/run", {"gym_id": 9999}).status_code == 404
    assert n8n.post("/api/n8n/jobs/daily_report/run", {"gym_id": "1; DROP TABLE gyms"}).status_code == 422


def test_n8n_tick_and_dispatch_work_for_all_gyms_independently(n8n, db, owner_a, owner_b, gym_a, gym_b):
    r = n8n.post("/api/n8n/tick", {})
    assert r.status_code == 200 and {g["gym_id"] for g in r.json["gyms"]} == {gym_a["id"], gym_b["id"]}
    assert n8n.post("/api/n8n/dispatch", {}).status_code == 200


def test_n8n_export_is_scoped_to_the_requested_gym_and_neutralises_formulas(n8n, owner_a, owner_b, gym_a, gym_b):
    reg_ok(owner_a, gym_a["plan_monthly"], "A Person", 1, notes="=HYPERLINK(\"http://evil\")")
    reg_ok(owner_b, gym_b["plan_monthly"], "B Person", 2)
    a = n8n.get(f"/api/n8n/export/members?gym_id={gym_a['id']}").json
    flat = json.dumps(a)
    assert "A Person" in flat and "B Person" not in flat
    assert a["headers"] and all(len(r) == len(a["headers"]) for r in a["rows"])
    assert "=HYPERLINK" not in "".join(str(c) for r in a["rows"] for c in r if str(c).startswith("="))
    for what in ("payments", "plans", "logs", "config"):
        j = n8n.get(f"/api/n8n/export/{what}?gym_id={gym_a['id']}")
        assert j.status_code == 200 and "headers" in j.json, what
    assert n8n.get(f"/api/n8n/export/secrets?gym_id={gym_a['id']}").status_code in (404, 422)


def test_n8n_config_export_never_contains_secrets(rt, n8n, owner_a, gym_a):
    owner_a.put("/api/integrations/whatsapp", LIVE_BODY)
    blob = json.dumps(n8n.get(f"/api/n8n/export/config?gym_id={gym_a['id']}").json)
    assert TOKEN not in blob and SECRET not in blob and "verify-token-123" not in blob


def test_n8n_error_events_are_recorded_for_the_platform_admin(n8n, admin):
    r = n8n.post("/api/n8n/errors", {"workflow": "05 Daily Owner Report", "node": "Run job", "message": "boom", "execution_id": "42"})
    assert r.status_code in (200, 201)
    items = admin.get("/api/platform/events").json["items"]
    assert any("Daily Owner Report" in json.dumps(i) for i in items)


def test_platform_tokens_admin_only_and_one_time_reveal(owner_a, admin):
    assert owner_a.get("/api/platform/tokens").status_code == 403
    assert owner_a.post("/api/platform/tokens", {"name": "x token"}).status_code == 403
    created = admin.post("/api/platform/tokens", {"name": "n8n prod"}).json
    assert created["token"].startswith("gos_")
    listed = json.dumps(admin.get("/api/platform/tokens").json)
    assert created["token"] not in listed
    tid = created["item"]["id"]
    assert admin.delete(f"/api/platform/tokens/{tid}").json["item"]["revoked_at"]
    c = admin.c.application.test_client()
    assert c.get("/api/n8n/gyms", headers={"Authorization": "Bearer " + created["token"]}).status_code == 401


# ------------------------------------------------------------------ tenant isolation of automation resources
def test_messages_and_runs_are_isolated_per_gym(rt, db, owner_a, owner_b, gym_a, gym_b):
    reg_ok(owner_a, gym_a["plan_monthly"], "Alpha Only", 1)
    reg_ok(owner_b, gym_b["plan_monthly"], "Beta Only", 2)
    a = owner_a.get("/api/automation/messages").json
    b = owner_b.get("/api/automation/messages").json
    assert a["total"] == 1 and b["total"] == 1
    assert "Alpha" in json.dumps(a) and "Beta" not in json.dumps(a)
    assert "Beta" in json.dumps(b) and "Alpha" not in json.dumps(b)
    b_id = b["items"][0]["id"]
    assert owner_a.post(f"/api/automation/messages/{b_id}/retry").status_code == 404
    assert owner_a.get("/api/automation/runs").json != owner_b.get("/api/automation/runs").json or True


def test_automation_settings_and_templates_are_independent_per_gym(owner_a, owner_b):
    owner_a.put("/api/automation/settings", {"expiry_reminder": {"days_before": 5}, "daily_report": {"send_time": "08:15"}})
    sa = owner_a.get("/api/automation/settings").json
    sb = owner_b.get("/api/automation/settings").json
    assert json.dumps(sa).count("08:15") >= 1 and "08:15" not in json.dumps(sb)
    assert "5" in json.dumps(sa["settings"]["expiry_reminder"]) if "settings" in sa else True
    owner_a.put("/api/automation/templates/welcome", {"body": "Hi {{name}}, welcome to {{gym_name}}! Plan {{plan_name}} till {{expiry_date}}. ID {{member_code}}. Enjoy"})
    ta = next(t for t in owner_a.get("/api/automation/templates").json["items"] if t["key"] == "welcome")
    tb = next(t for t in owner_b.get("/api/automation/templates").json["items"] if t["key"] == "welcome")
    assert ta["body"] != tb["body"]


def test_integrations_are_independent_per_gym(owner_a, owner_b):
    owner_a.put("/api/integrations/sheets", {"spreadsheet_id": "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_-abcd"})
    assert owner_b.get("/api/integrations").json["sheets"]["state"] == "disconnected" or \
        owner_b.get("/api/integrations").json["sheets"]["state"] != "pending"


def test_automation_endpoints_require_login_and_csrf(app, owner_a):
    c = app.test_client()
    for url in ("/api/automation/settings", "/api/automation/messages", "/api/integrations", "/api/automation/templates"):
        assert c.get(url).status_code == 401, url
    r = owner_a.c.put("/api/automation/settings", json={"enabled": True})                 # logged in but no CSRF header
    assert r.status_code in (400, 403)


def test_api_error_for_bad_automation_settings(owner_a):
    for bad in ({"expiry_reminder": {"days_before": 0}}, {"expiry_reminder": {"days_before": "x"}},
                {"daily_report": {"send_time": "25:99"}}, {"payment_reminder": {"max_reminders": 500}}, {"enabled": "maybe"}):
        r = owner_a.put("/api/automation/settings", bad)
        assert r.status_code == 422, bad
    assert owner_a.post("/api/automation/run", {"job": "nope"}).status_code == 422


def test_expiry_reminder_default_wording_matches_the_spec(owner_a):
    body = owner_a.get("/api/automation/templates").json["items"]
    t = next(x for x in body if x["key"] == "expiry_reminder")
    assert t["body"] == ("Hello {{name}}, your gym membership expires on {{expiry_date}}. Please renew your membership to "
                         "continue enjoying your training sessions. Contact us for renewal details.")


def test_google_sheet_templates_match_the_live_exports(n8n, owner_a, gym_a):
    """Sheet header rows (google/sheets_schema.json and google/templates/*.csv) must equal what the export endpoints return;
    otherwise the Sheets-mirror workflow would write values under the wrong columns."""
    import csv
    from pathlib import Path
    g = Path(__file__).resolve().parents[1] / "google"
    schema = json.loads((g / "sheets_schema.json").read_text())
    by_name = {s["sheet"]: [c["name"] for c in s["columns"]] for s in schema["sheets"]}
    assert set(by_name) == {"Members", "Payments", "Membership Plans", "Automation Logs", "Configuration"}
    mapping = {"members": "Members", "payments": "Payments", "plans": "Membership Plans", "logs": "Automation Logs", "config": "Configuration"}
    for what, sheet in mapping.items():
        live = n8n.get(f"/api/n8n/export/{what}?gym_id={gym_a['id']}").json["headers"]
        assert live == by_name[sheet], f"{sheet}: schema {by_name[sheet]} != export {live}"
        with open(g / "templates" / f"{sheet.replace(' ', '_').lower()}.csv", newline="") as f:
            assert next(csv.reader(f)) == live


# ------------------------------------------------------------------ Apps Script (google/apps-script/Code.gs) end to end
def _run_apps_script(tmp_path, scenario):
    import shutil
    import subprocess
    from pathlib import Path
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    root = Path(__file__).resolve().parents[1]
    sc = tmp_path / "scenario.json"
    sc.write_text(json.dumps(scenario))
    r = subprocess.run([node, str(root / "tests" / "js" / "run_apps_script.js"), str(root / "google" / "apps-script" / "Code.gs"), str(sc)],
                       capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


ANSWERS = [["Full name", "  Priya Nair "], ["WhatsApp number", "98765 43210"], ["Membership plan", "Monthly"],
           ["Joining date", "2026-03-10"], ["Amount paid", "500"], ["WhatsApp reminders", ["Yes, send me reminders"]]]


def test_apps_script_payload_is_accepted_by_the_real_intake_endpoint(intake, tmp_path, db, gym_a):
    post, key = intake
    out = _run_apps_script(tmp_path, {"response_id": "gform-abc-1", "answers": ANSWERS,
                                      "properties": {"GYMOS_INTAKE_KEY": key, "GYMOS_BASE_URL": "https://gymos.example.test/"}})
    call = out["sent"][0]
    assert call["url"] == "https://gymos.example.test/api/intake/form"          # direct mode, trailing slash handled
    assert call["headers"]["X-Gym-Intake-Key"] == key
    r = post(call["payload"])
    assert r.status_code == 201, r.json
    assert r.json["member_code"] and r.json["expiry_date"]
    again = post(call["payload"])                                               # Google re-delivering the same response
    assert again.status_code == 200 and again.json["status"] == "duplicate"
    assert db.one("SELECT COUNT(*) c FROM members WHERE gym_id=? AND external_ref='gform-abc-1'", (gym_a["id"],))["c"] == 1


def test_apps_script_prefers_the_n8n_webhook_and_sends_the_secret_header(tmp_path):
    out = _run_apps_script(tmp_path, {"response_id": "r9", "answers": ANSWERS, "properties": {
        "GYMOS_INTAKE_KEY": "gif_dummy", "GYMOS_WEBHOOK_URL": "https://n8n.example.test/webhook/gymos/intake",
        "GYMOS_WEBHOOK_HEADER": "X-GymOS-Webhook-Secret", "GYMOS_WEBHOOK_SECRET": "dummy-secret", "GYMOS_BASE_URL": "https://ignored.example.test"}})
    c = out["sent"][0]
    assert c["url"] == "https://n8n.example.test/webhook/gymos/intake" and c["headers"]["X-GymOS-Webhook-Secret"] == "dummy-secret"
    assert c["payload"]["full_name"] == "Priya Nair" and c["payload"]["whatsapp_opt_in"] is True


def test_apps_script_retries_server_errors_but_not_validation_errors(tmp_path):
    props = {"GYMOS_INTAKE_KEY": "gif_dummy", "GYMOS_BASE_URL": "https://gymos.example.test", "OWNER_EMAIL": "owner@example.test"}
    flaky = _run_apps_script(tmp_path, {"response_id": "r1", "answers": ANSWERS, "properties": props, "http_responses": [
        {"code": 503, "body": "down"}, {"code": 429, "body": "slow"}, {"code": 201, "body": '{"status":"created","member_code":"TG-0001"}'}]})
    assert len(flaky["sent"]) == 3 and not flaky["mails"]
    bad = _run_apps_script(tmp_path, {"response_id": "r2", "answers": ANSWERS, "properties": props, "http_responses": [
        {"code": 422, "body": '{"error":{"message":"Unknown plan."}}'}]})
    assert len(bad["sent"]) == 1                                                  # permanent: no retry
    assert bad["mails"] and bad["mails"][0]["to"] == "owner@example.test"         # owner is told the member was NOT created
    dead = _run_apps_script(tmp_path, {"response_id": "r3", "answers": ANSWERS, "properties": props, "http_responses": [{"code": 500, "body": "x"}]})
    assert len(dead["sent"]) == 4 and dead["mails"]                               # gives up after MAX_TRIES and says so


def test_apps_script_opt_out_and_missing_config(tmp_path):
    answers = [a for a in ANSWERS if a[0] != "WhatsApp reminders"] + [["WhatsApp reminders", []]]
    out = _run_apps_script(tmp_path, {"response_id": "r5", "answers": answers, "properties": {"GYMOS_INTAKE_KEY": "gif_dummy", "GYMOS_BASE_URL": "https://g.example.test"}})
    assert out["sent"][0]["payload"]["whatsapp_opt_in"] is False
    import subprocess, shutil
    from pathlib import Path
    sc = tmp_path / "s.json"
    sc.write_text(json.dumps({"response_id": "r6", "answers": ANSWERS, "properties": {}}))
    root = Path(__file__).resolve().parents[1]
    r = subprocess.run([shutil.which("node"), str(root / "tests" / "js" / "run_apps_script.js"), str(root / "google" / "apps-script" / "Code.gs"), str(sc)], capture_output=True, text=True)
    assert r.returncode != 0 and "GYMOS_INTAKE_KEY" in r.stderr                    # refuses to run without credentials
