# Self-hosting SalesPilot on salesvector.online (Linux machine + Cloudflare Tunnel)

This guide runs the full SalesPilot stack (web, api, worker, beat, Postgres, Redis)
on one Linux machine and puts it on the internet at **https://salesvector.online**
through a Cloudflare Tunnel. It also covers the day-to-day work: shipping new code,
rolling back, backups and keeping the machine healthy.

It sits next to the cloud guides: [aws-ec2-deployment.md](aws-ec2-deployment.md)
(one EC2 server) and [deployment.md](deployment.md) (Railway/Vercel). The Docker
images and most of the settings are the same, so moving to a VPS later is
mostly copying files across (see [section 12](#12-when-to-move-off-the-home-machine)).

## Current setup at a glance

| What | Where / value |
|---|---|
| Production checkout (branch `main`) | `~/salesvector` (separate from the working copy `~/my-mahmud/sales_pilot`) |
| Settings and secrets (not in git) | `~/salesvector/.env.production` (mode 600) |
| Tunnel | `salesvector-home`, id `7e325a9f-4d5b-4587-b5cd-275c8d2277fb` |
| Tunnel credentials (not in git) | `~/salesvector/.secrets/cloudflared-credentials.json` |
| Compose project | `salesvector` (containers `salesvector-*`, volumes `salesvector_pgdata`, `salesvector_uploads`, …) |
| Deploy | `~/salesvector/deploy/home-deploy.sh` |
| Backups | `~/salesvector-backups`, daily at 03:15 by cron, plus one before every deploy |
| Cloudflare zone settings | DNS `@` and `www` → tunnel; Cache Rule "Bypass API"; Always Use HTTPS; minimum TLS 1.2; Rocket Loader off; Email Address Obfuscation off |

---

## 1. Why a Cloudflare Tunnel

| Option | Verdict for this machine |
|---|---|
| **Cloudflare Tunnel** (used here) | No router port forwarding, works behind CGNAT and dynamic IPs, hides your home IP, free HTTPS certificate, WebSockets supported, free plan is enough. |
| Port forwarding + Caddy with Let's Encrypt | Needs a public, static (or DDNS) IP and open ports 80/443 on your router. Exposes your home IP. Many ISPs use CGNAT, so it often doesn't work at all. |
| Tailscale Funnel | Free, but only on a `*.ts.net` name. It can't serve your own domain. |
| ngrok | A custom domain requires a paid plan. |
| A VPS (Hetzner, DigitalOcean, Lightsail; about $6–12 a month) | More reliable than a home machine (power, internet, uptime). The best choice once real customers depend on it. Section 12 covers moving. |

How a request travels:

```
 Browser ──HTTPS──▶ Cloudflare edge (TLS, CDN, DDoS protection)
                          │
                 outbound-only tunnel (cloudflared opens it; nothing listens on your router)
                          │
          ┌───────────────▼────────────────── your Linux machine ─────────────┐
          │  cloudflared ──▶ caddy:80  (internal router, plain HTTP)          │
          │                    ├── www.*             ──▶ 301 to the apex      │
          │                    ├── /api/*, /media/*  ──▶ api:8000 (FastAPI)   │
          │                    └── everything else   ──▶ web:3000 (Next.js)   │
          │  worker + beat (Celery)   postgres   redis   (internal network)   │
          └───────────────────────────────────────────────────────────────────┘
```

Everything runs on one domain, so cookies are first-party (`SameSite=Lax` works),
CORS is trivial and WebSockets (`/api/v1/ws/...`) need no special handling.
**No container publishes a port on the host.** Nothing is reachable from your
LAN or the internet except through the tunnel.

---

## 2. Know the limits before you start

- **The machine must stay on and online.** If it sleeps, reboots or loses
  internet, the site goes down. Section 4 turns off sleep. A small UPS helps.
- **RAM.** This machine has about 7 GB. The production stack needs about 2–3 GB.
  Running the dev stack (`docker compose up` in your working copy) at the same
  time works but is tight. Stop the dev stack when you don't need it.
- **Upload bandwidth.** Pages and API calls are small, and Cloudflare caches the
  static Next.js assets, so home upload speeds are fine for early traffic.
- **Cloudflare free plan limits.** Request bodies are capped at 100 MB (the app's
  limit is 25 MB, so this is fine). A request that takes longer than **100 seconds**
  gets a 524 error. AI jobs run in Celery and report over WebSocket, so this
  normally doesn't come up. Keep it in mind for any new endpoint that does slow
  work inline.
- **Outbound port 25 is usually blocked on home internet.** Sending through an SMTP
  provider on port 587 is fine. The self-hosted Reacher verifier (needs port 25)
  won't work from home, so use the paid verification providers or run Reacher
  on a VPS.

---

## 3. Put the domain on Cloudflare (one time)

1. In https://dash.cloudflare.com, **Add a site** → `salesvector.online` → **Free** plan.
2. At the registrar, replace the nameservers with the two Cloudflare assigned:
   **`kaiser.ns.cloudflare.com`** and **`wally.ns.cloudflare.com`**.
   The domain was on AWS Route 53, so the change is made in **AWS console →
   Route 53 → Registered domains → salesvector.online → Actions → Edit name servers**.
   (Editing the Route 53 *hosted zone* is not enough; it has to be the
   *registered domain*.) It takes from minutes to 24 hours. Cloudflare emails
   you when the domain is active. To check:
   ```bash
   dig +tcp +norec NS salesvector.online @ns01.trs-dns.com   # the .online registry itself
   ```
3. Settings, all already applied for this zone:
   - **SSL/TLS → Edge Certificates**: *Always Use HTTPS* on, *Minimum TLS Version* 1.2.
   - **Speed → Settings**: *Rocket Loader* **off**, because it breaks Next.js hydration.
   - **Security → Settings**: *Email Address Obfuscation* **off**, because it
     rewrites emails in the CRM pages.
   - **Caching → Cache Rules**: rule "Bypass API". It matches
     `https://salesvector.online/api/*` and its action is **Bypass cache**.
     **This rule is required.** Cloudflare caches `.png` URLs by default, so
     without it the email open-tracking pixel (`/api/v1/track/open/<id>.png`) is
     served from cache and opens stop being recorded.
4. If you send mail from `@salesvector.online`, add the SPF, DKIM and DMARC records
   under **DNS → Records**. Mail-related records must be **DNS only** (grey cloud).
   See [email-marketing-service/](email-marketing-service/) for mailbox warmup.

> The zone also has `dev.salesvector.online` as four proxied `A` records
> (`3.169.173.x`), copied from Route 53 when the domain was added. Those are
> CloudFront IPs, which change over time. If `dev.` is still in use, replace them
> with one CNAME to the CloudFront distribution's `*.cloudfront.net` name.

---

## 4. Prepare the Linux machine (one time)

These need `sudo`, so run them yourself:

```bash
# Docker starts at boot, so every container with restart: unless-stopped comes back after a reboot
sudo systemctl enable --now docker

# Never sleep or suspend
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target

# On a laptop, also ignore the lid: set these in /etc/systemd/logind.conf
#   HandleLidSwitch=ignore
#   HandleLidSwitchExternalPower=ignore
sudo systemctl restart systemd-logind

# Automatic security updates for the OS
sudo apt install -y unattended-upgrades && sudo dpkg-reconfigure -plow unattended-upgrades

# Firewall: the tunnel is outbound-only, so nothing needs to be open inbound
sudo ufw default deny incoming && sudo ufw default allow outgoing
sudo ufw allow OpenSSH        # only if you SSH into this machine
sudo ufw enable
```

> Docker-published ports bypass `ufw`. That is why the production compose file
> publishes **no** ports at all.

### The production checkout

Production runs from its own clone on `main`. Editing, switching branches or
running `docker compose down -v` in your working copy can't affect the live site.

```bash
git clone -b main https://github.com/my-mahmud/sales_pilot.git ~/salesvector
```

---

## 5. The tunnel (one time)

The tunnel is **locally managed**. It was created with the `cloudflared` CLI and
its routing lives in the repo ([deploy/cloudflared/config.yml](../deploy/cloudflared/config.yml)),
not in the Zero Trust dashboard. Because of that, the account doesn't need Zero
Trust onboarding. How it was set up, in case you need to do it again:

```bash
cloudflared tunnel login        # once per machine; any zone in the account works
cd ~/salesvector && mkdir -p .secrets && chmod 700 .secrets
cloudflared tunnel create --credentials-file .secrets/cloudflared-credentials.json salesvector-home
chmod 444 .secrets/cloudflared-credentials.json   # the container runs as a non-root user
# put the printed id in .env.production as TUNNEL_ID
```

DNS records, in **DNS → Records** for salesvector.online:

| Type | Name | Target | Proxy |
|---|---|---|---|
| CNAME | `@` | `7e325a9f-4d5b-4587-b5cd-275c8d2277fb.cfargotunnel.com` | Proxied |
| CNAME | `www` | `7e325a9f-4d5b-4587-b5cd-275c8d2277fb.cfargotunnel.com` | Proxied |

(`cloudflared tunnel route dns` only writes to the zone the login certificate
was issued for, which on this machine is a different domain. That's why these
records were added in the dashboard.)

To add another hostname (say `app.salesvector.online`), add it to
`deploy/cloudflared/config.yml` above the final `http_status:404` line, add the
CNAME as above, then deploy.

The other tunnel on this machine, `sales-tunnel` (`sales.codexmine.com`, using
`~/.cloudflared/config.yml`), is unrelated. Leave it as it is.

---

## 6. Files in the repo

| File | Purpose |
|---|---|
| [docker-compose.home.yml](../docker-compose.home.yml) | The production stack: cloudflared, caddy, web, api, worker, beat, postgres, redis. No published ports. Images are tagged `salesvector-api:<commit>` / `salesvector-web:<commit>`. |
| [deploy/Caddyfile.home](../deploy/Caddyfile.home) | Internal routing: `/api/*` and `/media/*` → api, the rest → web, `www` → 301 to the apex. Trusts the visitor IP from Cloudflare. |
| [deploy/cloudflared/config.yml](../deploy/cloudflared/config.yml) | Tunnel ingress: which hostnames go to `caddy:80`. |
| [deploy/home-deploy.sh](../deploy/home-deploy.sh) | Build, back up, migrate, switch, health-check, roll back on failure. |
| [deploy/home-backup.sh](../deploy/home-backup.sh) | Postgres dump plus an archive of the uploads volume into `~/salesvector-backups`. |

`.gitignore` ignores `/.secrets/` and `/.current-tag`. `.env.production` is
covered by the existing `.env.*` rule.

---

## 7. The production settings file

`~/salesvector/.env.production` is the only place production settings live. It
was created from `apps/api/.env` (SMTP, AI and Google keys) plus fresh production
secrets. The important entries:

```dotenv
# Used by docker-compose.home.yml itself
DOMAIN=salesvector.online
TUNNEL_ID=7e325a9f-4d5b-4587-b5cd-275c8d2277fb
POSTGRES_PASSWORD=<hex>

# App
ENVIRONMENT=production
JWT_SECRET_KEY=<hex>
CREDENTIALS_ENCRYPTION_KEY=<fernet key>
EMAIL_WEBHOOK_SIGNING_SECRET=<hex>
SECURE_COOKIES=true
CORS_ORIGINS=https://salesvector.online
FRONTEND_URL=https://salesvector.online
API_BASE_URL=https://salesvector.online
STORAGE_BACKEND=local
GOOGLE_CALENDAR_REDIRECT_URI=https://salesvector.online/api/v1/integrations/google-calendar/callback
BILLING_PORTAL_RETURN_URL=https://salesvector.online/settings/billing
# + SMTP_*, AI provider keys, GOOGLE_CALENDAR_CLIENT_ID/SECRET
# + later: STRIPE_*, ZEROBOUNCE/NEVERBOUNCE/HUNTER/JEV keys
```

To create fresh secrets:

```bash
openssl rand -hex 32
python3 -c "import base64,os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"   # Fernet key
```

> **Never change `CREDENTIALS_ENCRYPTION_KEY` or `POSTGRES_PASSWORD` once there is
> real data.** The first encrypts every saved integration credential. The second
> is baked into the database volume when it's created. Keep a copy of the whole
> `.env.production` and the tunnel credentials file in a password manager.

After changing a value: `sv up -d` (see the alias in section 8). A rebuild is
needed only for `DOMAIN`, because it's compiled into the web bundle.

External services to point at the domain:
- **Google Cloud Console** → OAuth client → authorized redirect URI
  `https://salesvector.online/api/v1/integrations/google-calendar/callback`.
- **Stripe** → Webhooks → your billing webhook route on `https://salesvector.online/api/v1/...`,
  with its signing secret in `STRIPE_WEBHOOK_SECRET`.
- **Postmark inbound** (if used) → the inbound webhook URL on the new domain.

---

## 8. Checking it's up

```bash
sv ps                                                   # all running / healthy
curl -fsS https://salesvector.online/api/v1/health/ready
sv logs cloudflared --tail 20                           # "Registered tunnel connection" x4
```

Before the nameservers switch, you can still test through Cloudflare by pinning
the name to any Cloudflare IP:

```bash
curl --resolve salesvector.online:443:104.16.0.1 https://salesvector.online/api/v1/health/ready
```

Reboot once as a test. Everything should come back by itself within a minute or two.

### The `sv` alias

Add this to `~/.bashrc`:

```bash
alias sv='docker compose --env-file ~/salesvector/.env.production -f ~/salesvector/docker-compose.home.yml --project-directory ~/salesvector'
# sv ps | sv logs -f api | sv restart worker | sv exec api bash
```

---

## 9. Backups

Cron (`crontab -l`) runs a backup daily at 03:15, and the deploy script runs one
before every migration:

```cron
15 3 * * * /home/mahmudul-hasan/salesvector/deploy/home-backup.sh daily >> /home/mahmudul-hasan/salesvector-backups/backup.log 2>&1
```

Each run writes `db-<time>-<kind>.dump` and `uploads-<time>-<kind>.tgz` and keeps 14 days.

**Keep a copy off this machine.** A dead disk or a stolen laptop takes the local
backups with it. A cheap and easy option is Cloudflare R2, which has 10 GB free:

```bash
sudo apt install -y rclone
rclone config        # new remote "r2", type "s3", provider "Cloudflare", with an R2 API token
```

Then uncomment the `rclone copy` line in `deploy/home-backup.sh`. Google Drive
also works as an rclone remote.

### Restoring

```bash
sv stop api worker beat
docker exec -i salesvector-postgres pg_restore -U salespilot -d salespilot --clean --if-exists \
  < ~/salesvector-backups/db-<timestamp>.dump
docker run --rm -v salesvector_uploads:/u -v ~/salesvector-backups:/b alpine \
  sh -c "cd /u && tar xzf /b/uploads-<timestamp>.tgz"
sv start api worker beat
```

Do a test restore once, so you know the backups actually work.

---

## 10. Shipping new code

```
 ~/my-mahmud/sales_pilot  (working copy, dev stack, hot reload)
        │  feature/* ──PR──▶ dev ──PR──▶ main
        ▼
 ~/salesvector  (production checkout)  ──  ./deploy/home-deploy.sh
```

### Every release

1. Develop and test locally as usual ([local-development.md](local-development.md)).
   CI runs on your PRs.
2. Merge `dev` → `main` and push.
3. Deploy:
   ```bash
   ~/salesvector/deploy/home-deploy.sh
   ```
   The script resets the checkout to `origin/main`, builds images tagged with the
   commit SHA, backs up the database, runs Alembic migrations, switches containers,
   waits for health checks, and rolls back to the previous images on its own if
   the new version is unhealthy.
4. Check https://salesvector.online and `sv logs --tail 50 api worker`.

Options: `DEPLOY_BRANCH=dev ./deploy/home-deploy.sh` deploys another branch.
`SKIP_PULL=1` deploys what's checked out without fetching.

Users see a few seconds of 502 errors while containers swap. That's acceptable
at this stage. Deploy at quiet hours.

> The deploy does `git reset --hard`, so never edit files in `~/salesvector`
> by hand. Change them in the working copy and merge. Untracked files
> (`.env.production`, `.secrets/`, `.current-tag`) are left alone.

### What changes need what

| You changed… | What happens | Anything extra? |
|---|---|---|
| Frontend code | `web` image rebuilt | No |
| Backend / Celery code | `api` image rebuilt; api, worker and beat restart | No |
| Database models | Add an Alembic migration in the PR; the deploy script runs it | Write migrations that the *old* code can still run against (add columns as nullable first, and so on), because a rollback doesn't revert them |
| A new env var | — | Add it to `~/salesvector/.env.production` **before** deploying. Add it to `.env.example` in the PR as well |
| A new `NEXT_PUBLIC_*` var | Baked in at build time | Add it as a build `arg` in `docker-compose.home.yml` |
| A new Celery queue | — | Add it to the worker's `-Q` list in `docker-compose.home.yml` (and the other compose files) |
| Python or npm dependencies | Picked up by the image build | No |
| A new public hostname | — | `deploy/cloudflared/config.yml` + a DNS CNAME (section 5) |
| Only an `.env.production` value | No rebuild needed | `sv up -d` |

### Rolling back

```bash
cat ~/salesvector/.current-tag                  # what is live now
docker images salesvector-api                   # tags you can go back to (the last 5 are kept)
~/salesvector/deploy/home-deploy.sh <old-tag>   # switch images back
```

A rollback swaps images but **doesn't undo migrations**. If a migration itself
broke data, restore the `predeploy` backup the deploy just took (section 9).

### Optional: deploy automatically on push to main

Once the manual flow feels routine, you can register this machine as a **GitHub
Actions self-hosted runner** and add a workflow that runs `home-deploy.sh` on
push to `main`. The runner connects outbound, so it needs no open ports, like
the tunnel. Keep it manual until you trust the process.

---

## 11. Maintenance

**Weekly (2 minutes)**
- `sv ps`: everything is up and healthy.
- `df -h /` and `docker system df`: disk isn't filling up.
- `tail ~/salesvector-backups/backup.log`: backups ran.

**Monitoring (set up once)**
- Free uptime check at https://uptimerobot.com (or Better Stack) on
  `https://salesvector.online/api/v1/health/ready`, alerting your phone or email.
- `cloudflared tunnel info salesvector-home` shows the live connections.

**Monthly**
- Update base images: `sv pull cloudflared caddy postgres redis && sv up -d`.
  Stay on the same Postgres **major** version (16). Upgrading Postgres from one
  major version to the next needs a dump and restore.
- `sudo apt update && sudo apt upgrade`, then reboot if a kernel update asks for it.

**Useful commands**

```bash
sv logs -f api                 # follow API logs
sv logs --since 1h worker      # recent worker logs
sv restart worker              # restart one service
sv exec api alembic current    # which migration the database is on
sv exec postgres psql -U salespilot salespilot   # database shell
```

**Never run these on this machine:** `docker system prune --volumes` or
`docker volume prune`. They delete the production database volume
(`salesvector_pgdata`). Plain `docker image prune` (dangling only) is safe.
`docker image prune -a` also removes your dev images, so it's best avoided.

**Security**
- No ports are published, Postgres and Redis are only on the internal Docker
  network, and the home IP is hidden behind Cloudflare.
- Optionally, put a **Cloudflare Access** policy on admin-only paths for an extra
  login layer. Don't put it in front of `/api/v1/track/*`, webhook routes or the
  public booking pages, which must stay open.
- If Cloudflare *Bot Fight Mode* is on and Stripe or Postmark webhooks start to
  fail, add a WAF skip rule for the webhook paths.

---

## 12. When to move off the home machine

Move to a VPS when you have paying customers, need better uptime than your power
and internet give, or the machine is busy with other work. The move:

1. Create a VPS (2 vCPU / 4 GB RAM is enough to start) and install Docker.
2. Clone the repo, then copy `.env.production` and `.secrets/` across.
3. Take a backup here (section 9) and restore it there.
4. Run the stack on the VPS and stop it here. The tunnel credentials go with it,
   so Cloudflare switches traffic with no DNS change.

The compose file, deploy script and backups all work unchanged on the VPS.
