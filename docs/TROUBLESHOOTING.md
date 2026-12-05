# Troubleshooting

First look: **WhatsApp automation → Message log** (status and error per message) and **Settings → Integrations** (state + reason).
Platform administrators also see **Platform events** (errors reported by n8n).

## WhatsApp messages
| Symptom | Likely cause | Fix |
|---|---|---|
| Message status "mock" / badge Simulated | demo gym, or server in `mock` mode | Expected in demo. For real sending: `GYMOS_WHATSAPP_MODE=live` + a non-demo gym |
| Failed: `no_credentials` | gym has no saved/verified WhatsApp credentials | Settings → Integrations → fill all fields → Verify with Meta |
| Failed: `template_not_approved` | template not marked Approved | Approve at Meta, then set status to Approved in Templates (WHATSAPP_SETUP.md) |
| Failed with Meta code 190 | access token expired/invalid | Create a permanent system-user token; save it; Verify |
| 131026 | number isn't on WhatsApp / can't receive | Correct the member's number; no retry is attempted |
| 132xxx template error | name/language mismatch, template paused or params count wrong | Compare name+language with WhatsApp Manager; use "Copy text for Meta" |
| Status stuck on "sent" | webhook not configured | Add the callback URL and verify token at Meta; GYM OS needs the app secret to accept statuses |
| Webhook "verification failed" at Meta | verify token mismatch or wrong slug in URL | Re-copy the URL and token from the Integrations screen |
| Member didn't get a reminder | member opted out (STOP), reminder already sent for that expiry date, send time not reached, or master switch off | Use **Preview** to see the decision for each member; the log shows `skipped_opted_out` / `already_queued` |
| Reminders at the wrong time | gym timezone | Settings → Gym profile → timezone (default Asia/Kolkata) |
| Same reminder twice? | should be impossible (unique idempotency key) | Check the log: two different expiry dates (a renewal in between) legitimately give two reminders |
| Status "dead" | retries exhausted | Fix the cause, then **Retry** on the message |

## Dashboard / accounts
| Symptom | Fix |
|---|---|
| "Too many attempts" at sign-in | wait a minute (limit 10/min per client); admin can reset the owner's password |
| Forgot password | administrator: Gyms → Reset password (temporary password, forced change at next sign-in) |
| "Your session ended" | idle > 2 h or > 12 h total; sign in again |
| 403 on a change | CSRF token expired: reload the page |
| Blank page / nothing loads | browser blocked scripts? The app needs JavaScript; check the console; check `curl /api/health` |
| Gym suspended message | administrator suspended the gym; reactivate under Gyms |

## Server
| Symptom | Fix |
|---|---|
| Refuses to start: "Unsafe production configuration" | set `GYMOS_ENCRYPTION_KEY`; `GYMOS_COOKIE_SECURE=true`; serve over HTTPS |
| "database is locked" | more than one app process, or a backup tool holding a lock: run a single process; use `scripts/backup_db.py` (online-safe) |
| Stored credentials "cannot be decrypted" | wrong/missing `GYMOS_ENCRYPTION_KEY`; restore the original key or re-enter credentials |
| Data vanished after redeploy | database was on an ephemeral disk: see DEPLOYMENT.md |
| Port/host | `HOST`/`PORT` env (dev server) or the gunicorn bind in the unit file |

## Google Form / Sheets / n8n
| Symptom | Fix |
|---|---|
| Form response not turned into a member | `Form Intake Log` tab shows why (unknown plan, invalid number, duplicate, bad key); permanent errors are not retried |
| HTTP 401 from intake | intake key rotated or wrong: rotate again and update the script property |
| Duplicate registrations | same Form response id or same phone+name is refused; a different phone is a different member |
| Sheet not updating | workflow 08 active? spreadsheet ID saved? sheet shared with the n8n Google account? tab names exactly as in `google/sheets_schema.json`? Integrations → Google Sheets shows the last sync |
| n8n `$env` access denied | set `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` (credentials.example.md) |
| n8n: red credential on a node | credentials are placeholders after import: pick yours |
| n8n 401 from GYM OS | platform token revoked/typo: header must be `Authorization: Bearer gos_…` |
| Error workflow not triggering | set it in each workflow's settings (N8N_WORKFLOWS.md step 4) |

## Getting help
Collect: the failing message's log row (no phone numbers needed), the integration status text, the `X-Request-ID` shown in API errors
(also in the server log), and the time. Never send tokens, app secrets or the encryption key.
