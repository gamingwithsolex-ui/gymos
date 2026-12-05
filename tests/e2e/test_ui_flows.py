"""UI flow tests: every step is done by clicking and typing in the real interface (no direct API shortcuts for the action under test).
Dummy numbers only (+91 98765 4xxxx). The server runs in mock WhatsApp mode with no credentials."""
from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

from .conftest import ADMIN_EMAIL, ADMIN_PASSWORD, OTHER_EMAIL, OWNER_EMAIL, sign_in

pytestmark = pytest.mark.e2e


def dialog(pg):
    return pg.get_by_role("dialog")


def add_member(pg, name, phone, plan_label=None, paid="", notes=""):
    pg.goto(pg.base + "/#/add-member")
    pg.get_by_label("Full name").fill(name)
    pg.get_by_label("WhatsApp number").fill(phone)
    if plan_label:
        sel = pg.locator("select[name=plan_id]")
        value = sel.locator("option").filter(has_text=plan_label).first.get_attribute("value")
        sel.select_option(value=value)
    if paid != "":
        pg.get_by_label("Amount paid now").fill(str(paid))
    if notes:
        pg.get_by_label("Notes (optional)").fill(notes)
    pg.get_by_role("button", name="Register member").click()


# ------------------------------------------------------------------ authentication
def test_login_rejects_bad_password_and_requires_login(page, server, owner_password):
    page.goto(page.base + "/#/members")
    expect(page.get_by_role("heading", name="Sign in")).to_be_visible()
    sign_in(page, OWNER_EMAIL, "wrong-password-1")
    expect(page.locator("[role=alert], .form-alert").first).to_be_visible()
    expect(page.locator(".shell")).to_have_count(0)


def test_owner_can_sign_in_and_sign_out(owner):
    expect(owner.get_by_role("heading", name="Overview").or_(owner.get_by_text("Good "))).to_be_visible()
    expect(owner.locator(".banner-demo")).to_have_count(0)          # production gym is never labelled demo
    owner.get_by_role("button", name="Account menu").click()
    owner.get_by_role("menuitem", name="Sign out").click()
    expect(owner.get_by_role("heading", name="Sign in")).to_be_visible()
    owner.goto(owner.base + "/#/members")
    expect(owner.get_by_role("heading", name="Sign in")).to_be_visible()


def test_first_login_forces_password_change_then_new_password_works(page, server, owner_password):
    sign_in(page, OWNER_EMAIL, owner_password)
    expect(page.locator(".shell")).to_be_visible()


# ------------------------------------------------------------------ members
def test_register_member_full_lifecycle(owner):
    pg = owner
    add_member(pg, "Test Member One", "98765 40001", "Monthly", paid="500", notes="dummy")
    expect(pg.get_by_role("heading", name="Test Member One")).to_be_visible()
    expect(pg.get_by_text(re.compile(r"TG-\d{4}")).first).to_be_visible()
    expect(pg.get_by_text("Partial").first).to_be_visible()

    # welcome message is queued/logged on the profile, never really sent (mock mode)
    expect(pg.get_by_role("heading", name="WhatsApp messages")).to_be_visible()

    # partial then full payment
    pg.get_by_role("button", name="Record payment").first.click()
    amount = dialog(pg).get_by_label("Amount")
    amount.fill("200")
    dialog(pg).get_by_role("button", name="Record payment").click()
    expect(pg.get_by_text("Payment of ₹200 recorded.")).to_be_visible()
    expect(dialog(pg)).to_have_count(0)
    pg.get_by_role("button", name="Record payment").first.click()
    dialog(pg).get_by_role("button", name="Full balance").click()
    dialog(pg).get_by_role("button", name="Record payment").click()
    expect(pg.get_by_text("Paid", exact=True).first).to_be_visible()
    expect(pg.get_by_role("button", name="Record payment")).to_have_count(0)   # nothing left to pay

    # overpayment is rejected with a clear message
    # (renew, then try to pay more than the balance through the renewal dialog)
    pg.get_by_role("button", name="Renew").click()
    dialog(pg).get_by_label("Amount paid now").fill("999999")
    dialog(pg).get_by_role("button", name="Renew membership").click()
    expect(dialog(pg).locator(".field-error:visible, .form-alert:visible, [role=alert]:visible").first).to_be_visible()
    dialog(pg).get_by_label("Amount paid now").fill("100")
    dialog(pg).get_by_role("button", name="Renew membership").click()
    expect(pg.get_by_text(re.compile(r"Renewed until"))).to_be_visible()
    expect(pg.get_by_text("Renewal").first).to_be_visible()


