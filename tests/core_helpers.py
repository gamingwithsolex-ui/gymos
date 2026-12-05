"""Helpers shared by tests/test_core_*.py (conftest.py is lead-owned, so extras live here)."""
from __future__ import annotations

import sys
import types

PHONE = "+919876540{:03d}"


def phone(n: int) -> str:
    return PHONE.format(n)


def reg(api, plan_id, name="Aarav Sharma", n=1, **extra):
    """POST /api/members; returns the raw response."""
    body = {"full_name": name, "phone": phone(n), "plan_id": plan_id}
    body.update(extra)
    return api.post("/api/members", body)


def reg_ok(api, plan_id, name="Aarav Sharma", n=1, **extra):
    r = reg(api, plan_id, name, n, **extra)
    assert r.status_code == 201, r.get_data(as_text=True)
    return r.json["member"]


def err(r, status, code=None):
    assert r.status_code == status, f"{r.status_code}: {r.get_data(as_text=True)[:300]}"
    if code:
        assert r.json["error"]["code"] == code, r.json
    return r.json["error"]


def install_stub(monkeypatch, name: str, **funcs):
    """Replace gymos.services.<name> with a stub module for one test (A must tolerate B's modules being absent or present)."""
    mod = types.ModuleType(f"gymos.services.{name}")
    for k, v in funcs.items():
        setattr(mod, k, v)
    monkeypatch.setitem(sys.modules, f"gymos.services.{name}", mod)
    import gymos.services as pkg
    monkeypatch.setattr(pkg, name, mod, raising=False)
    return mod


class MessagesStub:
    """Records enqueue/dispatch calls like services.messages would be called."""

    def __init__(self):
        self.enqueued = []
        self.dispatched = 0

    def enqueue(self, rt, db, gym_id, kind, *, member_id=None, extra=None, idempotency_key, recipient="member"):
        self.enqueued.append({"gym_id": gym_id, "kind": kind, "member_id": member_id, "extra": extra, "key": idempotency_key})
        return {"id": len(self.enqueued)}

    def dispatch_soon(self, rt, db, gym_id):
        self.dispatched += 1


def stub_messages(monkeypatch) -> MessagesStub:
    s = MessagesStub()
    install_stub(monkeypatch, "messages", enqueue=s.enqueue, dispatch_soon=s.dispatch_soon)
    return s


# a 1x1 PNG, minimal JPEG and WebP headers (magic-byte checks only look at the signature)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
WEBP = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x000\x01\x00\x9d\x01\x2a\x01\x00\x01\x00"
