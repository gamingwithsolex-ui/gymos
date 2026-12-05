"""Browser tests: a real GYM OS server on a temp database, driven through the actual UI with Playwright.

Safety: GYMOS_WHATSAPP_MODE=mock and no credentials exist anywhere, so nothing can reach Meta. Phone numbers are dummies.
Run with:  pytest -m e2e tests/e2e
"""
from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ADMIN_EMAIL, ADMIN_PASSWORD = "admin@example.test", "Admin-Passw0rd-123"
OWNER_EMAIL, OWNER_NEW_PASSWORD = "asha@example.test", "Owner-Passw0rd-456"
OTHER_EMAIL = "ravi@example.test"



def pytest_collection_modifyitems(items):
    for it in items:
        if "/e2e/" in str(it.fspath).replace("\\", "/"):
            it.add_marker(pytest.mark.e2e)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _cli(env, *args) -> str:
    r = subprocess.run([sys.executable, "-m", "gymos.cli", *args], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, f"cli {args} failed: {r.stdout}\n{r.stderr}"
    return r.stdout


@pytest.fixture(scope="session")
def server(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "GYMOS_ENV": "development", "GYMOS_DB_PATH": str(tmp / "e2e.db"), "GYMOS_BASE_URL": base,
           "GYMOS_WHATSAPP_MODE": "mock", "GYMOS_DEMO_PUBLIC_LOGIN": "true", "PORT": str(port), "HOST": "127.0.0.1",
           "GYMOS_LOGIN_RATE_PER_MIN": "200", "GYMOS_RATE_LIMIT_PER_MIN": "100000", "PYTHONPATH": str(ROOT)}
    for k in list(env):
        if k.startswith(("WHATSAPP_", "META_")):
            env.pop(k)
    _cli(env, "migrate")
    out = _cli(env, "create-gym", "--name", "Test Gym", "--owner-name", "Asha Rao", "--owner-phone", "9876543210", "--owner-email", OWNER_EMAIL)
    temp_pw = re.search(r"Temporary password.*\n\s*(\S+)", out).group(1)
    out2 = _cli(env, "create-gym", "--name", "Other Gym", "--owner-name", "Ravi Nair", "--owner-phone", "9876543211", "--owner-email", OTHER_EMAIL, "--prefix", "OG")
    other_pw = re.search(r"Temporary password.*\n\s*(\S+)", out2).group(1)
    _cli(env, "create-admin", "--email", ADMIN_EMAIL, "--name", "Platform Admin", "--password", ADMIN_PASSWORD)
    _cli(env, "seed-demo")
    log = open(tmp / "server.log", "w")
    proc = subprocess.Popen([sys.executable, "wsgi.py"], cwd=ROOT, env=env, stdout=log, stderr=log)
    for _ in range(100):
        try:
            urllib.request.urlopen(base + "/api/auth/config", timeout=1)
            break
        except Exception:
            if proc.poll() is not None:
                raise RuntimeError("server exited:\n" + (tmp / "server.log").read_text())
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield {"base": base, "owner_temp_password": temp_pw, "other_temp_password": other_pw, "log": tmp / "server.log"}
    proc.terminate()
    try:
        proc.wait(5)
    except Exception:
        proc.kill()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, server):
    ctx = browser.new_context(viewport={"width": 1366, "height": 900})
    pg = ctx.new_page()
    pg.base = server["base"]
    pg.js_errors = []
    pg.on("pageerror", lambda e: pg.js_errors.append(str(e)))
    pg.set_default_timeout(8000)
    yield pg
    ctx.close()


def sign_in(pg, email, password):
    pg.goto(pg.base)
    pg.get_by_label("Email").fill(email)
    pg.get_by_label("Password").fill(password)
    pg.get_by_role("button", name="Sign in", exact=True).click()


@pytest.fixture(scope="session")
def owner_password(server, browser):
    """First sign-in forces a password change; do it once through the UI and reuse the new password."""
    ctx = browser.new_context()
    pg = ctx.new_page()
    pg.base = server["base"]
    pg.set_default_timeout(8000)
    sign_in(pg, OWNER_EMAIL, server["owner_temp_password"])
    pg.get_by_role("heading", name="Choose a new password").wait_for()
    pg.locator("input[name=current_password]").fill(server["owner_temp_password"])
    pg.locator("input[name=new_password]").fill(OWNER_NEW_PASSWORD)
    pg.locator("input[name=again]").fill(OWNER_NEW_PASSWORD)
    pg.get_by_role("button", name="Set new password").click()
    pg.locator(".shell").wait_for()
    ctx.close()
    return OWNER_NEW_PASSWORD


@pytest.fixture
def owner(page, owner_password):
    sign_in(page, OWNER_EMAIL, owner_password)
    page.locator(".shell").wait_for()
    return page
