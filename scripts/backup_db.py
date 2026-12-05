#!/usr/bin/env python3
"""Consistent online backup / restore of the GYM OS SQLite database (safe while the app is running).

  python3 scripts/backup_db.py backup  [--db data/gymos.db] [--dest data/backups] [--keep 14]
  python3 scripts/backup_db.py verify  <backup-file>
  python3 scripts/backup_db.py restore <backup-file> [--db data/gymos.db] [--yes]

Backups use SQLite's backup API (no half-written pages), are integrity-checked before they are kept, and are chmod 600.
The encryption key (GYMOS_ENCRYPTION_KEY) is NOT inside the database: back it up separately, or stored WhatsApp
credentials cannot be decrypted after a restore.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path


def verify(path: Path) -> list[str]:
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            res = [r[0] for r in con.execute("PRAGMA integrity_check")]
            fk = list(con.execute("PRAGMA foreign_key_check"))
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            con.close()
    except sqlite3.Error as e:
        return [f"not a readable SQLite database ({e})"]
    problems = [] if res == ["ok"] else res
    if fk:
        problems.append(f"{len(fk)} foreign key violations")
    for t in ("gyms", "members", "payments", "schema_migrations"):
        if t not in tables:
            problems.append(f"missing table {t}")
    return problems


def backup(db: Path, dest: Path, keep: int) -> Path:
    if not db.is_file():
        raise SystemExit(f"database not found: {db}")
    dest.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1e6) % 1_000_000:06d}"   # sorts chronologically
    out = dest / f"{db.stem}-{stamp}.db"
    n = 1
    while out.exists():
        out = dest / f"{db.stem}-{stamp}-{n}.db"
        n += 1
    src = sqlite3.connect(str(db))
    dst = sqlite3.connect(str(out))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    problems = verify(out)
    if problems:
        out.unlink(missing_ok=True)
        raise SystemExit("backup failed verification, discarded: " + "; ".join(problems))
    os.chmod(out, 0o600)
    old = sorted(dest.glob(f"{db.stem}-*.db"))[:-keep] if keep > 0 else []
    for f in old:
        f.unlink()
    return out


def restore(src: Path, db: Path, yes: bool) -> None:
    problems = verify(src)
    if problems:
        raise SystemExit("refusing to restore, backup is damaged: " + "; ".join(problems))
    if not yes:
        raise SystemExit(f"This replaces {db} with {src}. Stop the app first, then re-run with --yes.")
    if db.exists():
        safety = db.with_name(db.name + f".before-restore-{time.strftime('%Y%m%d-%H%M%S')}")
        shutil.copy2(db, safety)
        print(f"current database kept as {safety}")
    for suffix in ("-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    shutil.copy2(src, db)
    os.chmod(db, 0o600)
    print(f"restored {src} -> {db}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup")
    b.add_argument("--db", default=os.environ.get("GYMOS_DB_PATH", "data/gymos.db"))
    b.add_argument("--dest", default="data/backups")
    b.add_argument("--keep", type=int, default=14)
    v = sub.add_parser("verify")
    v.add_argument("file")
    r = sub.add_parser("restore")
    r.add_argument("file")
    r.add_argument("--db", default=os.environ.get("GYMOS_DB_PATH", "data/gymos.db"))
    r.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "backup":
        print(backup(Path(a.db), Path(a.dest), a.keep))
    elif a.cmd == "verify":
        p = verify(Path(a.file))
        print("OK" if not p else "DAMAGED: " + "; ".join(p))
        return 1 if p else 0
    else:
        restore(Path(a.file), Path(a.db), a.yes)
    return 0


if __name__ == "__main__":
    sys.exit(main())
