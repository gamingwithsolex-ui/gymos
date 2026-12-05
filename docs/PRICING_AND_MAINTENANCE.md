# Costs, pricing and maintenance

> Nothing has been purchased or activated. This page explains what *would* cost money so you can approve it first.
> Prices change: figures below that are not facts from a source are marked as examples. Check each vendor's page before quoting a client.

## What costs money

| Item | Who pays | Amount | Source / note |
|---|---|---|---|
| WhatsApp **template messages** | the gym's Meta account (or you, if you pay on their behalf) | per delivered message, by category and country | Meta bills per message (since 1 Jul 2025); utility templates are free inside an open 24-hour customer-service window and charged outside it. **Read the current INR rate card in Meta's pricing documentation** and multiply. |
| Hosting | you | ₹0 only on a genuinely free VM (e.g. Oracle Always Free, with limits and reclaim risk); otherwise a small VPS, price varies | see DEPLOYMENT.md. Free PaaS tiers with ephemeral disks are **not suitable** |
| Domain name | you | a yearly fee, varies by registrar/TLD | needed for HTTPS and webhooks |
| HTTPS certificate | you | free (Let's Encrypt via Caddy) | |
| n8n | you | self-hosted Community edition has no licence fee; check n8n's current licence terms for commercial use. n8n Cloud is paid | optional: cron works without it |
| Google Forms/Sheets/Apps Script | the gym | free on a normal Google account (quotas apply) | optional |
| Off-site backup storage | you | free tiers usually sufficient | |
| Your time | | see maintenance | |

No paid API is called by GYM OS except Meta's WhatsApp Cloud API. There is no per-seat or per-gym vendor fee in the software.

## Estimating a gym's monthly WhatsApp cost
```
messages/month ≈ new members (welcome)
              + renewals (reminder + notice-if-lapsed + confirmation)
              + payment follow-ups (≤ 3 per member who owes)
              + 30 (daily owner report)
cost = messages/month × utility rate (INR, from Meta's rate card) × share sent outside a free window
```
Worked example, **illustrative only**: 200 members on monthly plans, 20 new/month, 150 renewals/month, 30 members owing:
20 + 150×(1 reminder + 1 confirmation) + ~15% lapse notices (≈ 22) + ~60 follow-ups + 30 report ≈ **430 messages/month**.
Multiply by the rate card. Reminders are business-initiated, so assume most are charged. Use Preview and the Message log to measure real volume in month one.

Cost levers: fewer payment follow-ups (Schedules), disable the daily report for gyms that don't want it, keep members' numbers clean (undeliverable numbers are not retried).

## Suggested commercial model (a suggestion, not a market study)
* Monthly subscription per gym covering hosting, support and updates; Meta charges passed through at cost, itemised from the Message log counts.
* Optional one-time setup fee for onboarding, data import and Meta setup (it takes ~90 minutes plus waiting).
* Tier by members (e.g. up to 150 / 400 / 1,000) because support load scales with members, not with software cost.
* Set the price from your own costs: `(hosting + domain + backup) ÷ gyms + your hours × your rate + margin`, then compare with local alternatives.
Do not copy numbers from this page; I have not researched your market.

## Maintenance plan
| Frequency | Task |
|---|---|
| Daily (automated) | backup (cron), n8n runs |
| Weekly (10 min) | Platform events: acknowledge/handle errors; skim each gym's Message log for failed/dead |
| Monthly | restore drill on a spare machine; apply OS updates; `pip install -r requirements.txt` upgrades after reading changelogs, run `pytest`, then restart; check disk space |
| Quarterly | review platform tokens and admin accounts; rotate the n8n token; review Meta template status/quality ratings; review who has "act as" in the audit log |
| Yearly | domain renewal; review Meta API version (`GYMOS_WHATSAPP_API_VERSION`) before Meta retires it; review free-tier terms |
| As needed | password resets, new gyms, plan/schedule changes, exporting data for departing gyms |

Support promise to offer: acknowledgement within one business day, fixes for failures that stop messages or payments first. Keep a
public status note for outages. Incident basics: check `/api/health`, server log (request ids), Message log, Platform events; restore from backup if data is damaged.

## Risks to tell clients plainly
* WhatsApp rules can change; templates can be rejected or paused; a number can be restricted for spam complaints (use opt-out and moderate volume).
* Single-server SQLite is fine for a small number of gyms; plan a move to a managed database before it becomes a business-critical platform for hundreds of gyms.
* If the encryption key is lost, stored WhatsApp credentials must be re-entered.
