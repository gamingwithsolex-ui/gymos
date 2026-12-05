# GYM OS — Architecture & API contract

Single source of truth for everyone building a part of the system. **Read fully before coding.**

## 1. Shape of the system

```
 Google Form ─► Apps Script ─► n8n (Webhook) ─► GYM OS  /api/intake/form  (per-gym intake key)
 n8n (Schedule, every 15 min) ─► GYM OS /api/n8n/…  (platform bearer token) ─► jobs run per gym, per gym's own schedule
 GYM OS ─► Meta WhatsApp Cloud API (official Graph API, per-gym credentials, encrypted at rest)
 Meta ─► GYM OS /webhooks/whatsapp/<gym-slug>   (delivery status, STOP opt-out; HMAC verified)
 n8n ◄─ GYM OS /api/n8n/export/…  ─► Google Sheets (read-only mirror/reporting copy of each gym's data)
 Owner browser ─► Dashboard (static SPA) ─► /api/*   (cookie session + CSRF)
```

* **System of record = GYM OS database (SQLite, WAL).** Google Sheets is (a) an import source and (b) a mirror kept in
  sync by n8n. Rationale: transactional payments, tenant isolation, idempotent messaging and audit are not safely
  achievable on a spreadsheet. State this honestly in docs.
* **Sending WhatsApp = GYM OS**, using each gym's own Cloud API credentials. n8n orchestrates (schedule, loop over gyms,
  error monitoring, Sheets mirror). Reason: per-gym secrets stay encrypted in one place; sends are idempotent/logged.
* **n8n and cron are interchangeable schedulers**: `python -m gymos.cli run-due` does what the n8n tick does.
* Python 3.11+, Flask, stdlib `sqlite3`, `requests`, `cryptography`. No build step; SPA is vanilla ES modules,
  no CDN, no inline scripts (CSP `script-src 'self'`). Inline `style=""` attributes are allowed; `<style>` blocks are not.

## 2. Conventions (all code)

* Money: stored as **integer paise**. API accepts rupees (number or string, ≤2 decimals; use `validation.parse_money`)
  and returns rupees as numbers (`validation.to_rupees`). Field names have no `_paise` suffix in the API.
* Dates: `YYYY-MM-DD` gym-local (gym timezone, default Asia/Kolkata). Timestamps: UTC `YYYY-MM-DDTHH:MM:SSZ`.
  "Today" is always `rt.clock.today(gym["timezone"])` — **never** `date.today()` / `datetime.now()` (tests use `FixedClock`).
* `expiry_date` = last valid day (inclusive). A member is `expired` iff `expiry_date < today`. See `gymos/dates.py`.
  "Expires in exactly two days" ⇔ `expiry_date == today + 2`.
* Errors: `{"error": {"code","message","fields"?,"request_id"}}` via `gymos.errors` (`ValidationError`, `NotFound`, `Conflict`,
  `Forbidden`, …). Validation: `gymos.validation` (`Fields`, `req_text`, `req_phone`, `req_money`, `req_date`…).
* Lists: `{"items":[…], "total":n, "limit":n, "offset":n}`. Single objects: `{"member": {...}}` (key = noun).
* Never log or return secrets; phones in logs/audit are masked (`validation.mask_phone`); API returns full member phone to the owner of that gym only.
* Every service function: `fn(rt, db, gym_id, …)`. Writes are wrapped in `with db.tx():`. **No network calls inside a transaction.**
* Services must not import Flask (except `api/*`). `gymos.audit.record(db, rt, action, entity_type=, entity_id=, details=, gym_id=)`
  for every state change (action names `entity.verb`, e.g. `member.created`, `payment.recorded`, `member.deleted`).

## 3. Tenant isolation (the most important rule)

1. `g.gym_id` comes only from the session (`auth.require_gym`). **No endpoint accepts a gym id from the client**,
   except `/api/platform/*` (admin-only) and `/api/n8n/*` (platform token; the handler validates the gym exists/active).
2. Every SQL statement on a tenant table filters `gym_id = ?` (including `UPDATE`/`DELETE` by id: `WHERE gym_id=? AND id=?`).
   Object lookups by id from another gym return **404**, never 403 (no existence leak).
