-- GYM OS migration 0001: tenants, users, sessions, audit, API tokens.
-- Money is stored as integer paise. Dates are ISO 'YYYY-MM-DD' (gym-local).
-- Timestamps are UTC ISO-8601 'YYYY-MM-DDTHH:MM:SSZ'.

CREATE TABLE gyms (
  id            INTEGER PRIMARY KEY,
  slug          TEXT NOT NULL UNIQUE CHECK (length(slug) BETWEEN 3 AND 40 AND slug NOT GLOB '*[^a-z0-9-]*'),
  name          TEXT NOT NULL CHECK (length(name) BETWEEN 2 AND 80),
  owner_name    TEXT NOT NULL CHECK (length(owner_name) BETWEEN 2 AND 80),
  owner_phone   TEXT NOT NULL,                       -- E.164; destination of the daily report
  contact_phone TEXT NOT NULL DEFAULT '',
  contact_email TEXT NOT NULL DEFAULT '',
  address       TEXT NOT NULL DEFAULT '',
  member_prefix TEXT NOT NULL CHECK (length(member_prefix) BETWEEN 2 AND 6 AND member_prefix NOT GLOB '*[^A-Z0-9]*'),
  member_seq    INTEGER NOT NULL DEFAULT 0,
  timezone      TEXT NOT NULL DEFAULT 'Asia/Kolkata',
  is_demo       INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
  status        TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL
) STRICT;

CREATE TABLE gym_logos (
  gym_id       INTEGER PRIMARY KEY REFERENCES gyms(id) ON DELETE CASCADE,
  content_type TEXT NOT NULL CHECK (content_type IN ('image/png', 'image/jpeg', 'image/webp')),
  data         BLOB NOT NULL,
  updated_at   TEXT NOT NULL
) STRICT;

CREATE TABLE users (
  id              INTEGER PRIMARY KEY,
  gym_id          INTEGER REFERENCES gyms(id) ON DELETE CASCADE,   -- NULL for platform admins
  email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
  name            TEXT NOT NULL,
  password_hash   TEXT NOT NULL,
  role            TEXT NOT NULL CHECK (role IN ('platform_admin', 'gym_owner')),
  is_active       INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  must_change_password INTEGER NOT NULL DEFAULT 0 CHECK (must_change_password IN (0, 1)),
  failed_logins   INTEGER NOT NULL DEFAULT 0,
  locked_until    TEXT,
  last_login_at   TEXT,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  -- a gym owner always belongs to a gym; a platform admin never does
  CHECK ((role = 'platform_admin' AND gym_id IS NULL) OR (role = 'gym_owner' AND gym_id IS NOT NULL))
) STRICT;
CREATE INDEX idx_users_gym ON users(gym_id);

CREATE TABLE sessions (
  id             TEXT PRIMARY KEY,                   -- sha256 of the cookie token (token itself is never stored)
  user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  csrf_token     TEXT NOT NULL,
  acting_gym_id  INTEGER REFERENCES gyms(id) ON DELETE SET NULL,   -- platform admin "act as gym"
  created_at     TEXT NOT NULL,
  last_seen_at   TEXT NOT NULL,
  expires_at     TEXT NOT NULL,
  ip             TEXT NOT NULL DEFAULT '',
  user_agent     TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE INDEX idx_sessions_user ON sessions(user_id);
CREATE INDEX idx_sessions_expires ON sessions(expires_at);

CREATE TABLE api_tokens (                            -- platform automation tokens used by n8n
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL,
  token_hash   TEXT NOT NULL UNIQUE,                 -- sha256(token)
  token_hint   TEXT NOT NULL,                        -- last 4 chars for display
  scope        TEXT NOT NULL DEFAULT 'automation' CHECK (scope IN ('automation')),
  created_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at   TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at   TEXT
) STRICT;

CREATE TABLE audit_logs (
  id            INTEGER PRIMARY KEY,
  ts            TEXT NOT NULL,
  gym_id        INTEGER,                             -- not a FK: audit history must outlive a gym
  actor_user_id INTEGER,
  actor_label   TEXT NOT NULL,                       -- email, 'system', or 'token:<name>'
  action        TEXT NOT NULL,
  entity_type   TEXT NOT NULL DEFAULT '',
  entity_id     TEXT NOT NULL DEFAULT '',
  ip            TEXT NOT NULL DEFAULT '',
  acting_as_admin INTEGER NOT NULL DEFAULT 0 CHECK (acting_as_admin IN (0, 1)),
  details_json  TEXT NOT NULL DEFAULT '{}'
) STRICT;
CREATE INDEX idx_audit_gym_ts ON audit_logs(gym_id, ts DESC);
CREATE INDEX idx_audit_ts ON audit_logs(ts DESC);

-- Audit logs are append-only at the database level.
CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs
BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
