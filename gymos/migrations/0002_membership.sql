-- GYM OS migration 0002: plans, members, membership periods, payments.
-- Tenant isolation is enforced by the schema as well as the application:
-- every child row carries gym_id and references its parent through the
-- COMPOSITE key (gym_id, id), so a row in gym A can never point at gym B's data.

CREATE TABLE plans (
  id             INTEGER PRIMARY KEY,
  gym_id         INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  name           TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
  name_key       TEXT NOT NULL,                      -- casefolded name; unique per gym
  duration_unit  TEXT NOT NULL CHECK (duration_unit IN ('day', 'month')),
  duration_count INTEGER NOT NULL CHECK (duration_count BETWEEN 1 AND 1200),
  price_paise    INTEGER NOT NULL CHECK (price_paise >= 0),
  description    TEXT NOT NULL DEFAULT '',
  is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (gym_id, id),
  UNIQUE (gym_id, name_key)
) STRICT;

CREATE TABLE members (
  id               INTEGER PRIMARY KEY,
  gym_id           INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  member_code      TEXT NOT NULL,                    -- e.g. IFG-0042, unique per gym
  full_name        TEXT NOT NULL CHECK (length(full_name) BETWEEN 2 AND 100),
  name_key         TEXT NOT NULL,                    -- casefolded name for duplicate detection
  phone            TEXT NOT NULL,                    -- E.164 WhatsApp number
  plan_id          INTEGER,
  plan_name        TEXT NOT NULL,                    -- snapshot of the current plan's name
  joining_date     TEXT NOT NULL,
  start_date       TEXT NOT NULL,                    -- start of the current membership period
  expiry_date      TEXT NOT NULL,                    -- LAST valid day of the current period (inclusive)
  total_fee_paise  INTEGER NOT NULL DEFAULT 0 CHECK (total_fee_paise >= 0),   -- lifetime billed
  paid_paise       INTEGER NOT NULL DEFAULT 0 CHECK (paid_paise >= 0),        -- lifetime received
  balance_paise    INTEGER GENERATED ALWAYS AS (total_fee_paise - paid_paise) STORED,
  payment_status   TEXT GENERATED ALWAYS AS (
                     CASE WHEN total_fee_paise - paid_paise <= 0 THEN 'paid'
                          WHEN paid_paise > 0 THEN 'partial'
                          ELSE 'unpaid' END) STORED,
  status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'expired')),
  balance_since    TEXT,                             -- date the current outstanding balance began
  whatsapp_opt_in  INTEGER NOT NULL DEFAULT 1 CHECK (whatsapp_opt_in IN (0, 1)),
  opted_out_at     TEXT,
  notes            TEXT NOT NULL DEFAULT '',
  source           TEXT NOT NULL DEFAULT 'dashboard' CHECK (source IN ('dashboard', 'form', 'import', 'demo')),
  external_ref     TEXT,                             -- Google Form response id (idempotent intake)
  registered_at    TEXT NOT NULL,
  updated_at       TEXT NOT NULL,
  UNIQUE (gym_id, id),
  UNIQUE (gym_id, member_code),
  UNIQUE (gym_id, phone, name_key),                  -- same person registered twice
  FOREIGN KEY (gym_id, plan_id) REFERENCES plans(gym_id, id),
  CHECK (start_date <= expiry_date)
) STRICT;
CREATE INDEX idx_members_gym_status ON members(gym_id, status, expiry_date);
CREATE INDEX idx_members_gym_phone ON members(gym_id, phone);
CREATE INDEX idx_members_gym_balance ON members(gym_id, balance_paise);
CREATE UNIQUE INDEX idx_members_external_ref ON members(gym_id, external_ref) WHERE external_ref IS NOT NULL;

CREATE TABLE membership_periods (
  id          INTEGER PRIMARY KEY,
  gym_id      INTEGER NOT NULL,
  member_id   INTEGER NOT NULL,
  plan_id     INTEGER,
  plan_name   TEXT NOT NULL,
  start_date  TEXT NOT NULL,
  end_date    TEXT NOT NULL,
  fee_paise   INTEGER NOT NULL CHECK (fee_paise >= 0),
  kind        TEXT NOT NULL CHECK (kind IN ('registration', 'renewal')),
  created_by  INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at  TEXT NOT NULL,
  UNIQUE (gym_id, id),
  FOREIGN KEY (gym_id, member_id) REFERENCES members(gym_id, id) ON DELETE CASCADE,
  FOREIGN KEY (gym_id, plan_id) REFERENCES plans(gym_id, id),
  CHECK (start_date <= end_date)
) STRICT;
CREATE INDEX idx_periods_member ON membership_periods(gym_id, member_id, start_date);
CREATE INDEX idx_periods_created ON membership_periods(gym_id, created_at);

CREATE TABLE payments (
  id            INTEGER PRIMARY KEY,
  gym_id        INTEGER NOT NULL REFERENCES gyms(id) ON DELETE CASCADE,
  member_id     INTEGER,                             -- set to NULL if the member is deleted (ledger is kept)
  member_code   TEXT NOT NULL,                       -- pseudonymous reference that survives deletion
  amount_paise  INTEGER NOT NULL CHECK (amount_paise > 0),
  method        TEXT NOT NULL CHECK (method IN ('cash', 'upi', 'card', 'bank_transfer', 'other')),
  purpose       TEXT NOT NULL CHECK (purpose IN ('registration', 'renewal', 'balance')),
  paid_on       TEXT NOT NULL,                       -- gym-local date
  reference     TEXT NOT NULL DEFAULT '',
  note          TEXT NOT NULL DEFAULT '',
  recorded_by   INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created_at    TEXT NOT NULL,
  voided_at     TEXT,
  voided_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
  void_reason   TEXT NOT NULL DEFAULT '',
  UNIQUE (gym_id, id),
  FOREIGN KEY (gym_id, member_id) REFERENCES members(gym_id, id)
) STRICT;
CREATE INDEX idx_payments_gym_date ON payments(gym_id, paid_on);
CREATE INDEX idx_payments_member ON payments(gym_id, member_id);
