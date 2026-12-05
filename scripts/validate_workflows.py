#!/usr/bin/env python3
"""Static validation of the exported n8n workflows (no n8n needed).

Checks: valid JSON, import-ready structure, unique node names, connections point at real nodes, Asia/Kolkata timezone,
an error workflow is configured, HTTP nodes retry, every HTTP call targets GYMOS_BASE_URL (never Meta directly),
credentials are placeholders only, and no tokens / phone numbers / emails are hardcoded.

Usage: python3 scripts/validate_workflows.py [dir]      (exit code 1 on any problem)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / "n8n" / "workflows"
REQUIRED_KEYS = ("name", "nodes", "connections", "settings")
SECRET_PATTERNS = [
    (re.compile(r"EA[A-Za-z0-9]{25,}"), "looks like a Meta access token"),
    (re.compile(r"gos_[A-Za-z0-9_-]{10,}"), "looks like a GYM OS platform token"),
    (re.compile(r"[Bb]earer\s+[A-Za-z0-9._-]{12,}"), "hardcoded bearer token"),
    (re.compile(r"(?<![\d.])(\+?91[\s-]?)?[6-9]\d{9}(?![\d.])"), "looks like a phone number"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}"), "looks like an email address"),
    (re.compile(r"[A-Fa-f0-9]{40,}"), "long hex string (secret?)"),
]
URL_RE = re.compile(r"^=\{\{\s*\$env\.GYMOS_BASE_URL\s*\}\}(/api/[A-Za-z0-9_/{}$ .\-]+)$")
PLACEHOLDER_ID = "REPLACE_AFTER_IMPORT"


def _walk_strings(obj, path=""):
    if isinstance(obj, str):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _walk_strings(v, f"{path}[{i}]")


def api_paths(wf: dict) -> list[tuple[str, str, str]]:
    """(node, METHOD, path-with-{{expr}}-replaced-by-<x>) for each HTTP node."""
    out = []
    for n in wf.get("nodes", []):
        if n.get("type", "").endswith("httpRequest"):
            m = URL_RE.match(n["parameters"].get("url", ""))
            if m:
                out.append((n["name"], n["parameters"].get("method", "GET").upper(), re.sub(r"\{\{.*?\}\}", "<x>", m.group(1))))
    return out


def validate(wf: dict, name: str = "workflow") -> list[str]:
    errs: list[str] = []
    for k in REQUIRED_KEYS:
        if k not in wf:
            errs.append(f"missing top-level key '{k}'")
    if errs:
        return errs
    nodes = wf["nodes"]
    names = [n.get("name") for n in nodes]
    if len(set(names)) != len(names):
        errs.append("duplicate node names")
    for n in nodes:
        for k in ("id", "name", "type", "typeVersion", "position", "parameters"):
            if k not in n:
                errs.append(f"node '{n.get('name')}' missing '{k}'")
    ids = [n.get("id") for n in nodes]
    if len(set(ids)) != len(ids):
        errs.append("duplicate node ids")
    nameset = set(names)
    for src, outs in wf["connections"].items():
        if src not in nameset:
            errs.append(f"connection from unknown node '{src}'")
        for branch_list in outs.values():
            for branch in branch_list:
                for link in branch or []:
                    if link["node"] not in nameset:
                        errs.append(f"connection '{src}' -> unknown node '{link['node']}'")
    s = wf["settings"]
    if s.get("timezone") != "Asia/Kolkata":
        errs.append("settings.timezone must be Asia/Kolkata")
    is_error_wf = any(n["type"].endswith("errorTrigger") for n in nodes)
    if not is_error_wf and "errorWorkflow" not in s:
        errs.append("settings.errorWorkflow not configured")
    if not any(n["type"].endswith(("scheduleTrigger", "webhook", "errorTrigger", "manualTrigger")) for n in nodes):
        errs.append("no trigger node")
    for n in nodes:
        t = n["type"]
        if t.endswith("httpRequest"):
            p = n["parameters"]
            if not URL_RE.match(p.get("url", "")):
                errs.append(f"'{n['name']}': URL must be {{{{ $env.GYMOS_BASE_URL }}}}/api/... (got {p.get('url')!r})")
            if not n.get("retryOnFail") or int(n.get("maxTries", 0)) < 2:
                errs.append(f"'{n['name']}': retryOnFail with maxTries >= 2 required")
            if p.get("authentication") != "genericCredentialType" and "/api/intake/" not in p.get("url", ""):
                errs.append(f"'{n['name']}': must use a credential, not inline headers")
        if t.endswith("webhook") and n["parameters"].get("authentication") in (None, "none"):
            errs.append(f"'{n['name']}': webhook must require authentication")
        for cred in (n.get("credentials") or {}).values():
            if cred.get("id") != PLACEHOLDER_ID:
                errs.append(f"'{n['name']}': credential id must be {PLACEHOLDER_ID}")
        if "scheduleTrigger" in t:
            if "timezone" in n["parameters"]:
                errs.append(f"'{n['name']}': set the timezone on the workflow, not the node")
    for path, text in _walk_strings(wf):
        if ".typeVersion" in path:
            continue
        if text.startswith("=") and "$env." in text and not re.search(r"[A-Za-z0-9]{25,}", text.replace("GYMOS_BASE_URL", "")):
            pass
        for rx, why in SECRET_PATTERNS:
            for m in rx.finditer(text):
                hit = m.group(0)
                if rx.pattern.startswith("[A-Za-z0-9._%+-]+@") and hit.endswith(("@example.com", "@example.test")):
                    continue
                if "sticky" in path.lower():
                    continue
                if rx.pattern.startswith("(?<![") and path.endswith("jsCode"):
                    continue
                errs.append(f"{path}: {why}: {hit[:24]}")
    return errs


def main(argv: list[str]) -> int:
    folder = Path(argv[1]) if len(argv) > 1 else DEFAULT_DIR
    files = sorted(folder.glob("*.json"))
    if not files:
        print(f"no workflows in {folder}")
        return 1
    bad = 0
    for f in files:
        try:
            wf = json.loads(f.read_text())
        except json.JSONDecodeError as e:
            print(f"FAIL {f.name}: invalid JSON: {e}")
            bad += 1
            continue
        errs = validate(wf, f.name)
        print(("FAIL " if errs else "ok   ") + f.name + (f"  ({len(wf['nodes'])} nodes)" if not errs else ""))
        for e in errs:
            print("      -", e)
        bad += bool(errs)
    print(f"\n{len(files) - bad}/{len(files)} workflows valid")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
