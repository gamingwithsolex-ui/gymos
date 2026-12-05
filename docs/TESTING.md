# Testing

All tests use **dummy data** (phones like `+91 98765 40xxx`, `@example.test` emails), an injected fake clock and a fake HTTP client.
**No test contacts Meta, Google or n8n, and no test sends a real message.**

```bash
python3 -m pytest tests --ignore=tests/e2e        # 322 tests, ~13 s
python3 -m pytest tests/e2e                       # 25 browser tests, ~1 min (Playwright + Chromium)
python3 scripts/validate_workflows.py             # static check of the n8n exports
```
Last full run (development machine, 2026-12-04): **322 passed** (backend) and **25 passed** (browser). Re-run before trusting this number.

## What is covered

| File | Tests | Covers |
|---|---|---|
| `tests/test_core_members.py` | 74 | registration (valid/invalid/dummy phones), duplicate detection, normalisation, expiry calculation (month-end, leap year), renewal start rules (early/late), partial/full payments, balances, overpayment, voiding, delete confirmation, search/filter/sort, CSV import & export incl. in-file duplicates |
| `tests/test_core_plans_gym.py` | 34 | plan CRUD & validation, gym profile, logo upload safety, audit log contents, tenant scoping |
| `tests/test_core_reports.py` | 35 | KPIs, growth and collection series, plan breakdown, expiring/expired windows, timezone day boundaries |
| `tests/test_automation_flow.py` | 28 | reminder exactly 2 days before (1/2/3-day boundary), expiry notice + status update, payment follow-up schedule, **duplicate-message prevention**, opt-out, dry-run, demo never sends, live without credentials fails honestly, Graph API request shape, retry/backoff, permanent errors, timeouts/garbage responses, scheduler once-per-day per gym, single-flight, daily report content, simulated demo history |
| `tests/test_automation_api.py` | 54 | templates (approval gate, compliance check), integration status honesty, secrets write-only, intake key auth/idempotency/validation, webhook signature + handshake + STOP + status updates + cross-tenant, n8n token endpoints, **Google sheet headers = live exports**, **Apps Script (Code.gs) end-to-end with mocked Google services** |
| `tests/test_security.py` | 61 | login (no enumeration, lockout, rate limit, malformed input), password hashing/policy, session idle & absolute expiry, logout, CSRF, cookie flags, headers, RBAC, act-as audit, suspension, password reset, **tenant isolation on every id-bearing endpoint**, demo-reset scope, injection/XSS inertness, out-of-range input, error shape, secrets never returned/logged/plaintext at rest, platform token hashing + revocation |
| `tests/test_workflows_validate.py` | 34 | 9 workflows: structure, timezone, error workflow, retries, no hardcoded secrets/phones, URLs only to GYM OS, every URL matches a real route, JS Code nodes parse; and the validator itself rejects bad inputs |
| `tests/test_backup_restore.py` | 2 | online backup, verification, pruning, restore round trip, damaged-backup refusal |
| `tests/e2e/test_ui_flows.py` | 25 | through the real UI: login/logout/bad password/forced route protection, register member, partial + full payment, renewal, overpayment rejected, duplicate blocked, field validation, search/filter, edit, delete with typed confirmation (and cancel), plans create/validate, void payment, charts + table view, automation preview + template wording, integrations honesty, password form, demo banner/reset, platform admin act-as + banner, owner blocked from platform, **tenant isolation through the UI**, no JS errors on all 10 pages, mobile drawer without horizontal scroll, HTML in names rendered as text |

Mocked API behaviours exercised: Meta success, 4xx permanent codes, 429/5xx retryable, network timeout, malformed JSON.

## Bugs the tests found (and that were fixed)
Examples: pruning deleted the newest backup when two were made in the same second; in-file duplicate rows slipped through CSV import;
intake reported only the first validation error; `password123` was accepted; a stale chart tick scale; dead UI button.

## What is NOT tested (be honest with clients)
* **Real Meta Cloud API**: request shape and error handling are tested against fakes built from Meta's documented formats, not against Meta.
* **Real n8n**: workflows are validated statically; never executed in n8n.
* **Real Google Forms/Sheets/Apps Script runtime**: Code.gs runs against mocked Google services.
* **Docker image, gunicorn, systemd, Caddy**: written, not run.
* **Load**: no load or soak testing. SQLite single-process is sized for small multi-gym use.
* **Accessibility**: keyboard/focus/ARIA designed in and spot-checked; no screen-reader or automated audit run.
* **Browsers**: Chromium only. No Safari/Firefox runs.
* **Penetration test**: none. Security tests above are checks of the controls we built.

## Live checklist (run once per new environment, with real credentials, before the first paying gym)
1. Sign in; create a gym; change the temporary password.
2. Integrations → WhatsApp → Verify with Meta: expect **Connected** with the business name.
3. Approve templates; use **Test message** to the *owner's own* phone: arrives, status updates to delivered/read (webhook works).
4. Register a member with the owner's second number: welcome arrives.
5. Preview → Run now for expiry reminder on a member expiring in 2 days: exactly one message; run again: none.
6. Reply STOP from that number; run again: skipped as opted out.
7. n8n: Manual Test of 02 and 05; trigger a deliberate failure and check Platform events shows it.
8. Google Form: submit twice with the same data; one member.
9. Backup, then restore on a spare machine; compare member counts.