3. Schema backs this up: child tables reference parents by composite `(gym_id, id)` FKs (see migrations 0002/0003).
4. WhatsApp tokens/secrets: `gym_secrets` (Fernet via `rt.box`), write-only through the API (only a `hint` comes back).
5. Demo gyms (`gyms.is_demo=1`) can **never** send real WhatsApp: the dispatcher forces `delivery_mode='mock'` for them
   regardless of configuration. Production gyms use `cfg.whatsapp_mode` (`live`|`mock`|`disabled`).

## 4. Modules and owners (do not edit files you do not own; ask the lead)

Shared, owned by lead, **read-only for agents**: `config.py errors.py clock.py crypto.py dates.py validation.py db.py runtime.py
audit.py auth.py ratelimit.py app.py cli.py api/__init__.py api/util.py api/auth_api.py commands/core.py migrations/0001-0003`.
(If you need a change in these, add a migration of your own or message the lead in your final report.)

| Owner | Files |
|---|---|
| **A core** | `services/{gyms,plans,members,payments,stats,demo,importer}.py`, `api/{gym,plans,members,payments,dashboard,reports,audit_api,platform,demo}.py`, `commands/demo.py`, migration `0004_*.sql` (if needed) |
| **B automation** | `whatsapp/*`, `services/{settings,messages,integrations}.py`, `automation/*`, `api/{automation,integrations,n8n,intake,webhooks,platform_tokens}.py`, `commands/jobs.py`, migration `0005_*.sql` (if needed) |
| **C frontend** | everything under `static/` |
| **D n8n/Google** | `n8n/**`, `google/**`, `scripts/validate_workflows.py`, docs `N8N_WORKFLOWS.md GOOGLE_SHEETS_SETUP.md WHATSAPP_SETUP.md` |

## 5. A ↔ B interface (exact signatures)

Implemented by **B** (`services/messages.py`):
```python
enqueue(rt, db, gym_id, kind, *, member_id=None, extra=None, idempotency_key, recipient="member") -> dict | None
  # kind ∈ welcome|expiry_reminder|expiry_notice|payment_reminder|renewal_confirmation|daily_report|test
  # Builds display-ready template variables itself from DB rows (+`extra`), renders body_preview, inserts a `messages` row
  # (status 'queued') idempotently (UNIQUE gym_id+idempotency_key → returns the existing row, never a second one).
  # Returns None (and writes nothing) if the kind is disabled in automation settings, the member has opted out, or the
  # gym master switch is off. Safe to call inside the caller's transaction. NEVER does network I/O.
dispatch_due(rt, db, gym_id=None, *, limit=50) -> dict   # sends queued/retry-due messages; network I/O; returns counts
dispatch_soon(rt, db, gym_id) -> None                      # best-effort dispatch_due(limit=10); swallows all exceptions
```
Idempotency keys: `welcome:{member_id}` · `renewal:{period_id}` · `expiry_reminder:{member_id}:{expiry_date}` ·
`expiry_notice:{member_id}:{expiry_date}` · `payment_reminder:{member_id}:{balance_since}:{n}` · `daily_report:{gym_id}:{date}`.
`extra` for renewal: `{"period_id": int, "amount_paid_paise": int}`.

Implemented by **B** (`services/settings.py`): `init_gym_defaults(rt, db, gym_id)` — creates the `gym_settings` row and the six
`message_templates` rows with defaults (idempotent); `get_automation(db, gym_id) -> dict` (defaults merged, see §7).

Implemented by **A**:
```python
services.members.register_member(rt, db, gym_id, data: dict, *, source="dashboard", actor_user_id=None, external_ref=None, notify=True) -> dict(member)
services.members.renew_member(rt, db, gym_id, member_id, data: dict, *, actor_user_id=None, notify=True) -> dict(member=…, period=…, payment=…|None)
services.members.sync_statuses(rt, db, gym_id) -> list[dict]   # persist active→expired for expiry_date < today; returns newly-expired member rows
services.members.get_member_row(db, gym_id, member_id) -> dict | None     # raw row (phone E.164, *_paise) for B's use
services.members.row_to_api(row, today, expiring_window_days) -> dict      # API shape (§6)
services.payments.record_payment(rt, db, gym_id, member_id, data, *, actor_user_id=None, purpose="balance") -> dict
services.stats.daily_summary(rt, db, gym_id, on_date: date, *, expiring_window_days=7, recent_expired_days=7) -> dict
  # keys: date, total_members, active_members, expiring_soon, recently_expired, new_today, collected_today_paise,
  #       outstanding_total_paise, renewals_today   (all ints)
services.demo.seed_demo_gym(rt, db, *, reset=False) -> int(gym_id)   # 30 members etc.; uses notify=False; fixed RNG seed; relative to rt.clock today
```
`register_member`/`renew_member` do their own `db.tx()`, call `messages.enqueue(...)` inside it when `notify`, and **do not dispatch**;
the API handler calls `messages.dispatch_soon(rt, db, gym_id)` after the request's work is committed.

