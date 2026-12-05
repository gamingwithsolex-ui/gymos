"""Plans CRUD (archive vs delete), gym profile, logo upload."""
from __future__ import annotations

import base64

import pytest

from .core_helpers import JPEG, PNG, WEBP, err, reg_ok


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


# ---------------------------------------------------------------- plans
def test_list_plans_shape(owner_a, gym_a):
    j = owner_a.get("/api/plans").json
    assert j["total"] == 2
    p = {x["name"]: x for x in j["items"]}
    assert p["Monthly"] == {"id": gym_a["plan_monthly"], "name": "Monthly", "duration_unit": "month", "duration_count": 1,
                            "price": 1500, "description": "", "is_active": True, "member_count": 0}


def test_create_update_plan(owner_a):
    r = owner_a.post("/api/plans", {"name": "  Half  Yearly ", "duration_unit": "month", "duration_count": 6, "price": "7500.50",
                                    "description": "Six months"})
    assert r.status_code == 201
    p = r.json["plan"]
    assert p["name"] == "Half Yearly" and p["price"] == 7500.5 and p["is_active"] is True and p["member_count"] == 0
    r = owner_a.put(f"/api/plans/{p['id']}", {"price": 7000, "name": "Half-Yearly", "is_active": False})
    assert r.status_code == 200 and r.json["plan"]["price"] == 7000 and r.json["plan"]["is_active"] is False
    names = [x["name"] for x in owner_a.get("/api/plans").json["items"]]
    assert "Half-Yearly" not in names                                        # inactive hidden by default
    names = [x["name"] for x in owner_a.get("/api/plans?include_inactive=1").json["items"]]
    assert "Half-Yearly" in names


def test_plan_name_unique_per_gym_case_insensitive(owner_a, owner_b):
    base = {"duration_unit": "month", "duration_count": 1, "price": 100}
    assert owner_a.post("/api/plans", dict(base, name="Weekend")).status_code == 201
    err(owner_a.post("/api/plans", dict(base, name="WEEKEND ")), 409, "duplicate_plan")
    err(owner_a.post("/api/plans", dict(base, name="monthly")), 409, "duplicate_plan")        # fixture already has Monthly
    assert owner_b.post("/api/plans", dict(base, name="Weekend")).status_code == 201           # other gym: fine
    mid = [x for x in owner_a.get("/api/plans").json["items"] if x["name"] == "Quarterly"][0]["id"]
    err(owner_a.put(f"/api/plans/{mid}", {"name": "weekend"}), 409, "duplicate_plan")
    assert owner_a.put(f"/api/plans/{mid}", {"name": "QUARTERLY"}).status_code == 200         # own name, new case


@pytest.mark.parametrize("payload,field", [
    ({"duration_unit": "month", "duration_count": 1, "price": 1}, "name"),
    ({"name": "X", "duration_count": 1, "price": 1}, "duration_unit"),
    ({"name": "X", "duration_unit": "year", "duration_count": 1, "price": 1}, "duration_unit"),
    ({"name": "X", "duration_unit": "month", "price": 1}, "duration_count"),
    ({"name": "X", "duration_unit": "month", "duration_count": 0, "price": 1}, "duration_count"),
    ({"name": "X", "duration_unit": "month", "duration_count": 1201, "price": 1}, "duration_count"),
    ({"name": "X", "duration_unit": "month", "duration_count": "1.5", "price": 1}, "duration_count"),
    ({"name": "X", "duration_unit": "month", "duration_count": 1}, "price"),
    ({"name": "X", "duration_unit": "month", "duration_count": 1, "price": -1}, "price"),
    ({"name": "X", "duration_unit": "month", "duration_count": 1, "price": "1.999"}, "price"),
    ({"name": "N" * 61, "duration_unit": "month", "duration_count": 1, "price": 1}, "name"),
])
def test_plan_validation(owner_a, payload, field):
    assert field in err(owner_a.post("/api/plans", payload), 422, "validation_error")["fields"]


def test_delete_unused_plan_hard_deletes(owner_a, gym_a):
    r = owner_a.delete(f"/api/plans/{gym_a['plan_quarterly']}")
    assert r.status_code == 200 and r.json["result"] == "deleted" and r.json["deleted"] is True and r.json["plan"] is None
    assert owner_a.get("/api/plans?include_inactive=1").json["total"] == 1


