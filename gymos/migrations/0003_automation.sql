-- GYM OS migration 0003: settings, secrets, templates, message outbox/log, automation runs.

CREATE TABLE gym_settings (
  gym_id               INTEGER PRIMARY KEY REFERENCES gyms(id) ON DELETE CASCADE,
  automation_json      TEXT NOT NULL DEFAULT '{}',    -- schedules/toggles, validated by services/settings.py
  wa_phone_number_id   TEXT NOT NULL DEFAULT '',
  wa_waba_id           TEXT NOT NULL DEFAULT '',
  wa_last_check_at     TEXT,
  wa_last_check_ok     INTEGER,
  wa_last_check_detail TEXT NOT NULL DEFAULT '',
  sheets_spreadsheet_id TEXT NOT NULL DEFAULT '',
  sheets_last_sync_at  TEXT,
  sheets_last_check_at TEXT,
  sheets_last_check_ok INTEGER,
  sheets_last_check_detail TEXT NOT NULL DEFAULT '',
  form_url             TEXT NOT NULL DEFAULT '',      -- public Google Form link (informational)
  form_key_hash        TEXT,                          -- sha256 of the intake key; key is shown once
  form_key_hint        TEXT NOT NULL DEFAULT '',
  form_last_seen_at    TEXT,                          -- last valid submission/ping received
  n8n_webhook_url      TEXT NOT NULL DEFAULT '',
  n8n_last_check_at    TEXT,
  n8n_last_check_ok    INTEGER,
  n8n_last_check_detail TEXT NOT NULL DEFAULT '',
  updated_at           TEXT NOT NULL
) STRICT;
CREATE UNIQUE INDEX idx_settings_form_key ON gym_settings(form_key_hash) WHERE form_key_hash IS NOT NULL;
CREATE UNIQUE INDEX idx_settings_phone_number ON gym_settings(wa_phone_number_id) WHERE wa_phone_number_id <> '';

CREATE TABLE gym_secrets (                            -- Fernet-encrypted third-party secrets
  gym_id     INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  name       TEXT NOT NULL CHECK (name IN ('whatsapp_access_token', 'whatsapp_app_secret', 'whatsapp_verify_token', 'n8n_signing_secret')),
  value_enc  TEXT NOT NULL,
  hint       TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL,
  PRIMARY KEY (gym_id, name)
) STRICT, WITHOUT ROWID;

CREATE TABLE message_templates (
  id              INTEGER PRIMARY KEY,
  gym_id          INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  key             TEXT NOT NULL CHECK (key IN ('welcome', 'expiry_reminder', 'expiry_notice', 'payment_reminder', 'renewal_confirmation', 'daily_report')),
  meta_name       TEXT NOT NULL,                      -- template name registered with Meta
  language        TEXT NOT NULL DEFAULT 'en',
  category        TEXT NOT NULL DEFAULT 'UTILITY' CHECK (category IN ('UTILITY', 'MARKETING', 'AUTHENTICATION')),
  body            TEXT NOT NULL,                      -- internal named placeholders, e.g. {{member_name}}
  approval_status TEXT NOT NULL DEFAULT 'unknown' CHECK (approval_status IN ('unknown', 'draft', 'pending', 'approved', 'rejected', 'paused', 'missing')),
  last_checked_at TEXT,
  updated_at      TEXT NOT NULL,
  UNIQUE (gym_id, key)
) STRICT;

-- Outbox + delivery log. A row is created (idempotently) when something should be sent;
-- the dispatcher sends it, records the outcome and retries with back-off.
CREATE TABLE messages (
  id                  INTEGER PRIMARY KEY,
  gym_id              INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  member_id           INTEGER,
  member_code         TEXT NOT NULL DEFAULT '',
  recipient_masked    TEXT NOT NULL DEFAULT '',
  recipient_kind      TEXT NOT NULL CHECK (recipient_kind IN ('member', 'owner')),
  kind                TEXT NOT NULL CHECK (kind IN ('welcome', 'expiry_reminder', 'expiry_notice', 'payment_reminder', 'renewal_confirmation', 'daily_report', 'test')),
  template_key        TEXT NOT NULL,
  idempotency_key     TEXT NOT NULL,
  variables_json      TEXT NOT NULL DEFAULT '{}',
  body_preview        TEXT NOT NULL DEFAULT '',
  status              TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'sending', 'sent', 'failed', 'dead', 'skipped')),
  delivery_mode       TEXT NOT NULL DEFAULT '' CHECK (delivery_mode IN ('', 'live', 'mock')),
  attempts            INTEGER NOT NULL DEFAULT 0,
  max_attempts        INTEGER NOT NULL DEFAULT 4,
  next_attempt_at     TEXT,
  provider_message_id TEXT NOT NULL DEFAULT '',
  provider_status     TEXT NOT NULL DEFAULT '',       -- from WhatsApp webhooks: sent | delivered | read | failed
  error_code          TEXT NOT NULL DEFAULT '',
  error_message       TEXT NOT NULL DEFAULT '',
  skip_reason         TEXT NOT NULL DEFAULT '',
  created_at          TEXT NOT NULL,
  sent_at             TEXT,
  updated_at          TEXT NOT NULL,
  UNIQUE (gym_id, id),
  UNIQUE (gym_id, idempotency_key),
  FOREIGN KEY (gym_id, member_id) REFERENCES members(gym_id, id) ON DELETE CASCADE
) STRICT;
CREATE INDEX idx_messages_due ON messages(gym_id, status, next_attempt_at);
CREATE INDEX idx_messages_created ON messages(gym_id, created_at DESC);
CREATE INDEX idx_messages_member ON messages(gym_id, member_id, kind);
CREATE INDEX idx_messages_wamid ON messages(provider_message_id) WHERE provider_message_id <> '';

CREATE TABLE automation_runs (
  id           INTEGER PRIMARY KEY,
  gym_id       INTEGER REFERENCES gyms(id) ON DELETE CASCADE,
  job          TEXT NOT NULL,
  trigger      TEXT NOT NULL CHECK (trigger IN ('n8n', 'manual', 'cli', 'event', 'system')),
  status       TEXT NOT NULL CHECK (status IN ('running', 'success', 'partial', 'failed', 'skipped')),
  started_at   TEXT NOT NULL,
  finished_at  TEXT,
  lock_expires_at TEXT,
  counts_json  TEXT NOT NULL DEFAULT '{}',
  error        TEXT NOT NULL DEFAULT ''
) STRICT;
-- at most one running execution per gym+job: duplicate executions are refused
CREATE UNIQUE INDEX idx_runs_single_flight ON automation_runs(gym_id, job) WHERE status = 'running';
CREATE INDEX idx_runs_gym_started ON automation_runs(gym_id, started_at DESC);

CREATE TABLE platform_events (                         -- n8n error-monitoring intake and platform-level incidents
  id          INTEGER PRIMARY KEY,
  ts          TEXT NOT NULL,
  source      TEXT NOT NULL,
  severity    TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'error')),
  gym_id      INTEGER,
  title       TEXT NOT NULL,
  details_json TEXT NOT NULL DEFAULT '{}',
  acknowledged_at TEXT
) STRICT;
CREATE INDEX idx_events_ts ON platform_events(ts DESC);