## 6. REST API (cookie session + `X-CSRF-Token` on writes unless noted). Gym-scoped = `require_gym`.

### 6.1 Auth (lead, done)
`GET /api/auth/config` · `POST /api/auth/login {email,password}` · `POST /api/auth/demo-login` · `POST /api/auth/logout` ·
`GET /api/auth/me` → `{user:{id,email,name,role,gym_id,must_change_password}, gym:{id,name,slug,owner_name,timezone,is_demo}|null, csrf_token, mode:'demo'|'production', acting_gym_id}` ·
`POST /api/auth/change-password {current_password,new_password}`.

### 6.2 A — core (gym-scoped)
| Method & path | Notes |
|---|---|
| `GET /api/gym` / `PUT /api/gym` | profile `{id,name,slug,owner_name,owner_phone,contact_phone,contact_email,address,timezone,member_prefix,is_demo,has_logo}`; PUT edits name, owner_name, owner_phone, contact_phone, contact_email, address |
| `PUT /api/gym/logo {content_type, data_base64}` · `GET /api/gym/logo` (image bytes, 404 if none) · `DELETE /api/gym/logo` | ≤512 KB; verify magic bytes png/jpeg/webp |
| `GET/POST /api/plans` · `PUT/DELETE /api/plans/<id>` | plan `{id,name,duration_unit,duration_count,price,description,is_active,member_count}`; `?include_inactive=1`; DELETE archives (is_active=0) if members reference it, else hard-deletes; unique name per gym (409) |
| `GET /api/members` | `?q=&status=all|active|expiring|expired&payment=all|paid|partial|unpaid|due&plan_id=&sort=name|expiry|joined|balance&dir=asc|desc&limit&offset` → `{items,total,limit,offset,counts:{all,active,expiring,expired,due}}`. `q` matches name/code/phone (digits). `expiring` = active and `0 ≤ days_left ≤ settings.expiring_window_days` |
| `POST /api/members` | body `{full_name, phone, plan_id, joining_date?, start_date?, initial_payment?, payment_method?, notes?, whatsapp_opt_in?}` → 201 `{member}`; fee = plan price; expiry via `dates.compute_expiry`; duplicate (same phone **and** name_key) → 409 `duplicate_member` + `existing_member_code`; initial_payment > fee → 422 |
| `GET /api/members/<id>` | `{member, periods:[{id,plan_name,start_date,end_date,fee,kind,created_at}], payments:[payment], messages:[last 20 for member: {id,kind,status,sent_at,body_preview}]}` |
| `PUT /api/members/<id>` | edit `full_name, phone, notes, whatsapp_opt_in, joining_date` |
| `DELETE /api/members/<id>` | body `{confirm: "<member_code>"}` must match, else 422; payments keep ledger rows (member_id→NULL, code kept) |
| `POST /api/members/<id>/renew` | `{plan_id?(default current), start_date?(default dates.renewal_start), amount_paid?, method?, discount?, reference?}` → `{member, period, payment|null}`; adds fee to `total_fee_paise`; enqueues renewal_confirmation |
| `POST /api/members/<id>/payments` | `{amount, method, paid_on?, reference?, note?}` → 201 `{payment, member}`; amount ≤ balance else 422 `overpayment`; methods cash/upi/card/bank_transfer/other |
| `GET /api/payments` | `?from=&to=&method=&q=&include_voided=0&limit&offset` → `{items,total,…, totals:{collected, count}}`; payment `{id,member_id,member_code,member_name,amount,method,purpose,paid_on,reference,note,created_at,voided_at,void_reason}` |
| `POST /api/payments/<id>/void {reason}` | reverses `paid_paise`; audit |
| `GET /api/members/export.csv` · `POST /api/members/import {csv, dry_run}` | import creates members (source `import`, `notify=False`), returns `{created, skipped:[{row,reason}], errors:[…]}` |
| `GET /api/dashboard/overview` | `{kpis:{total_members,active_members,expiring_soon,expired_recent,new_today,collected_today,collected_month,outstanding_total,renewals_today}, growth:[{month,new_members,total_members}×12], collections:[{date,amount}×30], recent_activity:[{ts,type,text}×15], expiring_preview:[member×5], mode}` |
| `GET /api/reports/daily?date=` | same numbers as `daily_summary` in API form + `payments:[…]` |
| `GET /api/reports/summary?from=&to=` | `{totals, by_method, by_day, by_plan, new_members, renewals}` |
| `GET /api/reports/payments.csv?from=&to=` | CSV download |
| `GET /api/audit?limit&offset&action=` | own gym's audit log (owner) |
| `POST /api/demo/reset` | only if effective gym `is_demo` → reseed (409/403 otherwise) |

