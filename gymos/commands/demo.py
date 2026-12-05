"""CLI: seed-demo [--reset], create-gym (onboard a paying gym from the terminal)."""
from __future__ import annotations

import sys


def _rt_db():
    from .. import db
    from ..config import load_config
    from ..runtime import Runtime
    rt = Runtime.create(load_config())
    db.migrate(rt.cfg.db_path)
    return rt, rt.open_db()


def cmd_seed_demo(a):
    from ..errors import ApiError
    from ..services import demo
    rt, d = _rt_db()
    try:
        gid = demo.seed_demo_gym(rt, d, reset=a.reset)
    except ApiError as e:
        sys.exit(e.message)
    n = d.scalar("SELECT COUNT(*) FROM members WHERE gym_id=?", (gid,))
    print(f"Demo gym ready (id {gid}, {n} members, fake phone numbers, WhatsApp always mocked).")
    print("Enable the one-click demo sign-in with GYMOS_DEMO_PUBLIC_LOGIN=true. Never enable it on a public production site.")


def cmd_create_gym(a):
    from ..errors import ApiError
    from ..services import gyms
    rt, d = _rt_db()
    data = {"name": a.name, "owner_name": a.owner_name, "owner_phone": a.owner_phone, "owner_email": a.owner_email,
            "slug": a.slug or "", "member_prefix": a.prefix or "", "contact_phone": a.contact_phone or "",
            "contact_email": a.contact_email or "", "address": a.address or ""}
    try:
        res = gyms.create_gym(rt, d, data, actor="cli")
    except ApiError as e:
        sys.exit(e.message + (" " + str(e.fields) if e.fields else ""))
    g = res["gym"]
    print(f"Gym created: {g['name']} (id {g['id']}, slug {g['slug']}, member codes {g['member_prefix']}-0001...)")
    print(f"Owner login:  {res['owner']['email']}")
    print(f"Temporary password (shown once, must be changed at first sign-in):\n{res['temporary_password']}")
    print("Default plans created: " + ", ".join(p["name"] for p in res["plans"]) + " (edit prices under Plans).")


def register(sub):
    p = sub.add_parser("seed-demo", help="create/populate the demo gym with fake data")
    p.add_argument("--reset", action="store_true", help="wipe the demo gym's data and reseed")
    p.set_defaults(fn=cmd_seed_demo)
    p = sub.add_parser("create-gym", help="onboard a paying gym and its owner login")
    p.add_argument("--name", required=True)
    p.add_argument("--owner-name", required=True)
    p.add_argument("--owner-phone", required=True, help="owner WhatsApp number, e.g. 9876543210")
    p.add_argument("--owner-email", required=True)
    p.add_argument("--slug")
    p.add_argument("--prefix", help="member code prefix, 2-6 letters/digits (default: initials)")
    p.add_argument("--contact-phone")
    p.add_argument("--contact-email")
    p.add_argument("--address")
    p.set_defaults(fn=cmd_create_gym)
