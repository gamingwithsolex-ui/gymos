# n8n workflows

n8n is **optional but recommended**: it is the scheduler, the Google-Form gateway, the error monitor and the Sheets mirror.
GYM OS itself sends WhatsApp messages (with each gym's own encrypted credentials); n8n never holds WhatsApp secrets.
No n8n? Use cron: `python3 -m gymos.cli run-due` every 15 minutes (see `deploy/crontab.example`). Do not run both for the same
gym unless you like redundancy: it is safe (every message is idempotent), just pointless.

Files: `n8n/workflows/*.json` (JSON exports) · credentials: `n8n/credentials.example.md` · validator: `python3 scripts/validate_workflows.py`.

## The workflows

| # | Name | Trigger (Asia/Kolkata) | What it does |
|---|---|---|---|
| 00 | Dispatch Queue | every 5 min | `POST /api/n8n/dispatch`: sends queued / retry-due messages |
| 01 | New Member Registration | webhook `POST /webhook/gymos/intake` | Google Form payload → `POST /api/intake/form`; answers the Apps Script with created / duplicate / rejected (401/422 permanent, 502 retryable) |
| 02 | Membership Expiry Checker | every 15 min | per active gym → job `expiry_reminders` (default: 2 days before expiry, at the gym's send time) |
| 03 | Expiry Notification | every 15 min | per gym → job `expiry_notices` (sets status Expired, tells the member) |
| 04 | Payment Reminder | every 15 min | per gym → job `payment_reminders` (configurable first/repeat/max) |
| 05 | Daily Owner Report | every 15 min | per gym → job `daily_report` at the gym's report time |
| 06 | Membership Renewal | webhook `gymos/renewal-notify` + every 10 min | safety net: makes sure queued renewal confirmations are dispatched |
| 07 | Error Monitoring | Error Trigger | reports any workflow failure to GYM OS (Platform events) |
| 08 | Sheets Mirror | every 30 min | exports Members/Payments/Plans/Logs/Config per gym into its Google Sheet; tells GYM OS only after every tab succeeded |

**Why every 15 minutes if reminders go out once a day?** Each gym chooses its own send time. GYM OS decides per gym, in the
gym's own timezone, whether a job is due, and records each execution in `automation_runs`, so a job fires at most once per
gym-local day however often n8n calls. Missed a window because n8n was down? It sends on the next call after the send time.
Changing the schedule is done in the dashboard (WhatsApp automation → Schedules), not in n8n.

**Duplicate safety (three layers):** (1) the schedule check above, (2) each message has an idempotency key such as
`expiry_reminder:<member id>:<expiry date>` (so one reminder per member per expiry date, even if the reminder window setting changes), enforced by a database unique constraint, (3) retries only re-attempt rows that
failed with a retryable error. n8n retries (3 tries on HTTP nodes) and overlapping executions are therefore harmless.

**Errors:** every HTTP node retries 3 times, then the workflow's error branch posts to `/api/n8n/errors`; the Error Monitoring
workflow (07) catches anything else. Reports are scrubbed of long digit strings (phone numbers) and appear under
Platform events. All workflows keep failed executions; high-volume ones don't store successes.

## Import and configure
1. n8n → Workflows → Import from file, for each JSON (start with 07).
2. Environment (n8n server): `GYMOS_BASE_URL`, `GENERIC_TIMEZONE=Asia/Kolkata`, and `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` if your n8n blocks `$env` in expressions.
3. Create credentials from `n8n/credentials.example.md` and attach them to the nodes that show a warning.
4. In **each** workflow: Settings → *Error Workflow* → choose "07 Error Monitoring". (The export contains a placeholder id because n8n
   assigns new ids on import.) Workflow 07 itself has none.
5. Run 02 with **Manual Test** → should list the gyms and run the job; with a demo-only install it reports "0 sent".
6. For 01: copy the **Production** webhook URL (not the test URL) into the Apps Script property `GYMOS_WEBHOOK_URL`.
7. Activate the workflows.

Which gyms are processed? `GET /api/n8n/gyms` returns active, **non-demo** gyms (demo gyms never reach WhatsApp).

## Platform token
`python3 -m gymos.cli create-token --name "n8n prod"` (or dashboard → Automation tokens). The token is shown once and stored hashed;
revoke it in the dashboard if exposed. It can run jobs and read exports for any gym, so treat it like a root key; it cannot
read secrets (exports exclude credentials).

## Testing the workflows
* Static: `python3 scripts/validate_workflows.py` and `tests/test_workflows_validate.py` (structure, timezone, retries, no secrets,
  every URL maps to a real GYM OS route, Code-node JavaScript parses).
* Behaviour: the endpoints the workflows call are covered by `tests/test_automation_api.py`. The Apps Script → intake path is covered
  with a mocked Google runtime.
* **Not tested here:** execution inside a real n8n instance (none was available). Run the Manual Test in step 5 and the
  checklist in docs/TESTING.md → "Live checklist" before going live.