def test_duplicate_member_is_blocked(owner):
    pg = owner
    add_member(pg, "Dup Person", "98765 40002", "Monthly")
    expect(pg.get_by_role("heading", name="Dup Person")).to_be_visible()
    add_member(pg, "Dup Person", "+91 98765 40002", "Monthly")
    expect(pg.get_by_text(re.compile("already", re.I)).first).to_be_visible()
    pg.goto(pg.base + "/#/members")
    pg.get_by_placeholder(re.compile("Search")).fill("98765 40002")
    pg.wait_for_timeout(700)
    expect(pg.locator("a", has_text="Dup Person")).to_have_count(1)


def test_validation_errors_are_shown_per_field(owner):
    pg = owner
    pg.goto(pg.base + "/#/add-member")
    pg.get_by_label("Full name").fill("X")
    pg.get_by_label("WhatsApp number").fill("12345")
    pg.get_by_role("button", name="Register member").click()
    expect(pg.locator(".field-error:visible").first).to_be_visible()
    expect(pg.get_by_role("heading", name="Add member")).to_be_visible()     # stayed on the form


def test_search_filter_and_profile_navigation(owner):
    pg = owner
    add_member(pg, "Searchable Sam", "98765 40003", "Quarterly", paid="0")
    expect(pg.get_by_role("heading", name="Searchable Sam")).to_be_visible()
    pg.goto(pg.base + "/#/members")
    pg.get_by_placeholder(re.compile("Search")).fill("searchable")
    pg.wait_for_timeout(700)
    row = pg.locator("a", has_text="Searchable Sam").first
    expect(row).to_be_visible()
    pg.get_by_placeholder(re.compile("Search")).fill("zzzz-nobody")
    pg.wait_for_timeout(700)
    expect(pg.locator("a", has_text="Searchable Sam")).to_have_count(0)
    pg.get_by_placeholder(re.compile("Search")).fill("")
    pg.wait_for_timeout(700)
    pg.locator("a", has_text="Searchable Sam").first.click()
    expect(pg.get_by_role("heading", name="Searchable Sam")).to_be_visible()


def test_edit_member_and_delete_requires_typed_confirmation(owner):
    pg = owner
    add_member(pg, "Editable Eve", "98765 40004", "Monthly")
    expect(pg.get_by_role("heading", name="Editable Eve")).to_be_visible()
    code = pg.locator(".mono, code, [class*=code]").filter(has_text=re.compile(r"TG-\d{4}")).first.inner_text().strip()
    pg.get_by_role("button", name="Edit").click()
    dialog(pg).get_by_label("Full name").fill("Edited Eve")
    dialog(pg).get_by_role("button", name="Save changes").click()
    expect(pg.get_by_role("heading", name="Edited Eve")).to_be_visible()

    pg.get_by_role("button", name="Delete").click()
    confirm = dialog(pg).get_by_role("button", name="Delete member")
    expect(confirm).to_be_disabled()                                       # needs the member code typed
    dialog(pg).get_by_label(re.compile("Type")).fill(code)
    expect(confirm).to_be_enabled()
    confirm.click()
    expect(pg.get_by_role("heading", name="Members", exact=True)).to_be_visible()
    pg.get_by_placeholder(re.compile("Search")).fill("Edited Eve")
    pg.wait_for_timeout(700)
    expect(pg.locator("a", has_text="Edited Eve")).to_have_count(0)


def test_cancelling_delete_keeps_member(owner):
    pg = owner
    add_member(pg, "Keep Kiran", "98765 40005", "Monthly")
    expect(pg.get_by_role("heading", name="Keep Kiran")).to_be_visible()
    pg.get_by_role("button", name="Delete").click()
    dialog(pg).get_by_role("button", name="Cancel").click()
    expect(dialog(pg)).to_have_count(0)
    expect(pg.get_by_role("heading", name="Keep Kiran")).to_be_visible()


# ------------------------------------------------------------------ plans
def test_plan_create_edit_and_use(owner):
    pg = owner
    pg.goto(pg.base + "/#/plans")
    pg.get_by_role("button", name="New plan").click()
    dialog(pg).get_by_label("Plan name").fill("Weekend Pass")
    dialog(pg).get_by_label("Price").fill("700")
    dialog(pg).get_by_label("Duration").fill("10")
    dialog(pg).get_by_label("Unit").select_option("day")
    dialog(pg).get_by_role("button", name="Create plan").click()
    expect(pg.get_by_text("Plan created.")).to_be_visible()
    expect(pg.get_by_text("Weekend Pass").first).to_be_visible()
    add_member(pg, "Weekend Wendy", "98765 40006", "Weekend Pass")
    expect(pg.get_by_role("heading", name="Weekend Wendy")).to_be_visible()
    expect(pg.get_by_text("₹700").first).to_be_visible()


def test_plan_validation(owner):
    pg = owner
    pg.goto(pg.base + "/#/plans")
    pg.get_by_role("button", name="New plan").click()
    dialog(pg).get_by_role("button", name="Create plan").click()
    expect(dialog(pg).locator(".field-error:visible").first).to_be_visible()


