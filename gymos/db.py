"""SQLite access layer: connections, migrations, tiny query helpers, nestable transactions."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, isolation_level=None, timeout=10, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA busy_timeout=8000")
    if path != ":memory:":
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
    return con


class DB:
    """Thin wrapper. Rows come back as plain dicts.

    Every service function receives a DB plus an explicit gym_id; SQL that touches
    tenant tables MUST filter on gym_id (see docs/ARCHITECTURE.md, 'Tenant isolation')."""

    def __init__(self, con: sqlite3.Connection):
        self.con = con
        self._depth = 0

    def one(self, sql: str, params=()) -> dict | None:
        row = self.con.execute(sql, params).fetchone()
        return dict(row) if row else None

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(r) for r in self.con.execute(sql, params).fetchall()]

    def scalar(self, sql: str, params=()):
        row = self.con.execute(sql, params).fetchone()
        return row[0] if row else None

    def run(self, sql: str, params=()) -> sqlite3.Cursor:
        return self.con.execute(sql, params)

    def insert(self, sql: str, params=()) -> int:
        return self.con.execute(sql, params).lastrowid

    @contextmanager
    def tx(self):
        """BEGIN IMMEDIATE at the outermost level (takes the write lock up front so
        read-modify-write sequences cannot interleave); SAVEPOINT when nested."""
        if self._depth == 0:
            self.con.execute("BEGIN IMMEDIATE")
        else:
            self.con.execute(f"SAVEPOINT sp{self._depth}")
        level = self._depth
        self._depth += 1
        try:
            yield self
        except BaseException:
            self._depth -= 1
            self.con.execute("ROLLBACK" if level == 0 else f"ROLLBACK TO sp{level}")
            if level:
                self.con.execute(f"RELEASE sp{level}")
            raise
        else:
            self._depth -= 1
            self.con.execute("COMMIT" if level == 0 else f"RELEASE sp{level}")

    def close(self):
        try:
            self.con.close()
        except Exception:
            pass


def open_db(path: str) -> DB:
    return DB(connect(path))


def migrate(path: str) -> list[str]:
    """Apply pending migrations in filename order. Returns the versions applied."""
    con = connect(path)
    try:
        con.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                    "(version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')))")
        done = {r[0] for r in con.execute("SELECT version FROM schema_migrations")}
        applied = []
        for f in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql")):
            if f.stem in done:
                continue
            sql = f.read_text(encoding="utf-8")
            try:
                con.executescript("BEGIN;\n" + sql + "\n;INSERT INTO schema_migrations(version) VALUES ('" + f.stem + "');\nCOMMIT;")
            except Exception:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                raise
            applied.append(f.stem)
        return applied
    finally:
        con.close()
