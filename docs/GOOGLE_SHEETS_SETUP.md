# Google Sheets and Google Form setup

Two optional, independent pieces per gym:

1. **Google Form → members**: people register by filling a Form; GYM OS creates the member, generates the member ID, computes the
   expiry, queues the welcome message and refuses duplicates.
2. **Sheets mirror**: n8n copies the gym's data into a Google Sheet (Members, Payments, Membership Plans, Automation Logs,
   Configuration) for owners who like to see their data in Sheets.

> **The Sheet is a reporting copy, not the database.** GYM OS is the system of record. Edits made in the sheet are overwritten
> by the next mirror run (every 30 minutes). Add or change members in GYM OS (or via the Form). Reason: payments, balances,
> tenant isolation and duplicate-safe messaging cannot be made reliable on a spreadsheet.

Everything runs on a free Google account. Nothing here is set up for you; it needs the gym's Google account.

## A. Create the spreadsheet
1. New Google Sheet, name it e.g. "GYM OS – Iron Forge".
2. Extensions → Apps Script. Delete the sample code, paste `google/apps-script/Code.gs`. In Project Settings tick
   "Show appsscript.json" and paste `google/apps-script/appsscript.json`.
3. Run **setupSpreadsheet** once (grant permissions). It creates the five tabs with the exact header rows GYM OS writes
   (`google/sheets_schema.json`; CSV copies in `google/templates/` if you prefer to import them by hand).
4. Copy the spreadsheet ID from the URL (`docs.google.com/spreadsheets/d/<ID>/edit`) and save it in GYM OS → Settings → Integrations → Google Sheets.
5. Share the sheet (Editor) with the Google account used by the n8n "Google Sheets" credential.
6. Enable and run workflow **08 Sheets Mirror** in n8n (see N8N_WORKFLOWS.md). After a successful run GYM OS shows the last sync time and row count.

Column types: phone numbers are written as text (leading zeros and `+` preserved); values are written RAW so nothing is
interpreted as a formula; any text starting with `= + - @` is neutralised by GYM OS before export.

## B. Google Form registration
1. Create a Form with these questions (titles must match, or edit the `QUESTION` map at the top of `Code.gs`):

| Question title | Type | Required |
|---|---|---|
| Full name | Short answer | yes |
| WhatsApp number | Short answer | yes |
| Membership plan | Dropdown | yes |
| Joining date | Date | no (defaults to today) |
| Amount paid | Short answer | no |
| WhatsApp reminders | Checkboxes (single option "Yes, send me reminders") | no |

2. Link the form to the spreadsheet (Responses → Link to Sheets) if you want raw responses too. Open the **Form's** own Apps Script
   (Extensions → Apps Script from the Form) and paste the same `Code.gs`, or keep one script bound to the Form.
3. In GYM OS → Settings → Integrations → Google Form: save the form URL and press **Rotate key**. The **intake key** is shown **once**:
   copy it.
4. In the script: Project Settings → **Script properties**, add:

| Property | Value |
|---|---|
| `GYMOS_INTAKE_KEY` | the key from step 3 |
| `GYMOS_WEBHOOK_URL` | your n8n **production** webhook URL for workflow 01 (…/webhook/gymos/intake). Recommended |
| `GYMOS_WEBHOOK_HEADER` / `GYMOS_WEBHOOK_SECRET` | header name and value of the n8n "GYM OS Webhook Secret" credential |
| `GYMOS_BASE_URL` | only if you do **not** use n8n: the GYM OS URL. The script then posts directly to `/api/intake/form` |
| `OWNER_EMAIL` | optional: gets an email if a registration is rejected |

5. Run **testConnection**, then **installTrigger** (once). Then run **refreshPlanChoices** (reads the Membership Plans tab) to fill
   the plan dropdown. Submit a test response with a dummy number.

### What happens on submit
* The Form response id becomes the member's external reference: if Google or n8n delivers the same response twice, the second is
  answered `duplicate` and nothing is created. The same phone + same name in the same gym is also refused.
* A response with an unknown plan, invalid number or bad amount is rejected with **all** its problems listed; the script logs
  them in the `Form Intake Log` tab (and emails `OWNER_EMAIL` if set). The member is **not** created: add them in GYM OS.
* Temporary failures (HTTP 408/429/5xx) are retried up to 4 times with increasing waits; validation failures are not retried.
* The member's welcome message is queued by GYM OS and sent only when WhatsApp is live and its template is approved.

## C. Importing existing members
No Google needed: Members → **Import** takes a CSV (1 MB limit; headers such as `full_name, phone, plan, joining_date, amount_paid`, common aliases like `name`/`mobile` are understood; dates may be `YYYY-MM-DD` or `DD/MM/YYYY`; plan names must match an active plan). It runs a **dry run** first and
lists each row it would reject (invalid phone, unknown plan, duplicates inside the file or against existing members).
