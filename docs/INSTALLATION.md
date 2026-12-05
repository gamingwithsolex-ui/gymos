# Installation

Requirements: Python 3.11+ (developed on 3.13), `pip`. Nothing else for a local install. For the browser tests: Playwright + Chromium.

## 1. Local / development

```bash
git clone <your-repo> gymos && cd gymos
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python3 -m gymos.cli migrate                  # creates data/gymos.db
python3 -m gymos.cli seed-demo                # demo gym with 30 dummy members
python3 wsgi.py                               # http://127.0.0.1:8080
```
Open the page and click **Try the demo gym** (needs `GYMOS_DEMO_PUBLIC_LOGIN=true`, set in `.env.example`).

## 2. Create the platform administrator (you)

```bash
python3 -m gymos.cli create-admin --email you@yourdomain.example --name "Your Name"      # prompts for a password
```
The administrator manages gyms, tokens and platform events. The administrator has no gym until using **Act as** on a gym.

## 3. Onboard a gym

Dashboard → **Gyms → New gym**, or:
```bash
python3 -m gymos.cli create-gym --name "Iron Forge Gym" --owner-name "Ravi Kumar" \
    --owner-phone 9876543210 --owner-email ravi@example.com --prefix IFG
```
A one-time temporary password is printed/shown. The owner must replace it at first sign-in. Four starter plans (Monthly, Quarterly, Half-Yearly, Annual) are created; the owner must edit prices under
**Membership plans** before registering members.

## 4. Production

See `docs/DEPLOYMENT.md`. Production refuses to start without `GYMOS_ENCRYPTION_KEY` and `GYMOS_COOKIE_SECURE=true`.

## 5. Optional parts

| Part | Doc |
|---|---|
| Real WhatsApp sending | WHATSAPP_SETUP.md |
| n8n scheduling / monitoring | N8N_WORKFLOWS.md |
| Google Form + Sheets mirror | GOOGLE_SHEETS_SETUP.md |

## 6. Verify the install

```bash
pip install pytest && python3 -m pytest tests --ignore=tests/e2e
python3 scripts/validate_workflows.py
```

## CLI reference

| Command | Purpose |
|---|---|
| `gen-key` | print a new `GYMOS_ENCRYPTION_KEY` |
| `migrate` | apply database migrations (idempotent) |
| `create-admin` / `create-gym` / `create-token` | platform admin, gym + owner, n8n token |
| `seed-demo [--reset]` | (re)create the demo gym |
| `run-due [--gym ID]` | run every due automation and dispatch queued messages |
| `dispatch` | send queued / retry-due messages only |
| `run-job JOB --gym ID` | run one job now, ignoring its send time |
