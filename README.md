<div align="center">

# 🏋️ GYM OS

**Multi-Tenant Gym Management & Official WhatsApp Cloud API Automation Platform**

*One installation serves many gyms — strict tenant isolation, transactional rupee/paise ledgers, idempotent WhatsApp messaging, zero-build ES module dashboard, and optional n8n + Google Workspace companions.*

[![Version](https://img.shields.io/badge/version-1.0.0-0ea5e9?style=for-the-badge)](gymos/__init__.py)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](requirements.txt)
[![Flask](https://img.shields.io/badge/Flask-3.x-111827?style=for-the-badge&logo=flask&logoColor=white)](gymos/app.py)
[![SQLite](https://img.shields.io/badge/SQLite-WAL%20Mode-003B57?style=for-the-badge&logo=sqlite&logoColor=white)](gymos/db.py)
[![WhatsApp](https://img.shields.io/badge/WhatsApp-Meta%20Cloud%20API-25D366?style=for-the-badge&logo=whatsapp&logoColor=white)](docs/WHATSAPP_SETUP.md)
[![n8n](https://img.shields.io/badge/n8n-9%20Workflows-EA4B71?style=for-the-badge&logo=n8n&logoColor=white)](docs/N8N_WORKFLOWS.md)

[Quick Start](#-quick-start-2-minutes) · [Architecture](#-architecture) · [Features](#-core-capabilities) · [WhatsApp & n8n](#-whatsapp-automation--n8n-pipeline) · [Security](#-security--tenant-isolation) · [CLI & Ops](#-cli-backups--deployment) · [Docs](#-documentation)

</div>

---

## ✨ Why GYM OS?

Most small-gym setups break down because they treat a spreadsheet as a database and bolt unofficial WhatsApp scrapers on top. **GYM OS** takes the opposite stance:

> [!IMPORTANT]
> - **SQLite (WAL) is the system of record** — transactional payments, duplicate-safe messaging, and tenant isolation cannot be safely enforced in a spreadsheet. Google Sheets acts strictly as an optional **one-way reporting mirror**, and Google Forms acts as an **intake source**.
> - **Official Meta WhatsApp Cloud API only** — each gym authenticates with its own encrypted Meta Graph API credentials. Unofficial Web automation/scraping is never used.
> - **Zero-build frontend, zero runtime bloat** — pure Python/Flask backend + vanilla ES module SPA (`gymos/static/`) with strict Content Security Policy (`script-src 'self'`), no bundler, and no external CDN dependencies.
> - **Honest integration states** — nothing ever reports *"Connected"* without verified evidence from Meta, Google, or n8n.

---

## 🧭 Architecture

```mermaid
flowchart LR
    GF["Google Form"] -->|"Apps Script (Code.gs)"| WH["n8n Webhook (01)"]
    WH -->|"X-Gym-Intake-Key"| API["GYM OS Intake API (/api/intake/form)"]
    N8N["n8n Scheduler (every 15m) or Cron CLI"] -->|"Bearer gos_... token"| JOBS["GYM OS Jobs & Dispatcher"]
    OWNER["Gym Owner / Platform Admin"] -->|"Cookie Session + CSRF"| SPA["Vanilla ES Module SPA"]
    SPA --> API_CORE["GYM OS REST API (/api/*)"]
    API --> DB[("SQLite WAL\nComposite (gym_id, id) FKs")]
    API_CORE --> DB
    JOBS --> DB
    JOBS -->|"Per-gym Fernet-encrypted creds"| META["Meta WhatsApp Cloud API (v21.0)"]
    META -->|"HMAC-SHA256 Signed Webhooks"| HOOK["/webhooks/whatsapp/<gym-slug>"]
    HOOK --> DB
    DB -->|"Export API (08)"| SHEETS["Google Sheets (Read-only Mirror)"]
```

### Design Principles

| Principle | Implementation |
|---|---|
| **Money precision** | Stored internally as **integer paise**; API accepts rupees ($\le 2$ decimals) and returns numeric rupees via `gymos/validation.py`. |
| **Timezone-aware dates** | Gym-local dates (`YYYY-MM-DD`, default `Asia/Kolkata`) via an injectable `Clock`; UTC timestamps (`YYYY-MM-DDTHH:MM:SSZ`) everywhere else. |
| **Idempotent renewals** | `expiry_date` is inclusive (`expired` $\iff$ `expiry_date < today`). Early renewals extend from the current expiry so members never lose paid days. |
| **Interchangeable schedulers** | Use **n8n** (`00`–`08` workflows) or plain **cron** (`python -m gymos.cli run-due`) — both hit the exact same idempotent job engine. |

---

## 🚀 Core Capabilities

| Area | What GYM OS Delivers |
|---|---|
| **Members & Intake** | Full registration, edits, typed-confirmation deletion (preserving payment ledger history), duplicate detection (`phone` + normalized `name_key`), search/filter/sort, member profiles, CSV import/export, and Google Form webhook intake. |
| **Plans & Payments** | Configurable plans (`Monthly`, `Quarterly`, `Half-Yearly`, `Annual` starters), partial & full payments, automatic balance tracking, overpayment rejection, payment voiding with audit reasons, and multiple methods (`cash`, `upi`, `card`, `bank_transfer`, `other`). |
| **12-View SPA Dashboard** | Lazy-loaded vanilla ES module views: `Overview` (KPIs + charts), `Members`, `Member Profile`, `Add Member`, `Plans`, `Payments`, `Expiring`, `Expired`, `WhatsApp Automation`, `Reports`, `Settings`, and `Platform Admin`. |
| **WhatsApp Automation** | Automated `welcome`, `expiry_reminder` (default 2 days before), `expiry_notice` (+ status transition), `payment_reminder` (configurable cadence & cap), `renewal_confirmation`, and `daily_report` to the owner. |
| **Template Compliance Gate** | Built-in template editor with variable validation, Meta `UTILITY` category compliance check, automatic numbered placeholder mapping (`{{1}}`, `{{2}}`, …), and an **approval gate** (unapproved templates are blocked from live sends). |
| **Multi-Gym Platform** | `platform_admin` and `gym_owner` RBAC, gym onboarding with one-time temporary passwords (`must_change_password`), gym suspension (auto-revokes sessions), **"Act as"** support mode with audit logging, n8n token management, and platform error events. |
| **Safe Demo Sandbox** | One-command seed (`seed-demo`) populates 30 realistic dummy members with fake numbers; resettable from the UI (`POST /api/demo/reset`) and **hard-locked to `mock` delivery** inside the dispatcher. |

---

## ⚡ Quick Start (2 Minutes)

> **Prerequisites:** Python 3.11+ (tested with 3.13 in docs; `pip`). No database server, Node build step, or external accounts needed for local mode.

```bash
# 1. Clone the repository
git clone https://github.com/gamingwithsolex-ui/gymos.git
cd gymos

# 2. Install runtime dependencies
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. Initialize SQLite database & seed the 30-member demo gym
python -m gymos.cli migrate
python -m gymos.cli seed-demo
```

Start the development server with one-click demo login enabled:

**Linux / macOS:**
```bash
GYMOS_DEMO_PUBLIC_LOGIN=true python wsgi.py
```

**Windows PowerShell:**
```powershell
$env:GYMOS_DEMO_PUBLIC_LOGIN = "true"
python wsgi.py
```

Open **[http://127.0.0.1:8080](http://127.0.0.1:8080)** and click **Try the demo gym**. All WhatsApp messages in demo mode are simulated and logged locally — nothing leaves your machine.

### Onboard Your First Real Gym

```bash
# Create platform administrator
python -m gymos.cli create-admin --email admin@yourdomain.example --name "Platform Admin"

# Onboard a gym & owner (prints a one-time temporary password)
python -m gymos.cli create-gym \
  --name "Iron Forge Gym" \
  --owner-name "Ravi Kumar" \
  --owner-phone 9876543210 \
  --owner-email ravi@example.com \
  --prefix IFG
```

---

## 💬 WhatsApp Automation & n8n Pipeline

GYM OS enforces a **4-point live send gate** before transmitting any message to Meta's Graph API:

1. `GYMOS_WHATSAPP_MODE=live` on the server (`mock` and `disabled` never call Meta)
2. Target gym is **not** a demo gym (`is_demo = 0`)
3. Gym's encrypted Meta credentials (`phone_number_id`, `waba_id`, `access_token`, `app_secret`, `verify_token`) are saved
4. The target message template is marked **Approved**

Missing any condition causes the message to fail/skip transparently with an explicit reason — never silently dropped or faked.

### Three-Layer Duplicate Prevention

1. **Daily run ledger (`automation_runs`)** — each job runs at most once per gym-local day at the gym's configured send time.
2. **Database idempotency keys (`UNIQUE(gym_id, idempotency_key)`)** — e.g. `welcome:{member_id}`, `expiry_reminder:{member_id}:{expiry_date}`, `renewal:{period_id}`, `daily_report:{gym_id}:{date}`.
3. **Smart error classification (`gymos/whatsapp/errors.py`)** — permanent Meta codes (`190`, `131026`, `131047`, `132xxx`) stop immediately; transient `429`/`5xx`/timeouts retry with exponential backoff. Inbound webhooks verify `X-Hub-Signature-256` and honour `STOP` / `UNSUBSCRIBE` opt-outs immediately.

### 9 Importable n8n Workflows (`n8n/workflows/`)

| ID | Workflow | Trigger | Responsibility |
|---|---|---|---|
| `00` | **Dispatch Queue** | Every 5 min | Dispatches queued and retry-due WhatsApp messages (`POST /api/n8n/dispatch`) |
| `01` | **New Member Registration** | Webhook | Receives Google Form submissions via Apps Script and calls `POST /api/intake/form` |
| `02` | **Membership Expiry Checker** | Every 15 min | Runs `expiry_reminders` per active gym in its own timezone |
| `03` | **Expiry Notification** | Every 15 min | Runs `expiry_notices` and flips expired memberships |
| `04` | **Payment Reminder** | Every 15 min | Runs configurable `payment_reminders` for partial/unpaid balances |
| `05` | **Daily Owner Report** | Every 15 min | Sends `daily_report` summary to each gym owner at their configured time |
| `06` | **Membership Renewal** | Webhook + 10 min | Ensures queued renewal confirmations are promptly dispatched |
| `07` | **Error Monitoring** | Error Trigger | Scrubs phone numbers and reports workflow failures to Platform Events |
| `08` | **Sheets Mirror** | Every 30 min | Mirrors Members, Payments, Plans, Logs, and Config to each gym's Google Sheet |

> [!TIP]
> Validate all workflow JSON exports statically at any time:
> ```bash
> python scripts/validate_workflows.py
> ```

---

## 🔒 Security & Tenant Isolation

GYM OS treats tenant isolation as a structural invariant across every layer:

- **Zero client-supplied tenant IDs** — `g.gym_id` is derived exclusively from the authenticated server session (`auth.require_gym`) or platform-token/admin handlers.
- **Database-level composite foreign keys** — child tables reference parent records by `(gym_id, id)` (`gymos/migrations/0001_core.sql` – `0003_automation.sql`), and cross-tenant ID lookups return `404 Not Found` to prevent existence leaks.
- **Encrypted secrets at rest** — per-gym Meta access tokens, app secrets, and verify tokens are encrypted with **Fernet** (`GYMOS_ENCRYPTION_KEY`) in `gym_secrets` and are **write-only** through the API (returning only masked hints).
- **Hardened HTTP & Auth defaults** — `scrypt` password hashing, strict password policy ($\ge 10$ chars with letters + numbers), idle & absolute session expiry, CSRF header enforcement on state-changing requests, per-IP/login rate limiting, SSRF guards on n8n webhooks in production, and strict CSP headers (`script-src 'self'`, `frame-ancestors 'none'`).
- **Fail-fast production checks** — `GYMOS_ENV=production` refuses to boot without `GYMOS_ENCRYPTION_KEY` and `GYMOS_COOKIE_SECURE=true`.

---

## 🛠️ CLI, Backups & Deployment

<details>
<summary><strong>📌 Complete CLI Reference (<code>python -m gymos.cli</code>)</strong></summary>

| Command | Description |
|---|---|
| `gen-key` | Print a fresh Fernet `GYMOS_ENCRYPTION_KEY` |
| `migrate` | Apply idempotent SQLite migrations (`data/gymos.db` by default) |
| `create-admin --email ... [--name ...]` | Create a `platform_admin` user |
| `create-gym --name ... --owner-name ... --owner-phone ... --owner-email ...` | Onboard a gym, owner user, temporary password, and starter plans |
| `create-token [--name n8n]` | Issue a hashed `gos_...` bearer token for n8n |
| `seed-demo [--reset]` | Create or reset the 30-member demo gym |
| `run-due [--gym SLUG] [--include-demo]` | Execute all due automation jobs and dispatch queued messages |
| `dispatch [--gym SLUG] [--limit 100]` | Send queued / retry-due messages only |
| `run-job JOB --gym SLUG [--dry-run] [--no-dispatch]` | Run `expiry_reminders`, `expiry_notices`, `payment_reminders`, `daily_report`, or `all` immediately |

</details>

<details>
<summary><strong>💾 Online SQLite Backups & Restore (<code>scripts/backup_db.py</code>)</strong></summary>

Safe to run while GYM OS is serving traffic (uses SQLite's online backup API, verifies `PRAGMA integrity_check` + `PRAGMA foreign_key_check`, sets `0600` permissions, and prunes old snapshots):

```bash
# Create & verify backup (keep latest 14)
python scripts/backup_db.py backup --db data/gymos.db --dest data/backups --keep 14

# Verify an existing backup file
python scripts/backup_db.py verify data/backups/gymos-YYYYMMDD-HHMMSS.db

# Restore (stop the app first)
python scripts/backup_db.py restore data/backups/gymos-YYYYMMDD-HHMMSS.db --db data/gymos.db --yes
```

> **Note:** `GYMOS_ENCRYPTION_KEY` is intentionally stored outside the database. Back up your encryption key separately so stored WhatsApp credentials remain decryptable after a restore.

</details>

<details>
<summary><strong>🐳 Deployment Options (Docker, Systemd + Caddy, Procfile)</strong></summary>

1. **Docker** (`Dockerfile`) — runs `python -m gymos.cli migrate` followed by single-worker, 8-thread `gunicorn wsgi:app` on port `8080` with `/api/health` healthcheck (single-worker by design for SQLite WAL & single-flight job locking).
2. **Linux VPS (`systemd` + `Caddy`)** — hardened unit in [`deploy/gymos.service`](deploy/gymos.service), automatic Let's Encrypt HTTPS reverse proxy in [`deploy/Caddyfile`](deploy/Caddyfile), and cron schedule in [`deploy/crontab.example`](deploy/crontab.example).
3. **PaaS / Procfile** — [`Procfile`](Procfile) defines `release` (`migrate`) and `web` (`gunicorn`).

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) and [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) for all environment variables and production hardening steps.

</details>

---

## 🧪 Testing & Verification

Test suites use dummy phone numbers, an injected `FixedClock`, and a fake HTTP client — no test contacts Meta, Google, or n8n.

```bash
# Install test dependencies
pip install -r requirements-dev.txt
playwright install chromium   # only needed for tests/e2e

# Backend, security, automation, backup & workflow validation suites
python -m pytest tests --ignore=tests/e2e

# Real-browser UI end-to-end suite (Playwright + Chromium)
python -m pytest tests/e2e

# Standalone static validation of all 9 n8n workflows
python scripts/validate_workflows.py
```

See [`docs/TESTING.md`](docs/TESTING.md) for the complete test matrix (322 backend + 25 Playwright E2E tests documented), known non-tested boundaries (live Meta/n8n/Google/Docker runtime), and the **9-step live go-live checklist**.

---

## 📂 Repository Structure

```text
gymos/
├── gymos/                 # Core application package
│   ├── api/               # REST blueprints (auth, members, plans, payments, automation, intake, n8n, webhooks, platform)
│   ├── automation/        # Job definitions and single-flight scheduler
│   ├── commands/          # CLI subcommands (core, demo, jobs)
│   ├── migrations/        # Idempotent SQLite DDL migrations (0001–0003)
│   ├── services/          # Business logic, tenant-scoped queries, CSV importer, demo seeder
│   ├── static/            # Zero-build vanilla ES module SPA (12 views, charts, CSS, router)
│   └── whatsapp/          # Meta Cloud API client, error classifier, mock transport, HMAC webhook
├── n8n/                   # 9 importable n8n workflow JSONs + credentials guide
├── google/                # Apps Script (Code.gs), Sheets schema, CSV templates
├── scripts/               # Online SQLite backup/restore & n8n static workflow validator
├── deploy/                # systemd unit, Caddyfile, crontab example
├── tests/                 # Unit, integration, security, backup, Apps Script & Playwright E2E tests
└── docs/                  # 12 operational & architectural guides
```

---

## 📚 Documentation

| Document | Audience & Purpose |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System boundaries, conventions, tenant isolation rules & full REST API contract |
| [`docs/INSTALLATION.md`](docs/INSTALLATION.md) | Local setup, admin creation, gym onboarding & CLI reference |
| [`docs/CONFIGURATION.md`](docs/CONFIGURATION.md) | Server environment variables, dashboard schedules & template settings |
| [`docs/WHATSAPP_SETUP.md`](docs/WHATSAPP_SETUP.md) | Meta Business / WABA setup, permanent tokens, webhooks & template approvals |
| [`docs/N8N_WORKFLOWS.md`](docs/N8N_WORKFLOWS.md) | Importing and configuring the 9 n8n automation workflows |
| [`docs/GOOGLE_SHEETS_SETUP.md`](docs/GOOGLE_SHEETS_SETUP.md) | Google Form Apps Script intake & read-only Sheets reporting mirror |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Production hosting, HTTPS, backups & upgrades |
| [`docs/TESTING.md`](docs/TESTING.md) | Test coverage, honest limitations & live environment checklist |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | Common symptoms, error codes & diagnostics |
| [`docs/CLIENT_ONBOARDING.md`](docs/CLIENT_ONBOARDING.md) | Step-by-step checklist for onboarding a paying gym |
| [`docs/OWNER_GUIDE.md`](docs/OWNER_GUIDE.md) | Day-to-day operational hand-out for gym owners |
| [`docs/PRICING_AND_MAINTENANCE.md`](docs/PRICING_AND_MAINTENANCE.md) | Infrastructure costs, Meta template billing & upkeep estimates |

---

<div align="center">
<sub>Maintained by <a href="https://github.com/gamingwithsolex-ui">@gamingwithsolex-ui</a></sub>
</div>
