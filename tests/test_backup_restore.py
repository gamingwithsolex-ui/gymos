"""Backup/restore round trip on a real migrated database with a running writer."""
from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("backup_db", ROOT / "scripts" / "backup_db.py")
bk = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bk)

from .core_helpers import reg_ok  # noqa: E402


def test_backup_verify_restore_round_trip(rt, db, owner_a, gym_a, tmp_path):
    reg_ok(owner_a, gym_a["plan_monthly"], "Backup Person", 7)
    live = Path(rt.cfg.db_path)
    out = bk.backup(live, tmp_path / "b", keep=3)
    assert out.exists() and (out.stat().st_mode & 0o777) == 0o600 and bk.verify(out) == []

    reg_ok(owner_a, gym_a["plan_monthly"], "Added After Backup", 8)
    target = tmp_path / "restored.db"
    target.write_bytes(live.read_bytes())
    with pytest.raises(SystemExit):                                   # refuses without --yes
        bk.restore(out, target, yes=False)
    bk.restore(out, target, yes=True)
    con = sqlite3.connect(target)
    names = {r[0] for r in con.execute("SELECT full_name FROM members")}
    con.close()
    assert "Backup Person" in names and "Added After Backup" not in names
    assert list(tmp_path.glob("restored.db.before-restore-*"))        # the pre-restore database is kept


def test_damaged_backup_is_rejected_and_old_backups_are_pruned(rt, db, gym_a, tmp_path):
    live = Path(rt.cfg.db_path)
    made = [bk.backup(live, tmp_path / "b", keep=2) for _ in range(4)]
    assert len(list((tmp_path / "b").glob("*.db"))) == 2 and made[-1].exists()
    assert made[-1] in list((tmp_path / "b").glob("*.db")) and made[0] not in list((tmp_path / "b").glob("*.db"))   # newest kept
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"not a database" * 100)
    assert bk.verify(bad) and bk.verify(tmp_path / "missing.db")
    target = tmp_path / "x.db"
    with pytest.raises(SystemExit):
        bk.restore(bad, target, yes=True)
    assert not target.exists()                                            # nothing is overwritten by a bad backup
