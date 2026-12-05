# WhatsApp setup (official Meta WhatsApp Cloud API)

GYM OS uses **only** the official WhatsApp Business Platform (Cloud API, Graph API). It never uses unofficial libraries,
WhatsApp Web automation or scraping, and never will; those violate WhatsApp's terms and get numbers banned.

Each gym uses **its own** WhatsApp Business number and credentials, so messages come from the gym's own number.

## What you need from Meta (per gym)
1. A Meta (Facebook) Business account, ideally business-verified.
2. A Meta developer app with the **WhatsApp** product added.
3. A **WhatsApp Business Account (WABA)** and a phone number added to it. The number must not be in use on a regular
   WhatsApp app (or be migrated per Meta's instructions).
4. From the app: **Phone Number ID** and **WhatsApp Business Account ID** (WhatsApp → API Setup).
5. A **permanent access token**: create a *System User* in Business Settings, assign the app and WABA, generate a token with
   `whatsapp_business_messaging` and `whatsapp_business_management`. The 24-hour test token is for experiments only.
6. The **App secret** (App settings → Basic) so GYM OS can verify webhook signatures.
7. Make up a **verify token** (any random string, 8+ characters) for the webhook handshake.

Meta's console layout changes from time to time; follow Meta's current "Get started" guide for the exact clicks.
Nothing in GYM OS can create these for you, and none of them exist until you create them.

## Enter them in GYM OS
Settings → Integrations → WhatsApp Cloud API: fill the five fields and save (secrets are write-only afterwards: you will only
see `••••` and the last four characters). Click **Verify with Meta**. On success it shows the verified business name and
number; on failure it shows Meta's reason (invalid token, wrong ID, permissions...). Status stays **Pending/Misconfigured**
until verification succeeds.

## Webhook (delivery status and STOP replies)
In the Meta app: WhatsApp → Configuration → Webhook.
* Callback URL: `https://<your-host>/webhooks/whatsapp/<gym-slug>` (shown on the Integrations screen)
* Verify token: the one you saved
* Subscribe to the **messages** field.

GYM OS verifies every webhook call's `X-Hub-Signature-256` (HMAC-SHA256 with the app secret) and rejects anything else.
Statuses (sent/delivered/read/failed) update the message log. A member replying **STOP** (or UNSUBSCRIBE) is opted out and is
never messaged again unless re-enabled by the gym.

## Message templates
Business-initiated messages outside a 24-hour customer-service window **must** use a template approved by Meta. GYM OS keeps
six templates per gym (edit under WhatsApp automation → Templates). Default Meta names and variables:

| Key / Meta name | Variables (in order of first use) |
|---|---|
| `welcome` / `gymos_welcome` | name, gym_name, plan_name, expiry_date, member_code |
| `expiry_reminder` / `gymos_expiry_reminder` | name, expiry_date |
| `expiry_notice` / `gymos_expiry_notice` | name, expiry_date, gym_name, gym_phone |
| `payment_reminder` / `gymos_payment_reminder` | name, balance, gym_name, gym_phone |
| `renewal_confirmation` / `gymos_renewal_confirmation` | name, plan_name, new_expiry_date, amount_paid, balance, gym_name |
| `daily_report` / `gymos_daily_report` | owner_name, report_date, gym_name, total_members, active_members, expiring_soon, recently_expired, new_today, collected_today, outstanding_total, renewals_today |

The expiry reminder text is exactly: *Hello {{name}}, your gym membership expires on {{expiry_date}}. Please renew your membership
to continue enjoying your training sessions. Contact us for renewal details.*

**How to get them approved**
1. In GYM OS, open a template and press **Check compliance**: fix any flagged problem. Keep category **UTILITY** (MARKETING costs more and
   needs customer opt-in).
2. In Meta WhatsApp Manager → Message templates → Create: same name, language, category and body. Meta needs numbered
   placeholders (`{{1}}`, `{{2}}`...), so use the text under *How this maps to Meta's numbered variables* in the Check result (button
   **Copy text for Meta**): GYM OS always sends the values in that fixed order (the table in this document), and shows the sample
   value for each so you can give Meta a sample.
3. Wait for approval (usually minutes to a day). Rejected? Reword and resubmit.
4. Back in GYM OS, set the template's approval status to **Approved**. Until then a live send is blocked with
   `template_not_approved`; the message log says so.

Meta may re-categorise or pause templates; if sends start failing with a template error, check WhatsApp Manager.

## Safe rollout
1. Keep `GYMOS_WHATSAPP_MODE=mock` while setting up: everything is recorded, nothing is sent.
2. Switch the server to `live`. Use **Test message** (WhatsApp automation) to send to the owner's own number first.
3. Use **Preview** before the first real run of each automation to see exactly who would receive what.
4. Only then leave automations enabled. Dummy/demo members can never be messaged: demo gyms are forced to mock inside the dispatcher.

## Errors you may see
| Code / state | Meaning | What GYM OS does |
|---|---|---|
| 190 | token invalid/expired | marks integration misconfigured, message fails (no retry storm) |
| 131026 | number not on WhatsApp / undeliverable | permanent failure, no retry |
| 131047 | outside 24-hour window, template needed | permanent unless a template is used |
| 132xxx | template problem (missing/paused/params) | permanent, shows the reason |
| 130429 / 5xx / timeout | rate limit / Meta outage | retried with exponential backoff, then `dead` |

## Costs
Meta bills per delivered template message by category and recipient country. Utility templates sent inside an open
customer-service window are free; outside it they are charged. See PRICING_AND_MAINTENANCE.md for how to estimate and where
to read the current INR rate card.
