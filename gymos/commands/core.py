"""Core CLI commands: gen-key, migrate, create-admin, create-token."""
from __future__ import annotations

import getpass
import sys


def _rt():
    from ..config import load_config
    from ..runtime import Runtime
    return Runtime.create(load_config())


def cmd_gen_key(_a):
    from cryptography.fernet import Fernet
    print(Fernet.generate_key().decode())


def cmd_migrate(_a):
    from .. import db
    from ..config import load_config
    applied = db.migrate(load_config().db_path)
    print("Applied: " + ", ".join(applied) if applied else "Database is up to date.")


def cmd_create_admin(a):
    from .. import audit, auth, db
    from ..validation import valid_email
    rt = _rt()
    db.migrate(rt.cfg.db_path)
    d = rt.open_db()
    if not valid_email(a.email):
        sys.exit("Invalid email address.")
    pw = a.password or getpass.getpass("Password (min 10 chars, letters+numbers): ")
    try:
        auth.check_password_policy(pw, a.email)
    except Exception as e:
        sys.exit(str(getattr(e, "fields", e)))
    now = rt.clock.now_iso()
    with d.tx():
        uid = d.insert("INSERT INTO users(gym_id,email,name,password_hash,role,created_at,updated_at) VALUES (NULL,?,?,?,'platform_admin',?,?)",
                       (a.email.strip(), a.name, auth.hash_password(pw), now, now))
        audit.record(d, rt, "platform.admin_created", entity_type="user", entity_id=uid, actor="cli")
    print(f"Platform admin created: {a.email}")


def cmd_create_token(a):
    from .. import audit, auth, db
    rt = _rt()
    db.migrate(rt.cfg.db_path)
    d = rt.open_db()
    with d.tx():
        tok = auth.new_api_token(rt, d, a.name)
        audit.record(d, rt, "platform.token_created", entity_type="api_token", details={"name": a.name}, actor="cli")
    print("Automation token (shown once - store it in n8n as a credential):\n" + tok)


def register(sub):
    sub.add_parser("gen-key", help="print a new GYMOS_ENCRYPTION_KEY").set_defaults(fn=cmd_gen_key)
    sub.add_parser("migrate", help="apply database migrations").set_defaults(fn=cmd_migrate)
    p = sub.add_parser("create-admin", help="create a platform administrator")
    p.add_argument("--email", required=True)
    p.add_argument("--name", default="Platform Admin")
    p.add_argument("--password", help="omit to be prompted")
    p.set_defaults(fn=cmd_create_admin)
    p = sub.add_parser("create-token", help="create an n8n automation token")
    p.add_argument("--name", default="n8n")
    p.set_defaults(fn=cmd_create_token)