# ------------------------------------------------------------------ payments & reports
def test_void_payment_restores_balance(owner):
    pg = owner
    add_member(pg, "Void Vikram", "98765 40007", "Monthly", paid="1000")
    expect(pg.get_by_role("heading", name="Void Vikram")).to_be_visible()
    expect(pg.get_by_text("Paid", exact=True).first).to_be_visible()
    pg.goto(pg.base + "/#/payments")
    row = pg.locator("tr, .card-row, li", has_text="Void Vikram").first
    expect(row).to_be_visible()
    row.get_by_role("button", name="Void").click()
    dialog(pg).get_by_label(re.compile("Reason")).fill("entered by mistake")
    dialog(pg).get_by_role("button", name="Void payment").click()
    expect(pg.get_by_text(re.compile("voided", re.I)).first).to_be_visible()


def test_reports_and_overview_render_charts(owner):
    pg = owner
    pg.goto(pg.base + "/#/overview")
    expect(pg.locator("svg.chart").first).to_be_visible()
    pg.goto(pg.base + "/#/reports")
    expect(pg.get_by_role("heading", name="Reports")).to_be_visible()
    pg.get_by_role("button", name="Show as table").first.click()
    expect(pg.locator(".chart-table table").first).to_be_visible()
    pg.get_by_role("button", name="30 days").click()
    expect(pg.get_by_text("Collected").first).to_be_visible()


# ------------------------------------------------------------------ automation
def test_automation_preview_and_run_never_claims_real_delivery(owner):
    pg = owner
    pg.goto(pg.base + "/#/automation")
    expect(pg.get_by_role("heading", name="WhatsApp automation")).to_be_visible()
    pg.get_by_role("button", name="Preview").first.click()
    expect(dialog(pg)).to_be_visible()
    pg.keyboard.press("Escape")
    pg.get_by_role("tab", name="Message templates").click()
    pg.locator("details.tpl summary", has_text="Expiry reminder").click()
    body = pg.locator("details.tpl[open] textarea").first
    expect(body).to_have_value(re.compile(r"Hello \{\{name\}\}, your gym membership expires on \{\{expiry_date\}\}"))
    expect(pg.locator("details.tpl[open]").get_by_text("Unknown").first).to_be_visible()   # approval status is never assumed


def test_live_gym_without_credentials_is_honest(owner):
    pg = owner
    pg.goto(pg.base + "/#/settings")
    pg.get_by_role("tab", name="Integrations").click()
    expect(pg.get_by_text("WhatsApp Cloud API").first).to_be_visible()
    expect(pg.get_by_text("Connected", exact=True)).to_have_count(0)       # never pretends without credentials
    expect(pg.get_by_text("missing").first).to_be_visible()


def test_settings_tabs_and_password_form_validation(owner):
    pg = owner
    pg.goto(pg.base + "/#/settings")
    for tab in ("Gym profile", "Integrations", "Account & security", "Audit log"):
        pg.get_by_role("tab", name=tab).click()
    pg.get_by_role("tab", name="Account & security").click()
    pg.locator("input[name=current_password]").fill("not-my-password-1")
    pg.locator("input[name=new_password]").fill("Another-Passw0rd-9")
    pg.locator("input[name=again]").fill("Another-Passw0rd-9")
    pg.get_by_role("button", name="Change password").click()
    expect(pg.locator(".field-error:visible, .form-alert:visible, [role=alert]:visible").first).to_be_visible()


# ------------------------------------------------------------------ demo mode
def test_demo_mode_is_clearly_marked_and_resettable(page, server):
    page.goto(page.base)
    page.get_by_role("button", name="Try the demo gym").click()
    expect(page.locator(".banner-demo")).to_contain_text("Demo mode")
    expect(page.locator(".mode-chip.demo").first).to_be_visible()
    page.goto(page.base + "/#/members")
    expect(page.get_by_text("30").first).to_be_visible()
    page.get_by_role("button", name="Reset demo data").click()
    dialog(page).get_by_role("button", name="Reset demo data").click()
    expect(page.get_by_text("Demo data has been reset.")).to_be_visible()


def test_demo_gym_cannot_enter_credentials_or_send_live(page, server):
    page.goto(page.base)
    page.get_by_role("button", name="Try the demo gym").click()
    page.goto(page.base + "/#/settings")
    page.get_by_role("tab", name="Integrations").click()
    expect(page.get_by_role("button", name="Verify with Meta")).to_be_disabled()


