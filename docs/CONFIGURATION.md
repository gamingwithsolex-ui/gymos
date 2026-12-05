# Configuration

Two layers: **server settings** (environment variables, set by the platform operator) and **gym settings** (set by each gym
owner in the dashboard). Secrets never appear in the dashboard after saving, in API responses, in logs, or in the repository.

## 1. Environment variables

Loaded from the real environment, or from `.env.<GYMOS_ENV>` / `.env` in the working directory (real environment wins).

| Variable | Default | Meaning |
|---|---|---|
| `GYMOS_ENV` | `development` | `production` turns on strict checks |
| `GYMOS_DB_PATH` | `data/gymos.db` | SQLite file. Must be on a persistent disk |
| `GYMOS_BASE_URL` | `http://localhost:8080` | Public URL, no trailing slash (used in webhook URLs and links) |
| `GYMOS_ENCRYPTION_KEY` | *(required in production)* | Fernet key for stored WhatsApp credentials. `python3 -m gymos.cli gen-key`. **Back it up separately from the database** |
| `GYMOS_COOKIE_SECURE` | `true` in production | Session cookie `Secure` flag; production refuses `false` |
| `GYMOS_TRUST_PROXY_HEADERS` | `false` | `true` only behind your own reverse proxy (so rate limits use the real client IP) |
| `GYMOS_WHATSAPP_MODE` | `mock` | `mock` records messages and never sends · `live` calls Meta (per-gym credentials still required) · `disabled` |
| `GYMOS_WHATSAPP_API_VERSION` | `v21.0` | Graph API version |
| `GYMOS_WHATSAPP_API_BASE` | `https://graph.facebook.com` | Override only for tests |
| `GYMOS_ENABLE_DEMO` | `true` (dev) / `false` (prod) | Allow the demo gym |
| `GYMOS_DEMO_PUBLIC_LOGIN` | `false` | Show "Try the demo gym" on the sign-in page |
| `GYMOS_ALLOW_PRIVATE_WEBHOOKS` | `true` (dev) / `false` (prod) | Allow n8n webhook URLs on private networks (SSRF guard) |
| `GYMOS_SESSION_IDLE_MINUTES` / `GYMOS_SESSION_ABSOLUTE_HOURS` | `120` / `12` | Session lifetimes |
| `GYMOS_RATE_LIMIT_PER_MIN` / `GYMOS_LOGIN_RATE_PER_MIN` | `300` / `10` | Per-client limits |
| `GYMOS_LOG_LEVEL` | `INFO` | |

Templates: `.env.example` (development), `.env.production.example` (production). Never commit a filled-in copy.

**Live mode safety:** a gym only sends real WhatsApp messages when (1) `GYMOS_WHATSAPP_MODE=live`, (2) the gym is not a demo
gym, (3) the gym's credentials are saved, and (4) the template for that message is marked approved. Missing any one of these,
the message is recorded as failed/blocked with the reason: nothing is silently dropped and nothing is faked as sent.

## 2. Gym settings (dashboard)

### Settings → Gym profile
Name, owner, contact phone/email, address, logo (shown in the sidebar), timezone (default `Asia/Kolkata`).

### Settings → Integrations
A validation screen: every integration shows its state with evidence. Possible states: **Connected** (verified),
**Pending** (credentials not complete or not yet verified), **Misconfigured** (verification failed, reason shown),
**Mock / Demo** (simulated). Nothing is "Connected" without a successful check.

| Integration | Fields | Notes |
|---|---|---|
| WhatsApp Cloud API | Phone Number ID, WhatsApp Business Account ID, access token, app secret, verify token | Secrets are write-only. **Verify with Meta** calls the Graph API with the saved values |
| Google Form | form URL, intake key | Rotating the key invalidates the old one immediately; shown once |
| Google Sheets | spreadsheet ID | Mirror target for the n8n workflow 08 |
| n8n | webhook URL (optional) | Used for notifications to n8n; must be https in production |

### WhatsApp automation → Schedules
| Automation | Defaults | Options |
|---|---|---|
| Welcome message | on | on/off |
| Renewal confirmation | on | on/off |
| Expiry reminder | on, **2 days before**, 09:00 | days before (1–30), send time |
| Expiry notice (+ status update) | on, 09:00 | send time |
| Payment follow-up | on, first after 3 days, repeat every 7 days, at most 3, 10:00 | first-after, repeat interval, maximum, send time |
| Daily owner report | on, 21:00 | send time |
| Master switch | on | pauses everything for the gym |

Each job runs at most once per gym-local day per message (and at most once per member per cycle), so changing a time
or re-running never produces duplicates. **Preview** shows exactly who would be messaged; **Run now** executes immediately
(demo gyms always simulate).

### WhatsApp automation → Templates
Edit text, Meta template name, language and category; the compliance check flags unknown/missing variables and non-UTILITY
categories. Mark the approval status as Meta shows it. Details: WHATSAPP_SETUP.md.

### Settings → Account & security
Change password. Passwords: at least 10 characters with letters and numbers.

### Settings → Audit log
Who changed what and when (member edits, payments, settings, logins, act-as sessions). Secrets are never recorded.

## 3. Platform settings (administrator)
* **Gyms**: onboard, suspend/reactivate, reset an owner's password, **Act as** (banner shown; recorded in that gym's audit log).
* **Automation tokens**: bearer tokens (`gos_…`) for n8n. Stored hashed, shown once, revocable.
* **Platform events**: errors reported by n8n workflows; acknowledge when handled.