Member API shape: `{id, member_code, full_name, phone, plan_id, plan_name, joining_date, start_date, expiry_date, total_fee, amount_paid, balance, payment_status:'paid'|'partial'|'unpaid', status:'active'|'expired', days_left, expiring_soon, whatsapp_opt_in, notes, source, registered_at}` (`status` computed from today, `days_left` negative when expired).

### 6.3 A — platform admin (`require_admin`)
`GET /api/platform/overview` · `GET /api/platform/gyms` (with member counts, last activity, whatsapp state) ·
`POST /api/platform/gyms {name, slug?, owner_name, owner_phone, owner_email, contact_phone?, contact_email?, address?, member_prefix?}` → 201
`{gym, owner, temporary_password}` (shown once; owner `must_change_password=1`; default plans; calls `settings.init_gym_defaults`) ·
`PATCH /api/platform/gyms/<id> {status}` (suspend ⇒ sessions deleted) · `POST /api/platform/gyms/<id>/act-as` · `POST /api/platform/act-as/stop` ·
`POST /api/platform/gyms/<id>/reset-owner-password` → `{temporary_password}` · `GET /api/platform/audit?gym_id=` .

### 6.4 B — automation (gym-scoped)
* `GET/PUT /api/automation/settings` (§7) · `GET /api/automation/templates` · `PUT /api/automation/templates/<key>` · `POST /api/automation/templates/<key>/check`
* `GET /api/automation/messages?status=&kind=&q=&limit&offset` → `{items:[{id,kind,member_code,member_name,recipient_masked,status,delivery_mode,provider_status,attempts,body_preview,error_message,skip_reason,created_at,sent_at}],total,…}` · `POST /api/automation/messages/<id>/retry`
* `GET /api/automation/runs?limit` · `POST /api/automation/run {job, dry_run?}` job ∈ `expiry_reminders|expiry_notices|payment_reminders|daily_report|all` · `GET /api/automation/preview?job=` (who would be messaged now)
* `POST /api/automation/test-message` → sends a `test` message to the **owner's** number only
* `GET /api/integrations` → `{whatsapp,sheets,form,n8n,templates}` each `{state:'connected'|'pending'|'disconnected'|'misconfigured'|'mock'|'demo', label, detail, last_check_at, checks:[{name,ok,detail}], …}`; never claims `connected` without evidence
* `PUT /api/integrations/whatsapp {phone_number_id, waba_id, access_token?, app_secret?, verify_token?}` (secrets write-only; response returns hints) · `POST /api/integrations/whatsapp/validate`
* `PUT /api/integrations/sheets {spreadsheet_id}` · `POST /api/integrations/sheets/validate` · `PUT /api/integrations/form {form_url}` · `POST /api/integrations/form/rotate-key` (returns key once) · `PUT /api/integrations/n8n {webhook_url}` · `POST /api/integrations/n8n/validate`
* `GET /api/integrations/webhook-info` → `{callback_url, verify_token_hint}` for Meta's webhook setup

