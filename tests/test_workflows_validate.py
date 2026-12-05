"""The exported n8n workflows are valid, safe to import, and only call endpoints that exist."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("validate_workflows", ROOT / "scripts" / "validate_workflows.py")
vw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vw)

FILES = sorted((ROOT / "n8n" / "workflows").glob("*.json"))
EXPECTED = {"New Member Registration", "Membership Expiry Checker", "Expiry Notification", "Payment Reminder",
            "Daily Owner Report", "Membership Renewal", "Error Monitoring"}


def load(f):
    return json.loads(f.read_text())


def test_all_required_workflows_are_exported():
    titles = {load(f)["name"].split(" ", 1)[1] for f in FILES}
    assert EXPECTED <= titles


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.name)
def test_workflow_is_valid(f):
    assert vw.validate(load(f), f.name) == []


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.name)
def test_workflow_calls_only_existing_endpoints(f, app):
    adapter = app.url_map.bind("localhost")
    for node, method, path in vw.api_paths(load(f)):
        concrete = path.replace("<x>", "gyms")
        try:
            adapter.match(concrete, method=method)
        except Exception as e:  # noqa: BLE001
            pytest.fail(f"{f.name} / {node}: {method} {path} does not match a route ({e})")


def _first_http(wf):
    return next(n for n in wf["nodes"] if n["type"].endswith("httpRequest"))


def test_validator_rejects_a_hardcoded_token():
    wf = load(FILES[2])
    wf["nodes"][3]["parameters"]["headerParameters"] = {"parameters": [{"name": "Authorization", "value": "Bearer abcdefghijklmnop123456"}]}
    assert any("bearer" in e.lower() for e in vw.validate(wf))


def test_validator_rejects_phone_numbers_and_meta_tokens():
    wf = load(FILES[2])
    wf["nodes"][0]["parameters"]["note"] = "x"
    wf["nodes"][3]["parameters"]["jsonBody"] = '{"to": "9876543210"}'
    assert any("phone" in e for e in vw.validate(wf))
    wf2 = load(FILES[2])
    wf2["nodes"][3]["parameters"]["jsonBody"] = "EAAB" + "x" * 40
    assert any("Meta access token" in e for e in vw.validate(wf2))


def test_validator_rejects_calling_meta_directly():
    wf = load(FILES[2])
    _first_http(wf)["parameters"]["url"] = "https://graph.facebook.com/v20.0/123/messages"
    assert any("GYMOS_BASE_URL" in e for e in vw.validate(wf))


def test_validator_rejects_wrong_timezone_missing_error_workflow_and_retries():
    wf = load(FILES[2])
    wf["settings"]["timezone"] = "UTC"
    del wf["settings"]["errorWorkflow"]
    n = _first_http(wf)
    n["retryOnFail"] = False
    errs = vw.validate(wf)
    assert any("timezone" in e for e in errs) and any("errorWorkflow" in e for e in errs) and any("retryOnFail" in e for e in errs)


def test_validator_rejects_broken_connections_and_real_credential_ids():
    wf = load(FILES[2])
    wf["connections"]["Get Active Gyms"]["main"][0][0]["node"] = "Nope"
    assert any("unknown node" in e for e in vw.validate(wf))
    wf2 = load(FILES[2])
    _first_http(wf2)["credentials"]["httpHeaderAuth"]["id"] = "17"
    assert any("credential id" in e for e in vw.validate(wf2))


def test_validator_rejects_unauthenticated_webhook():
    wf = copy.deepcopy(load(next(f for f in FILES if "registration" in f.name)))
    hook = next(n for n in wf["nodes"] if n["type"].endswith("webhook"))
    hook["parameters"]["authentication"] = "none"
    assert any("authentication" in e for e in vw.validate(wf))


@pytest.mark.parametrize("f", FILES, ids=lambda f: f.name)
def test_code_nodes_are_syntactically_valid_javascript(f, tmp_path):
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    for n in load(f)["nodes"]:
        if n["type"].endswith(".code"):
            src = tmp_path / "c.js"
            src.write_text("(async function(){\n" + n["parameters"]["jsCode"] + "\n})")
            r = subprocess.run([node, "--check", str(src)], capture_output=True, text=True)
            assert r.returncode == 0, f"{n['name']}: {r.stderr}"

