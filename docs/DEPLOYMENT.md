# Deployment

> Nothing has been deployed by the authors. Do not deploy to paid infrastructure without deciding the cost first (see PRICING_AND_MAINTENANCE.md).

## Hard requirements (any host)
* A **persistent disk** for the SQLite file (`GYMOS_DB_PATH`). Hosts with ephemeral filesystems **lose all data** on restart/redeploy.
  In particular Render's *free* web services have no persistent disk and spin down after 15 minutes idle ([Render docs](https://render.com/docs/free)); do not use them for GYM OS.
* HTTPS (cookies are `Secure` in production; Meta webhooks require https).
* Exactly **one** app process (gunicorn `--workers 1 --threads 8`): SQLite is single-writer and the job runner is single-flight per process.
  One process comfortably serves many small gyms; scale up the machine before thinking about a database change.
* `GYMOS_ENCRYPTION_KEY` backed up outside the server. Lose it and every gym must re-enter its WhatsApp credentials.

## Hosting options (verify current terms before choosing)
| Option | Cost | Notes |
|---|---|---|
| Small VPS (any provider, 1 GB RAM / 1 vCPU) | paid; price varies by provider (get a quote) | Simplest and most predictable. Recommended path below |
| Oracle Cloud "Always Free" VM | ₹0 while within free limits | Persistent 200 GB boot/block storage total, 2 AMD micro VMs (1 GB) or Arm A1 up to 2 OCPU / 12 GB per [Oracle's docs](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm). Capacity is sometimes unavailable, and idle instances can be reclaimed (Oracle documents the CPU/network thresholds). Free tiers change: confirm the current sign-up terms before relying on it |
| Docker host with a volume | varies | `Dockerfile` included, **not built or run during development**: test it first |
| Render/Heroku-style PaaS free tiers | n/a | Not suitable (ephemeral disk) |

## Recommended: Linux VPS with systemd + Caddy

```bash
# as root
adduser --system --group --home /opt/gymos gymos
apt-get install -y python3 python3-venv caddy sqlite3
git clone <your-private-repo> /opt/gymos && cd /opt/gymos
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
mkdir -p /var/lib/gymos && chown gymos: /var/lib/gymos && chmod 700 /var/lib/gymos
cp .env.production.example .env.production && chmod 600 .env.production && chown gymos: .env.production
.venv/bin/python -m gymos.cli gen-key        # paste into GYMOS_ENCRYPTION_KEY; save a copy in your password manager
nano .env.production                          # GYMOS_BASE_URL, GYMOS_DB_PATH=/var/lib/gymos/gymos.db ...
cp deploy/gymos.service /etc/systemd/system/ && systemctl enable --now gymos
cp deploy/Caddyfile /etc/caddy/Caddyfile      # edit hostname; DNS A record must point at the server
systemctl reload caddy
sudo -u gymos bash -c 'set -a; . ./.env.production; set +a; .venv/bin/python -m gymos.cli create-admin --email you@yourdomain.example --name "You"'
curl https://gymos.example.com/api/health
```
The service runs `migrate` on every start, so upgrades are: `git pull && .venv/bin/pip install -r requirements.txt && systemctl restart gymos`.

Production start-up refuses unsafe settings (no encryption key, insecure cookies). A production-mode boot was verified in
development (migrations, health check, HSTS/CSP headers, `Secure; HttpOnly` cookie, demo login disabled); gunicorn itself and the
systemd/Caddy files were **not** exercised.

## Backups and recovery
```bash
python3 scripts/backup_db.py backup --db /var/lib/gymos/gymos.db --dest /var/lib/gymos/backups --keep 14   # consistent online backup
python3 scripts/backup_db.py verify /var/lib/gymos/backups/<file>.db
```
`deploy/crontab.example` runs it nightly. **A backup on the same disk is not a backup**: copy `backups/` off the machine daily
(provider snapshots, `rclone` to a free cloud drive, or `scp` to another machine), and keep `GYMOS_ENCRYPTION_KEY` with it.
Backups contain personal data (names, phone numbers): store them encrypted/private; files are created `chmod 600`.

Restore (tested: `tests/test_backup_restore.py`):
```bash
systemctl stop gymos
python3 scripts/backup_db.py restore /path/to/backup.db --db /var/lib/gymos/gymos.db --yes   # keeps the old file as *.before-restore-*
systemctl start gymos          # migrations run, health check, then spot-check Members and Payments in the dashboard
```
Practise a restore on a spare machine before you need it. Recovery point = last backup (up to 24 h of changes lost with a nightly
job: run it more often if the gym count grows). Messages sent in the gap are not re-sent: idempotency keys come back with the
backup, so nothing is duplicated either.

## Development vs production
| | development | production |
|---|---|---|
| `GYMOS_ENV` | `development` | `production` |
| Encryption key | auto-generated next to the DB | required, from env |
| Cookie `Secure` | off | required |
| Demo gym / public demo login | available | off (use a separate demo instance if wanted) |
| WhatsApp mode | `mock` | `mock` until a gym is verified, then `live` |
| Private-network webhooks | allowed | blocked (SSRF guard) |

## Go-live checklist
1. `curl https://host/api/health` is OK; sign in as the administrator.
2. Create the n8n token; import and activate workflows (N8N_WORKFLOWS.md).
3. Onboard the first gym (CLIENT_ONBOARDING.md), verify WhatsApp, approve templates, send a test message to the owner.
4. Run a backup and a restore drill.
5. Switch `GYMOS_WHATSAPP_MODE=live` and restart.