### 6.5 B — platform automation (platform token `Authorization: Bearer gos_…`, not cookie)
`GET /api/n8n/gyms?include_demo=0` → `{items:[{id,slug,name,timezone,is_demo,sheets_spreadsheet_id,sheets_enabled}]}` · `POST /api/n8n/jobs/<job>/run {gym_id, respect_schedule, force?}` → `{status:'ran'|'skipped'|'failed', reason, counts}` ·
`POST /api/n8n/tick {gym_id?}` (all due jobs + dispatch) · `POST /api/n8n/dispatch {gym_id?}` · `POST /api/n8n/errors {workflow,node,message,execution_id,gym_id?}` ·
`GET /api/n8n/export/<members|payments|plans|logs|config>?gym_id=` → `{headers:[…], rows:[[…]]}` · `POST /api/n8n/sheets-synced {gym_id, rows}` ·
`POST /api/n8n/ping` (health for the workflow) ·
Admin (cookie, `require_admin`): `GET/POST /api/platform/tokens` (plaintext returned once) · `DELETE /api/platform/tokens/<id>` · `GET /api/platform/events` · `POST /api/platform/events/<id>/ack`.

### 6.6 B — public machine endpoints
* `POST /api/intake/form` — header `X-Gym-Intake-Key: gif_…` (per gym; only its sha256 stored). Body `{response_id, full_name, phone, plan, joining_date?, amount_paid?, whatsapp_opt_in?(default true; explicit false is honoured), submitted_at?}`.
  `201 {status:'created', member_code, expiry_date}` · `200 {status:'duplicate', member_code}` · `422` validation · `401` bad key. Idempotent on `response_id` (`members.external_ref`) and on phone+name.
* `GET|POST /webhooks/whatsapp/<gym_slug>` — Meta verification handshake (per-gym verify token) and delivery-status/inbound events;
  POST requires valid `X-Hub-Signature-256` (HMAC-SHA256 with the gym's app secret) else 403; updates only that gym's messages;
  inbound text `STOP`/`UNSUBSCRIBE` ⇒ `whatsapp_opt_in=0`.

## 7. Automation settings (B owns validation; stored in `gym_settings.automation_json`)
```json
{"enabled": true, "expiring_window_days": 7, "recent_expired_days": 7,
 "welcome": {"enabled": true}, "renewal_confirmation": {"enabled": true},
 "expiry_reminder": {"enabled": true, "days_before": 2, "send_time": "09:00"},
 "expiry_notice": {"enabled": true, "send_time": "09:00"},
 "payment_reminder": {"enabled": true, "first_after_days": 3, "repeat_every_days": 7, "max_reminders": 3, "min_balance": 1, "send_time": "10:00"},
 "daily_report": {"enabled": true, "send_time": "21:00"}}
```
`send_time` is gym-local 24h `HH:MM`. With `respect_schedule`, a job runs for a gym once per gym-local date after its `send_time`
(recorded in `automation_runs`); n8n triggers every 15 minutes.

## 8. WhatsApp templates (B)
Template keys & internal variable names (positional order = Meta `{{1}}…`):
`welcome: member_name, gym_name, plan_name, expiry_date, member_code` ·
`expiry_reminder: member_name, expiry_date, gym_name, gym_phone` ·
`expiry_notice: member_name, expiry_date, gym_name, gym_phone` ·
`payment_reminder: member_name, balance, gym_name, gym_phone` ·
`renewal_confirmation: member_name, plan_name, new_expiry_date, amount_paid, balance, gym_name` ·
`daily_report: owner_name, report_date, gym_name, total_members, active_members, expiring_soon, recently_expired, new_today, collected_today, outstanding_total, renewals_today`.
Internal bodies use `{{member_name}}`; the Cloud API call sends the template **by name** with ordered `body` parameters
(`{"type":"template","template":{"name":meta_name,"language":{"code":lang},"components":[{"type":"body","parameters":[{"type":"text","text":v}…]}]}}`).
Values are single-line (no newlines/tabs, ≤1024 chars) as Meta requires. Messages go to members **outside the 24 h window**, so they must be approved templates;
mock mode renders locally and is labelled `mock` everywhere.

## 9. Frontend contract (C)
Hash-routed SPA: `#/overview #/members #/members/<id> #/add-member #/plans #/payments #/expiring #/expired #/automation #/reports #/settings`
and for platform admins `#/platform/gyms #/platform/tokens #/platform/events`. All writes send `X-CSRF-Token` from `/api/auth/me`/login.
A persistent banner distinguishes **DEMO** from production (`mode`). No control may exist without a working handler.
