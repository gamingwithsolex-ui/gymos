"""Parsing of Meta webhook payloads (signature verification lives in client.verify_signature)."""
from __future__ import annotations

import re

from .client import verify_signature, sign  # noqa: F401

OPT_OUT_WORDS = {"STOP", "UNSUBSCRIBE", "STOP ALL", "STOPALL"}
RANK = {"": 0, "mock": 0, "sent": 1, "delivered": 2, "read": 3}


def is_opt_out(text: str) -> bool:
    t = re.sub(r"[^A-Za-z ]", "", text or "").strip().upper()
    return t in OPT_OUT_WORDS


def parse_events(payload) -> tuple[list[dict], list[dict]]:
    """Returns (statuses, inbound_texts).
    statuses: [{id, status, recipient, error_code, error_title}]; inbound: [{from_phone('+digits'), text}]"""
    statuses, inbound = [], []
    if not isinstance(payload, dict):
        return statuses, inbound
    for entry in payload.get("entry") or []:
        for ch in (entry.get("changes") or []) if isinstance(entry, dict) else []:
            val = ch.get("value") if isinstance(ch, dict) else None
            if not isinstance(val, dict):
                continue
            for s in val.get("statuses") or []:
                if not isinstance(s, dict) or not s.get("id"):
                    continue
                errs = s.get("errors") if isinstance(s.get("errors"), list) and s["errors"] else [{}]
                e0 = errs[0] if isinstance(errs[0], dict) else {}
                statuses.append({"id": str(s["id"])[:200], "status": str(s.get("status", "")).lower()[:20],
                                 "error_code": str(e0.get("code", ""))[:20],
                                 "error_title": str(e0.get("title") or e0.get("message") or "")[:300]})
            for m in val.get("messages") or []:
                if not isinstance(m, dict):
                    continue
                body = (m.get("text") or {}).get("body") if isinstance(m.get("text"), dict) else None
                if m.get("type") == "button" and isinstance(m.get("button"), dict):
                    body = m["button"].get("text")
                if m.get("from") and isinstance(body, str):
                    digits = re.sub(r"\D", "", str(m["from"]))
                    if digits:
                        inbound.append({"from_phone": "+" + digits, "text": body[:500]})
    return statuses, inbound
