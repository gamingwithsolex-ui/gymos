# Onboarding a paying gym (operator checklist)

Time: about 90 minutes of hands-on work, plus Meta template approval (minutes to a day). Do steps 1–3 *before* the gym is waiting on you.

## 0. Agree scope and price (before building anything)
* Written scope: what is included (hosting, WhatsApp automations, support hours) and what is the gym's own cost (Meta message charges, their WhatsApp number).
* The gym owns its WhatsApp Business account and phone number; you do not hold their Meta login. Ask them to add you (or to sit with you) in Meta Business Manager.
* Data protection: you hold members' names and phone numbers. Get the owner's written OK, tell them where data is hosted, and agree a deletion/export on exit (Members → Export CSV).

## 1. Collect from the gym
| Item | Why |
|---|---|
| Gym name, address, contact phone, owner name, owner mobile, owner email | profile and the daily report recipient |
| Logo (PNG/JPG, < 1 MB) | sidebar |
| Plans: names, durations, prices | Membership plans |
| Existing members CSV (name, phone, plan, joining date, paid) | import |
| Preferred reminder time, days before expiry, payment follow-up rhythm | Schedules |
| A dedicated phone number for WhatsApp Business | Meta setup |
| Meta Business Manager access | WHATSAPP_SETUP.md |

## 2. Create the account
1. Dashboard (as administrator) → Gyms → **New gym**, or `python3 -m gymos.cli create-gym ...`.
2. Hand the temporary password over **by a different channel than the login link** (call, in person). The owner must change it at first sign-in.
3. Edit the starter plans to the gym's real prices (or delete and add).

## 3. Meta WhatsApp (the long pole)
Follow WHATSAPP_SETUP.md: credentials → Verify → webhook → templates → approve. Until verified, the gym can still use the dashboard fully;
reminders are logged but not sent (the log says why).

## 4. Load data
Members → **Import** → upload CSV → read the dry-run → fix rejected rows → import. Spot-check 5 members against the gym's register.

## 5. Optional automation
* n8n (N8N_WORKFLOWS.md) or the cron fallback.
* Google Form + Sheets (GOOGLE_SHEETS_SETUP.md): print the form's QR for the front desk.

## 6. Go-live test with the owner (15 min)
Run the "Live checklist" in TESTING.md steps 2–6 with the owner's own phone. Show them Preview before enabling automation.

## 7. Training (30 min) — use OWNER_GUIDE.md
Register a member, take a partial payment, renew, find expiring members, read the daily report, what STOP means, who to call.

## 8. After go-live
* Day 1: check Message log for failures. Day 7: review with the owner; adjust times. Day 30: confirm they renewed ≥1 member via reminders.
* Calendar: monthly backup restore drill, quarterly token/password review, check Meta template status.

## Offboarding
Export members/payments CSV for the owner, suspend the gym (Gyms → Suspend), remove their WhatsApp credentials (Integrations), and delete the gym's
data after the agreed retention period.

## Sign-off checklist
- [ ] Temporary password changed  - [ ] Plans correct  - [ ] Members imported and spot-checked
- [ ] WhatsApp **Connected** and test message received  - [ ] Templates approved  - [ ] Webhook delivering statuses
- [ ] Reminder timing agreed  - [ ] Owner trained  - [ ] Backups confirmed  - [ ] Support contact + hours given