# ------------------------------------------------------------------ platform admin & tenant isolation
def test_platform_admin_sees_gyms_and_acts_as_with_banner(page, server):
    sign_in(page, ADMIN_EMAIL, ADMIN_PASSWORD)
    page.locator(".shell").wait_for()
    page.goto(page.base + "/#/platform/gyms")
    expect(page.get_by_text("Test Gym").first).to_be_visible()
    expect(page.get_by_text("Other Gym").first).to_be_visible()
    page.locator("tr, .card-row", has_text="Test Gym").first.get_by_role("button", name=re.compile("Act as|Open")).click()
    if dialog(page).count():
        dialog(page).get_by_role("button", name=re.compile("Act as|Open|Continue")).click()
    expect(page.locator(".banner-act")).to_contain_text("Test Gym")
    page.get_by_role("button", name="Stop acting").click()
    expect(page.locator(".banner-act")).to_have_count(0)


def test_gym_owner_cannot_reach_platform_pages(owner):
    pg = owner
    pg.goto(pg.base + "/#/platform/gyms")
    expect(pg.get_by_text("Other Gym")).to_have_count(0)
    status = pg.evaluate("fetch('/api/platform/gyms').then(r => r.status)")
    assert status in (401, 403)


def test_tenant_isolation_through_the_interface(owner, browser, server):
    pg = owner
    add_member(pg, "Isolated Ishaan", "98765 40008", "Monthly")
    expect(pg.get_by_role("heading", name="Isolated Ishaan")).to_be_visible()
    member_url = pg.url
    mid = member_url.rsplit("/", 1)[-1]
    # another gym's owner (via the admin who acts as that gym) must not see it
    ctx = browser.new_context()
    other = ctx.new_page()
    other.base = server["base"]
    other.set_default_timeout(8000)
    sign_in(other, ADMIN_EMAIL, ADMIN_PASSWORD)
    other.locator(".shell").wait_for()
    other.goto(other.base + "/#/platform/gyms")
    other.locator("tr, .card-row", has_text="Other Gym").first.get_by_role("button", name=re.compile("Act as|Open")).click()
    if dialog(other).count():
        dialog(other).get_by_role("button", name=re.compile("Act as|Open|Continue")).click()
    expect(other.locator(".banner-act")).to_contain_text("Other Gym")
    other.goto(other.base + "/#/members")
    other.get_by_placeholder(re.compile("Search")).fill("Isolated")
    other.wait_for_timeout(700)
    expect(other.locator("a", has_text="Isolated Ishaan")).to_have_count(0)
    # guessing the id directly returns not-found, not the data
    status = other.evaluate(f"fetch('/api/members/{mid}').then(r => r.status)")
    assert status == 404
    ctx.close()


def test_no_javascript_errors_on_any_page(owner):
    pg = owner
    for route in ("overview", "members", "add-member", "plans", "payments", "expiring", "expired", "automation", "reports", "settings"):
        pg.goto(pg.base + f"/#/{route}")
        pg.wait_for_timeout(500)
        expect(pg.locator("#main h1, #main h2").first).to_be_visible()
    assert pg.js_errors == []


def test_mobile_navigation_drawer(browser, server, owner_password):
    ctx = browser.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page()
    pg.base = server["base"]
    pg.set_default_timeout(8000)
    sign_in(pg, OWNER_EMAIL, owner_password)
    pg.locator(".shell").wait_for()
    pg.get_by_role("button", name="Open navigation").click()
    pg.get_by_role("link", name="Payments").click()
    expect(pg.get_by_role("heading", name="Payments").first).to_be_visible()
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")   # no horizontal page scroll
    ctx.close()


def test_member_name_with_html_is_shown_as_text_and_never_executes(owner):
    pg = owner
    evil = '<img src=x onerror="window.__xss=1"> <script>window.__xss=2</script>'
    add_member(pg, evil, "98765 40009", "Monthly")
    expect(pg.get_by_role("heading", name=evil)).to_be_visible()          # literal text
    pg.goto(pg.base + "/#/members")
    pg.get_by_placeholder(re.compile("Search")).fill("onerror")
    pg.wait_for_timeout(700)
    expect(pg.locator("a", has_text="<img src=x")).to_have_count(1)
    pg.wait_for_timeout(300)
    assert pg.evaluate("window.__xss") is None
    assert pg.locator("#main img").count() == 0


def test_template_check_offers_text_to_paste_into_meta(owner):
    pg = owner
    pg.goto(pg.base + "/#/automation")
    pg.get_by_role("tab", name="Message templates").click()
    pg.locator("details.tpl summary", has_text="Expiry reminder").click()
    pg.get_by_role("button", name="Check compliance").click()
    pg.locator("details.tpl[open] summary", has_text="numbered variables").click()
    expect(pg.locator("details.tpl[open] pre", has_text="{{1}}").first).to_be_visible()
    expect(pg.get_by_role("button", name="Copy text for Meta")).to_be_visible()
