# n8n credentials and environment (nothing here is a real secret)

Create these **inside n8n** (Credentials). The exported workflows contain only placeholders (`REPLACE_AFTER_IMPORT`); after import,
open each node that shows a red credential warning and pick the credential below.

| Credential (type) | Name to use | Values |
|---|---|---|
| Header Auth | `GYM OS Platform Token` | Name `Authorization`, Value `Bearer gos_…` (create the token in GYM OS → Gyms/Automation tokens, or `python3 -m gymos.cli create-token`; shown once) |
| Header Auth | `GYM OS Webhook Secret` | Name `X-GymOS-Webhook-Secret`, Value = a long random string you generate. Put the same two values in the Apps Script properties `GYMOS_WEBHOOK_HEADER` / `GYMOS_WEBHOOK_SECRET` |
| Google Sheets OAuth2 (or service account) | `GYM OS Sheets` | Only for workflow 08. Account must have Editor access to each gym's spreadsheet |

## n8n environment variables

| Variable | Value |
|---|---|
| `GYMOS_BASE_URL` | `https://your-gymos-host` (no trailing slash) |
| `GENERIC_TIMEZONE` | `Asia/Kolkata` |
| `N8N_BLOCK_ENV_ACCESS_IN_NODE` | `false` (newer n8n versions block `$env` in expressions by default; the workflows read `GYMOS_BASE_URL` this way) |

No WhatsApp token, phone number or password is stored in n8n: GYM OS sends the messages with each gym's encrypted credentials.
