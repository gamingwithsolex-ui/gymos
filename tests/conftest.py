"""Shared fixtures. Rules: fixed clock, fake outbound HTTP (NO network, ever), dummy numbers only
(Indian test range +91 98765 4xxxx), temp database per test."""
from __future__ import annotations

import json as _json
import pytest

from gymos import auth, db as dbmod
from gymos.app import create_app
from gymos.clock import FixedClock
from gymos.config import load_config
from gymos.runtime import Runtime

auth.SCRYPT_N = 2 ** 10          # fast hashing in tests (production uses 2**15)

PASSWORD = "Test-Passw0rd-123"
START = "2026-03-10 10:00"       # Tuesday, 10:00 IST


class FakeResponse:
    def __init__(self, status=200, data=None, text=None, headers=None):
        self.status_code, self._data, self.headers = status, data, headers or {}
        self.text = text if text is not None else _json.dumps(data if data is not None else {})
        self.content = self.text.encode()
        self.ok = 200 <= status < 300

    def json(self):
        if self._data is None:
            raise ValueError("no json")
        return self._data


class FakeHTTP:
    """Records every outbound call. Queue responses with .push(); otherwise returns a WhatsApp-style success."""

    def __init__(self):
        self.calls: list[dict] = []
        self._queue: list = []
        self._n = 0

    def push(self, status=200, data=None, text=None, exc: Exception | None = None):
        self._queue.append(exc if exc else FakeResponse(status, data, text))

    def __call__(self, method, url, **kw):
        self.calls.append({"method": method.upper(), "url": url, **kw})
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        self._n += 1
        return FakeResponse(200, {"messaging_product": "whatsapp", "contacts": [{"wa_id": "x"}],
                                  "messages": [{"id": f"wamid.FAKE{self._n:04d}"}]})

    def sent(self, contains: str = ""):
        return [c for c in self.calls if contains in c["url"]]


@pytest.fixture
def clock():
    return FixedClock(START)


@pytest.fixture
def fake_http():
    return FakeHTTP()


@pytest.fixture
def rt(tmp_path, clock, fake_http):
    cfg = load_config("test", {"db_path": str(tmp_path / "t.db"), "whatsapp_mode": "mock",
                               "rate_limit_per_min": 100000, "login_rate_per_min": 1000})
    return Runtime.create(cfg, clock=clock, http=fake_http)


@pytest.fixture
def app(rt):
    return create_app(rt.cfg, runtime=rt)


@pytest.fixture
def db(app, rt):
    d = rt.open_db()
    yield d
    d.close()


# ---------- factories (raw SQL on purpose: tests must not depend on the code under test to build fixtures) ----------
def make_gym(db, rt, *, name="Iron Forge Gym", slug="iron-forge", prefix="IFG", owner_email=None, owner_name="Ravi Kumar",
             owner_phone="+919876543210", demo=False, tz="Asia/Kolkata", with_defaults=True):
    now = rt.clock.now_iso()
    gid = db.insert("INSERT INTO gyms(slug,name,owner_name,owner_phone,contact_phone,member_prefix,timezone,is_demo,created_at,updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?)", (slug, name, owner_name, owner_phone, "+919876500000", prefix, tz, int(demo), now, now))
    email = owner_email or f"owner@{slug}.test"
    db.insert("INSERT INTO users(gym_id,email,name,password_hash,role,created_at,updated_at) VALUES (?,?,?,?,'gym_owner',?,?)",
              (gid, email, owner_name, auth.hash_password(PASSWORD), now, now))
    if with_defaults:
        try:
            from gymos.services import settings
            settings.init_gym_defaults(rt, db, gid)
        except ImportError:
            pass
    return {"id": gid, "slug": slug, "email": email, "password": PASSWORD, "prefix": prefix}


def make_plan(db, rt, gym_id, *, name="Monthly", unit="month", count=1, price=1500):
    now = rt.clock.now_iso()
    return db.insert("INSERT INTO plans(gym_id,name,name_key,duration_unit,duration_count,price_paise,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                     (gym_id, name, name.casefold(), unit, count, int(price * 100), now, now))


def make_admin(db, rt, email="admin@gymos.test"):
    now = rt.clock.now_iso()
    db.insert("INSERT INTO users(gym_id,email,name,password_hash,role,created_at,updated_at) VALUES (NULL,?,?,?,'platform_admin',?,?)",
              (email, "Platform Admin", auth.hash_password(PASSWORD), now, now))
    return {"email": email, "password": PASSWORD}


class Api:
    """Test client wrapper that logs in and attaches the CSRF header to writes."""

    def __init__(self, app, email=None, password=PASSWORD):
        self.c = app.test_client()
        self.csrf = None
        self.me = None
        if email:
            self.login(email, password)

    def login(self, email, password=PASSWORD):
        r = self.c.post("/api/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.get_data(as_text=True)
        self.me, self.csrf = r.json, r.json["csrf_token"]
        return r

    def _h(self, extra=None):
        h = {"X-CSRF-Token": self.csrf} if self.csrf else {}
        h.update(extra or {})
        return h

    def get(self, url, **kw):
        return self.c.get(url, headers=self._h(kw.pop("headers", None)), **kw)

    def post(self, url, json=None, **kw):
        return self.c.post(url, json=json if json is not None else {}, headers=self._h(kw.pop("headers", None)), **kw)

    def put(self, url, json=None, **kw):
        return self.c.put(url, json=json if json is not None else {}, headers=self._h(kw.pop("headers", None)), **kw)

    def patch(self, url, json=None, **kw):
        return self.c.patch(url, json=json if json is not None else {}, headers=self._h(kw.pop("headers", None)), **kw)

    def delete(self, url, json=None, **kw):
        return self.c.delete(url, json=json, headers=self._h(kw.pop("headers", None)), **kw)


@pytest.fixture
def gym_a(db, rt):
    g = make_gym(db, rt)
    g["plan_monthly"] = make_plan(db, rt, g["id"], name="Monthly", count=1, price=1500)
    g["plan_quarterly"] = make_plan(db, rt, g["id"], name="Quarterly", count=3, price=4000)
    return g


@pytest.fixture
def gym_b(db, rt):
    g = make_gym(db, rt, name="Peak Fitness", slug="peak-fitness", prefix="PKF", owner_name="Anita Rao", owner_phone="+919876543299")
    g["plan_monthly"] = make_plan(db, rt, g["id"], name="Monthly", count=1, price=1200)
    return g


@pytest.fixture
def owner_a(app, gym_a):
    return Api(app, gym_a["email"])


@pytest.fixture
def owner_b(app, gym_b):
    return Api(app, gym_b["email"])


@pytest.fixture
def admin(app, db, rt):
    a = make_admin(db, rt)
    return Api(app, a["email"])