def test_delete_used_plan_archives_and_keeps_history(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    p = [x for x in owner_a.get("/api/plans").json["items"] if x["name"] == "Monthly"][0]
    assert p["member_count"] == 1
    r = owner_a.delete(f"/api/plans/{gym_a['plan_monthly']}")
    assert r.json["result"] == "archived" and r.json["archived"] is True and r.json["plan"]["is_active"] is False
    assert owner_a.get("/api/plans").json["total"] == 1                          # hidden from the active list
    assert owner_a.get(f"/api/members/{m['id']}").json["member"]["plan_name"] == "Monthly"
    err(owner_a.post("/api/members", {"full_name": "New Person", "phone": "9876543299", "plan_id": gym_a["plan_monthly"]}), 422)
    # an existing member can still renew onto their archived plan
    assert owner_a.post(f"/api/members/{m['id']}/renew", {}).status_code == 200


def test_changing_plan_price_does_not_rewrite_existing_fees(owner_a, gym_a):
    m = reg_ok(owner_a, gym_a["plan_monthly"], initial_payment=1500)
    owner_a.put(f"/api/plans/{gym_a['plan_monthly']}", {"price": 2000})
    assert owner_a.get(f"/api/members/{m['id']}").json["member"]["total_fee"] == 1500
    assert reg_ok(owner_a, gym_a["plan_monthly"], "Later Joiner", 2)["total_fee"] == 2000


def test_plan_not_found(owner_a):
    err(owner_a.put("/api/plans/99999", {"name": "Z"}), 404)
    err(owner_a.delete("/api/plans/99999"), 404)


# ---------------------------------------------------------------- gym profile
def test_get_gym_profile(owner_a, gym_a):
    g = owner_a.get("/api/gym").json["gym"]
    assert g == {"id": gym_a["id"], "name": "Iron Forge Gym", "slug": "iron-forge", "owner_name": "Ravi Kumar",
                 "owner_phone": "+919876543210", "contact_phone": "+919876500000", "contact_email": "", "address": "",
                 "timezone": "Asia/Kolkata", "member_prefix": "IFG", "is_demo": False, "has_logo": False}


def test_update_gym_profile(owner_a):
    r = owner_a.put("/api/gym", {"name": "Iron Forge Fitness", "owner_name": "Ravi K", "owner_phone": "9876543211",
                                 "contact_phone": "98765 43212", "contact_email": "hello@ironforge.test",
                                 "address": "12 MG Road\nBengaluru"})
    assert r.status_code == 200
    g = r.json["gym"]
    assert g["name"] == "Iron Forge Fitness" and g["owner_phone"] == "+919876543211" and g["contact_phone"] == "+919876543212"
    assert g["contact_email"] == "hello@ironforge.test" and g["address"] == "12 MG Road\nBengaluru"
    assert g["slug"] == "iron-forge" and g["member_prefix"] == "IFG"                    # immutable identifiers
    assert owner_a.put("/api/gym", {"contact_phone": ""}).json["gym"]["contact_phone"] == ""   # can be cleared


def test_update_gym_ignores_identity_fields(owner_a, gym_a, gym_b, db):
    owner_a.put("/api/gym", {"id": gym_b["id"], "slug": "hacked", "member_prefix": "ZZZ", "is_demo": True, "name": "Still Mine"})
    assert db.one("SELECT slug, member_prefix, is_demo, name FROM gyms WHERE id=?", (gym_a["id"],)) == \
           {"slug": "iron-forge", "member_prefix": "IFG", "is_demo": 0, "name": "Still Mine"}
    assert db.scalar("SELECT name FROM gyms WHERE id=?", (gym_b["id"],)) == "Peak Fitness"


@pytest.mark.parametrize("payload,field", [
    ({"name": "x"}, "name"), ({"name": ""}, "name"), ({"owner_name": "y"}, "owner_name"),
    ({"owner_phone": "123"}, "owner_phone"), ({"owner_phone": ""}, "owner_phone"),
    ({"contact_phone": "12"}, "contact_phone"), ({"contact_email": "not-an-email"}, "contact_email"),
    ({"address": "a" * 301}, "address"),
])
def test_update_gym_validation(owner_a, payload, field):
    assert field in err(owner_a.put("/api/gym", payload), 422)["fields"]


# ---------------------------------------------------------------- logo
def test_logo_lifecycle(owner_a):
    err(owner_a.get("/api/gym/logo"), 404)
    for ctype, blob in (("image/png", PNG), ("image/jpeg", JPEG), ("image/webp", WEBP)):
        r = owner_a.put("/api/gym/logo", {"content_type": ctype, "data_base64": b64(blob)})
        assert r.status_code == 200 and r.json["gym"]["has_logo"] is True
        got = owner_a.get("/api/gym/logo")
        assert got.status_code == 200 and got.mimetype == ctype and got.data == blob
    assert owner_a.get("/api/gym").json["gym"]["has_logo"] is True
    assert owner_a.delete("/api/gym/logo").json["gym"]["has_logo"] is False
    err(owner_a.get("/api/gym/logo"), 404)


def test_logo_accepts_data_url_prefix(owner_a):
    assert owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": "data:image/png;base64," + b64(PNG)}).status_code == 200


def test_logo_rejects_wrong_magic_bytes_and_mismatch(owner_a):
    e = err(owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(b"<svg onload=alert(1)></svg>")}), 422)
    assert "data_base64" in e["fields"]
    e = err(owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(JPEG)}), 422)
    assert "content_type" in e["fields"]
    assert "content_type" in err(owner_a.put("/api/gym/logo", {"content_type": "image/svg+xml", "data_base64": b64(PNG)}), 422)["fields"]
    assert "content_type" in err(owner_a.put("/api/gym/logo", {"content_type": "text/html", "data_base64": b64(PNG)}), 422)["fields"]
    assert "data_base64" in err(owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": "%%%not base64%%%"}), 422)["fields"]
    assert "data_base64" in err(owner_a.put("/api/gym/logo", {"content_type": "image/png"}), 422)["fields"]
    assert "data_base64" in err(owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": ""}), 422)["fields"]
    assert owner_a.get("/api/gym").json["gym"]["has_logo"] is False


def test_logo_size_limit_512kb(owner_a):
    ok = PNG + b"\0" * (512 * 1024 - len(PNG))
    assert len(ok) == 512 * 1024
    assert owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(ok)}).status_code == 200
    too_big = ok + b"\0"
    assert "data_base64" in err(owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(too_big)}), 422)["fields"]
    huge = PNG + b"\0" * (2 * 1024 * 1024)
    assert owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(huge)}).status_code in (413, 422)


def test_logo_served_with_safe_headers(owner_a):
    owner_a.put("/api/gym/logo", {"content_type": "image/png", "data_base64": b64(PNG)})
    r = owner_a.get("/api/gym/logo")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
