"""Membership plans. A plan referenced by any member/period is archived (is_active=0) rather than
deleted so history stays intact; an unused plan is hard-deleted."""
from __future__ import annotations

import sqlite3

from .. import audit
from ..errors import Conflict, NotFound
from ..validation import Fields, normalize_name, opt_text, req_bool, req_int, req_money, req_text, to_rupees

UNITS = ("day", "month")


def plan_to_api(p: dict, member_count: int = 0) -> dict:
    return {"id": p["id"], "name": p["name"], "duration_unit": p["duration_unit"],
            "duration_count": p["duration_count"], "price": to_rupees(p["price_paise"]),
            "description": p["description"], "is_active": bool(p["is_active"]), "member_count": member_count}


def _member_count(db, gym_id: int, plan_id: int) -> int:
    return db.scalar("SELECT COUNT(*) FROM members WHERE gym_id=? AND plan_id=?", (gym_id, plan_id))


def get_plan_row(db, gym_id: int, plan_id: int) -> dict:
    row = db.one("SELECT * FROM plans WHERE gym_id=? AND id=?", (gym_id, plan_id))
    if not row:
        raise NotFound("Plan not found.")
    return row


def get_plan(db, gym_id: int, plan_id: int) -> dict:
    return plan_to_api(get_plan_row(db, gym_id, plan_id), _member_count(db, gym_id, plan_id))


def list_plans(db, gym_id: int, include_inactive: bool = False) -> dict:
    rows = db.all("SELECT p.*, (SELECT COUNT(*) FROM members m WHERE m.gym_id=p.gym_id AND m.plan_id=p.id) AS n"
                  " FROM plans p WHERE p.gym_id=?" + ("" if include_inactive else " AND p.is_active=1") +
                  " ORDER BY p.is_active DESC, p.duration_unit DESC, p.duration_count, p.name_key", (gym_id,))
    items = [plan_to_api(r, r["n"]) for r in rows]
    return {"items": items, "total": len(items), "limit": len(items), "offset": 0}


def _fields(db, gym_id: int, data: dict, existing: dict | None) -> dict:
    f = Fields()
    cur = existing or {}
    name = req_text(f, data, "name", "Plan name", max_len=60) if ("name" in data or not existing) else cur["name"]
    unit = data.get("duration_unit", cur.get("duration_unit"))
    if unit not in UNITS:
        f.add("duration_unit", "Choose 'day' or 'month'.")
    count = req_int(f, data, "duration_count", "Duration", lo=1, hi=1200, default=cur.get("duration_count"),
                    required=not existing)
    if count is None and "duration_count" not in f.errors:
        f.add("duration_count", "Duration is required.")
    if "price" in data or not existing:
        price = req_money(f, data, "price", "Price")
    else:
        price = cur["price_paise"]
    desc = opt_text(f, data, "description", "Description", max_len=300) if "description" in data else cur.get("description", "")
    active = req_bool(data, "is_active", bool(cur.get("is_active", 1)))
    f.check()
    key = normalize_name(name)
    clash = db.one("SELECT id FROM plans WHERE gym_id=? AND name_key=? AND id IS NOT ?", (gym_id, key, cur.get("id")))
    if clash:
        raise Conflict("A plan with this name already exists.", code="duplicate_plan",
                       fields={"name": "A plan with this name already exists."})
    return {"name": name, "key": key, "unit": unit, "count": count, "price": price, "desc": desc, "active": active}


def create_plan(rt, db, gym_id: int, data: dict) -> dict:
    with db.tx():
        v = _fields(db, gym_id, data, None)
        now = rt.clock.now_iso()
        try:
            pid = db.insert(
                "INSERT INTO plans(gym_id, name, name_key, duration_unit, duration_count, price_paise, description, is_active,"
                " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (gym_id, v["name"], v["key"], v["unit"], v["count"], v["price"], v["desc"], int(v["active"]), now, now))
        except sqlite3.IntegrityError:
            raise Conflict("A plan with this name already exists.", code="duplicate_plan",
                           fields={"name": "A plan with this name already exists."})
        audit.record(db, rt, "plan.created", entity_type="plan", entity_id=pid, gym_id=gym_id,
                     details={"name": v["name"], "price": to_rupees(v["price"])})
        return get_plan(db, gym_id, pid)


def update_plan(rt, db, gym_id: int, plan_id: int, data: dict) -> dict:
    with db.tx():
        cur = get_plan_row(db, gym_id, plan_id)
        v = _fields(db, gym_id, data, cur)
        db.run("UPDATE plans SET name=?, name_key=?, duration_unit=?, duration_count=?, price_paise=?, description=?,"
               " is_active=?, updated_at=? WHERE gym_id=? AND id=?",
               (v["name"], v["key"], v["unit"], v["count"], v["price"], v["desc"], int(v["active"]), rt.clock.now_iso(),
                gym_id, plan_id))
        audit.record(db, rt, "plan.updated", entity_type="plan", entity_id=plan_id, gym_id=gym_id,
                     details={"name": v["name"], "price": to_rupees(v["price"]), "is_active": v["active"]})
        return get_plan(db, gym_id, plan_id)


def delete_plan(rt, db, gym_id: int, plan_id: int) -> dict:
    """Returns {"result": "deleted"|"archived", "plan": api|None}."""
    with db.tx():
        cur = get_plan_row(db, gym_id, plan_id)
        used = db.scalar("SELECT (SELECT COUNT(*) FROM members WHERE gym_id=? AND plan_id=?)"
                         " + (SELECT COUNT(*) FROM membership_periods WHERE gym_id=? AND plan_id=?)",
                         (gym_id, plan_id, gym_id, plan_id))
        if used:
            db.run("UPDATE plans SET is_active=0, updated_at=? WHERE gym_id=? AND id=?", (rt.clock.now_iso(), gym_id, plan_id))
            audit.record(db, rt, "plan.archived", entity_type="plan", entity_id=plan_id, gym_id=gym_id, details={"name": cur["name"]})
            return {"result": "archived", "plan": get_plan(db, gym_id, plan_id)}
        db.run("DELETE FROM plans WHERE gym_id=? AND id=?", (gym_id, plan_id))
        audit.record(db, rt, "plan.deleted", entity_type="plan", entity_id=plan_id, gym_id=gym_id, details={"name": cur["name"]})
        return {"result": "deleted", "plan": None}
