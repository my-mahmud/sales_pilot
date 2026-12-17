# SalesPilot: auto scaling with a load balancer

This guide extends [`aws-ec2-deployment.md`](aws-ec2-deployment.md). Finish that one first: the site must be live on the single server, with backups working.

Do the parts in order. The current server keeps serving the site until Part 8, and you can go back with one DNS change.

## How it works

```
 users ──HTTPS──▶ sales.mkmahmud.dev (CNAME)
                        │
          ┌─────────────▼──────────────┐
          │ Application Load Balancer  │  HTTPS certificate (ACM)
          │ checks every server: 10 s  │
          └──┬──────────┬───────────┬──┘
             ▼          ▼           ▼
        ┌────────┐ ┌────────┐  ┌ ─ ─ ─ ─ ┐
        │ app 1  │ │ app 2  │    app 3, 4     Auto Scaling group
        │ caddy  │ │ caddy  │  │ added    │  minimum 2, maximum 4
        │ web    │ │ web    │    when busy
        │ api    │ │ api    │  └ ─ ─ ─ ─ ┘
        └───┬────┘ └───┬────┘       │
            └──────────┴─────┬──────┘  private network only
                   ┌─────────▼──────────┐        ┌ ─ ─ ─ ─ ─ ─ ─ ─ ┐
                   │ data server        │◀───────  extra workers
                   │ (your current EC2) │        │ 0 to 2, optional │
                   │ postgres + redis   │          (Part 10)
                   │ worker + beat      │        └ ─ ─ ─ ─ ─ ─ ─ ─ ┘
                   │ backups to S3      │
                   └────────────────────┘
```

There are three separate pieces:

| Piece | What it does |
|---|---|
| **Load balancer (ALB)** | The one public address. Holds the HTTPS certificate, shares requests between the healthy servers, and stops sending to a broken one |
| **Auto Scaling group (ASG)** | Keeps the right number of servers running. Launches, replaces and removes them |
| **Scaling policy** | The rule that decides how many: "keep average CPU near 50%" |

When traffic rises:

1. Average CPU of the app servers stays above 50% for about 3 minutes.
2. CloudWatch raises an alarm and the ASG launches a server from your image (AMI).
3. At boot the server reads the current version and the secret, pulls the Docker images and starts.
4. The load balancer checks `/api/v1/health/ready`. After two passes it sends traffic there.
5. When load stays low for about 15 minutes, the ASG picks a server. The load balancer stops sending it new requests, lets running ones finish, and the server is terminated.

Allow about 5 to 7 minutes from the start of a spike until the new server takes traffic. The minimum of two servers absorbs the spike until then.

## Why Postgres, Redis and beat stay on one server

| Part | Can there be several? | Reason |
|---|---|---|
| `web`, `api` | **Yes** | Logins are tokens, files are in S3, login limits and live job updates go through Redis. Any server can answer any request, so sticky sessions are not needed |
| `worker` | **Yes** | Tasks come from a shared Redis queue, and email and campaign rows are locked before use |
| `beat` | **No** | A second one would start every scheduled task twice |
| `postgres`, `redis` | **No** | Two copies would be two different databases |

So **never** put your current server, or an image of it, into the Auto Scaling group.

**What this does not solve:**
- The data server is still a single point of failure. If it stops, the site stops.
- It is also the final limit. When Postgres is the slow part, more app servers make it worse. Give the data server a bigger type, or move to RDS and ElastiCache.
- The load balancer spreads website and API requests. AI jobs, campaigns and email sending run in `worker`; scaling those is Part 10.

## Cost

Estimates for us-west-2. Check the AWS calculator.

| Item | Monthly |
|---|---|
| Data server (today's cost) | $40 |
| Load balancer, including two public IPs | $25 |
| Each app server (`t3.medium`, disk, public IP) | $36 |
| **Two app servers, normal load** | **about $137** |
| **Four app servers, all month** | **about $210** |

With a minimum of 1, normal load is about $100, but losing that server takes the site down for about 5 minutes. Busy `t3` servers can add CPU credit charges. Raise the budget alert from Part 2.1 of the first guide to $220.

**Do you need it yet?** If the server's CPU is below 60% at peak, changing it to `t3.large` is cheaper and takes 5 minutes: Stop → Actions → Instance settings → Change instance type → Start.

## Your values

| Name | Value |
|---|---|
| `REGION`, `ACCOUNT_ID` | `us-west-2`, `078434747640` |
| `DOMAIN` | `sales.mkmahmud.dev` |
| `<DATA_HOST>` | **Private** IPv4 of the current server, such as `172.31.20.15`: EC2 → instance → Private IPv4 addresses |
| `<VPC>` | The VPC of the current server (the default VPC) |
| `<ALB_DNS>` | After Part 5 |

---

# Part 1: Check limits and permissions

1. **Service Quotas → Amazon EC2 → Running On-Demand Standard (A, C, D, H, I, M, R, T, Z) instances.** This counts vCPUs, and each `t3.medium` has 2. You need at least **18**: 7 servers (14), plus 2 more during a deploy (4). Request **32**. New accounts often start lower, and approval can take a day.

2. **S3 → `sales-pilot-bucket` → Management:** delete the lifecycle rule **`releases`**. It removes release files after 180 days. If you did not deploy for that long, new servers could not start. The files are only a few KB. Keep the `old-versions` rule.

3. **Security groups** (EC2 → Security Groups, all in `<VPC>`):

   | Group | Inbound rules |
   |---|---|
   | `salespilot-alb-sg` (new) | HTTP 80 and HTTPS 443 from `0.0.0.0/0` |
   | `salespilot-app-sg` (new) | HTTP 80 **from `salespilot-alb-sg` only** |
   | `salespilot-worker-sg` (new, for Part 10) | None |
   | `salespilot-sg` (current server) | Keep the existing rules. Add **5432** and **6379** from `salespilot-app-sg`, and both again from `salespilot-worker-sg` |

   As the source, pick the security group by name, never an IP range. Ports 5432 and 6379 must **never** be open to `0.0.0.0/0`.

4. **IAM policy for app servers.** IAM → Policies → Create → JSON, named `salespilot-app`:

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       { "Sid": "Settings", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
         "Resource": "arn:aws:secretsmanager:us-west-2:078434747640:secret:salespilot/prod/env-??????" },
       { "Sid": "Version", "Effect": "Allow", "Action": "ssm:GetParameter",
         "Resource": "arn:aws:ssm:us-west-2:078434747640:parameter/salespilot/prod/current-tag" },
       { "Sid": "Releases", "Effect": "Allow", "Action": "s3:GetObject",
         "Resource": "arn:aws:s3:::sales-pilot-bucket/releases/*" },
       { "Sid": "Media", "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
         "Resource": "arn:aws:s3:::sales-pilot-media-bucket/*" },
       { "Sid": "MediaList", "Effect": "Allow", "Action": "s3:ListBucket",
         "Resource": "arn:aws:s3:::sales-pilot-media-bucket" },
       { "Sid": "Logs", "Effect": "Allow", "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
         "Resource": "arn:aws:logs:us-west-2:078434747640:log-group:/salespilot/app:*" }
     ]
   }
   ```

   App servers cannot read the database backups.

5. **IAM → Roles → Create role → EC2**, named `salespilot-app-role`, with `salespilot-app`, `AmazonSSMManagedInstanceCore` and `AmazonEC2ContainerRegistryReadOnly`.

6. **CloudWatch → Log groups → Create:** `/salespilot/app`, retention **14 days**. App servers come and go, so their logs must be stored outside them.

---

# Part 2: Files to add to the project

Create these on a feature branch from `dev`. They go into the existing release bundle, because it already contains the `deploy` folder.

### `deploy/node/docker-compose.yml`

```yaml
# App and worker servers in the Auto Scaling groups. See docs/aws-auto-scaling.md.
# Started by start.sh with one profile: app or worker.
name: salespilot

x-logging: &logging
  driver: awslogs
  options:
    awslogs-region: ${AWS_REGION:?}
    awslogs-group: /salespilot/app
    tag: "{{.Name}}/{{.ID}}"

x-api: &api
  image: ${ECR_REGISTRY:?}/salespilot-api:${IMAGE_TAG:?}
  env_file: /opt/salespilot/.env.production
  user: app
  environment:
    DATABASE_URL: postgresql+asyncpg://salespilot:${POSTGRES_PASSWORD:?}@${DATA_HOST:?}:5432/salespilot
    REDIS_URL: redis://:${REDIS_PASSWORD:?}@${DATA_HOST:?}:6379/0
    # Only Caddy can reach the API, and Caddy sets X-Forwarded-For itself.
    FORWARDED_ALLOW_IPS: "*"
  restart: unless-stopped
  logging: *logging

services:
  caddy:
    profiles: [app]
    image: caddy:2-alpine
    restart: unless-stopped
    ports: ["80:80"]
    volumes: ["./Caddyfile:/etc/caddy/Caddyfile:ro"]
    # The load balancer sees this server only once both are healthy.
    depends_on:
      web: { condition: service_healthy }
      api: { condition: service_healthy }
    logging: *logging

  web:
    profiles: [app]
    image: ${ECR_REGISTRY:?}/salespilot-web:${IMAGE_TAG:?}
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "node", "-e", "fetch('http://127.0.0.1:3000/login').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"]
      interval: 10s
      timeout: 5s
      retries: 12
    logging: *logging

  api:
    <<: *api
    profiles: [app]
    # One process uses one CPU core; t3.medium has two.
    command: [uvicorn, "app.main:app", --host, 0.0.0.0, --port, "8000", --workers, "2"]
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/v1/health/ready', timeout=4)"]
      interval: 10s
      timeout: 5s
      retries: 12

  # No beat here: the only one runs on the data server.
  worker:
    <<: *api
    profiles: [worker]
    command:
      - celery
      - -A
      - app.workers.celery_app
      - worker
      - --loglevel=info
      - -Q
      - ai,research,email,sending,metrics,inbox,meetings,campaigns,analytics,billing,verification,enrichment,crm,celery
      - --concurrency=6
    stop_grace_period: 130s
```

### `deploy/node/Caddyfile`

The load balancer keeps any `X-Forwarded-For` a visitor sends and adds the real IP after it. The API uses the **first** address for its login limit, so a visitor could fake it. This file passes on only the real address. Do not simplify those lines away.

```
{
	auto_https off
	admin off
	servers {
		trusted_proxies static private_ranges
		trusted_proxies_strict
	}
}

:80 {
	encode zstd gzip
	header Strict-Transport-Security "max-age=31536000"

	request_body {
		max_size 30MB
	}

	handle /api/* {
		reverse_proxy api:8000 {
			header_up X-Forwarded-For {client_ip}
		}
	}
	handle {
		reverse_proxy web:3000 {
			header_up X-Forwarded-For {client_ip}
		}
	}
}
```

### `deploy/node/start.sh`

```bash
#!/usr/bin/env bash
# Starts one Auto Scaling server. Called at first boot by the launch template.
# Usage: start.sh <image tag> <app|worker>
set -Eeuo pipefail

IMAGE_TAG="${1:?tag}"; ROLE="${2:?app or worker}"
HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE=/opt/salespilot/.env.production
# shellcheck disable=SC1091
source /etc/salespilot/server.env
export AWS_DEFAULT_REGION="$AWS_REGION" AWS_REGION ECR_REGISTRY IMAGE_TAG

umask 077
aws secretsmanager get-secret-value --secret-id "$SECRET_ID" --query SecretString --output text \
  | bash "$HERE/../render-env.sh" > "$ENV_FILE.new"
mv "$ENV_FILE.new" "$ENV_FILE"
umask 022

aws ecr get-login-password | docker login --username AWS --password-stdin "$ECR_REGISTRY" >/dev/null
compose() { docker compose --env-file "$ENV_FILE" -f "$HERE/docker-compose.yml" --profile "$ROLE" "$@"; }
compose pull --quiet

if [ "$ROLE" = worker ]; then
  install -m 755 "$HERE/drain-worker.sh" /usr/local/bin/salespilot-drain
  cat > /etc/systemd/system/salespilot-drain.service <<'EOF'
[Unit]
Description=Stop the worker cleanly before Auto Scaling removes this server
After=docker.service
[Service]
ExecStart=/usr/local/bin/salespilot-drain
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now salespilot-drain.service
fi

compose up -d --wait --wait-timeout 240
echo "Started $ROLE $IMAGE_TAG"
```

### `deploy/node/drain-worker.sh`

```bash
#!/usr/bin/env bash
# Auto Scaling announces a removal in the instance metadata. Let running tasks finish.
set -uo pipefail
IMDS=http://169.254.169.254/latest
while true; do
  TOKEN="$(curl -sf -m 3 -X PUT "$IMDS/api/token" -H 'X-aws-ec2-metadata-token-ttl-seconds: 60')"
  STATE="$(curl -sf -m 3 -H "X-aws-ec2-metadata-token: $TOKEN" "$IMDS/meta-data/autoscaling/target-lifecycle-state")"
  if [ "$STATE" = Terminated ]; then
    docker stop -t 130 salespilot-worker-1
    exit 0
  fi
  sleep 5
done
```

### `deploy/node/rollout.sh`

Runs in GitHub Actions. It replaces the servers one by one with the new version. If that fails, it puts the app servers back on the previous version.

```bash
#!/usr/bin/env bash
# Usage: APP_ASG=... [WORKER_ASG=...] rollout.sh <image tag>
set -Eeuo pipefail

TAG="${1:?tag}"
PARAM=/salespilot/prod/current-tag
PREVIOUS="$(aws ssm get-parameter --name "$PARAM" --query Parameter.Value --output text)"

set_tag() { aws ssm put-parameter --name "$PARAM" --type String --overwrite --value "$1" >/dev/null; }

status() {
  aws autoscaling describe-instance-refreshes --auto-scaling-group-name "$1" \
    --instance-refresh-ids "$2" --query 'InstanceRefreshes[0].Status' --output text
}

refresh() { # refresh <asg>
  local asg="$1" desired id state
  desired="$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$asg" \
    --query 'AutoScalingGroups[0].DesiredCapacity' --output text)" || return 1
  # Nothing is running; the next server to launch reads the new version by itself.
  if [ "$desired" = 0 ]; then echo "$asg: no servers"; return 0; fi

  id="$(aws autoscaling start-instance-refresh --auto-scaling-group-name "$asg" \
    --preferences '{"MinHealthyPercentage":100,"MaxHealthyPercentage":150,"InstanceWarmup":180,"SkipMatching":false}' \
    --query InstanceRefreshId --output text)" || return 1
  for _ in $(seq 1 150); do
    sleep 10
    state="$(status "$asg" "$id" || echo Unknown)"
    echo "$asg: $state"
    case "$state" in
      Successful) return 0 ;;
      Failed|Cancelled|RollbackSuccessful|RollbackFailed) return 1 ;;
    esac
  done
  echo "$asg: not finished after 25 minutes, cancelling"
  aws autoscaling cancel-instance-refresh --auto-scaling-group-name "$asg" >/dev/null || true
  for _ in $(seq 1 30); do
    state="$(status "$asg" "$id" || echo Unknown)"
    case "$state" in Cancelled|Failed|Successful) break ;; esac
    sleep 10
  done
  return 1
}

set_tag "$TAG"
if ! refresh "$APP_ASG"; then
  if [ "$PREVIOUS" != "$TAG" ]; then
    echo "::error::Rollout failed. Returning the app servers to $PREVIOUS"
    set_tag "$PREVIOUS"
    refresh "$APP_ASG" || echo "::error::The return to $PREVIOUS also failed. Check the ASG Activity tab"
  fi
  echo "::error::The data server still runs $TAG. Run the workflow again with the previous tag"
  exit 1
fi

if [ -n "${WORKER_ASG:-}" ]; then
  refresh "$WORKER_ASG" || { echo "::error::Worker rollout failed; the app servers run $TAG"; exit 1; }
fi
echo "Rolled out $TAG"
```

---

# Part 3: Files to change

### `docker-compose.prod.yml`

Redis gets a password, because other servers can now reach it. Both services also listen on the private address.

In `x-api`, replace the `REDIS_URL` line:

```yaml
    REDIS_URL: redis://:${REDIS_PASSWORD:?}@redis:6379/0
```

In `postgres`, replace the `ports` line and add `command`:

```yaml
    # Loopback for SSH tunnels, private address for the app servers. Never 0.0.0.0.
    ports: ["127.0.0.1:5432:5432", "${DATA_HOST:?}:5432:5432"]
    command: [postgres, -c, max_connections=300]
```

In `redis`, replace `command` and add `environment` and `ports`:

```yaml
    command: [redis-server, --appendonly, "yes", --maxmemory-policy, noeviction, --requirepass, "${REDIS_PASSWORD:?}"]
    environment:
      REDISCLI_AUTH: ${REDIS_PASSWORD:?}
    ports: ["${DATA_HOST:?}:6379:6379"]
```

**Why 300 connections:** each API process can open up to 15. With 2 processes on each of 6 servers (4, plus 2 during a deploy) that is 180. Workers, beat and backups need the rest.

### `deploy/restore-db.sh`

App servers would reconnect in the middle of a restore and make it fail. Block connections to the old database first. Replace the line `sql postgres "SELECT pg_terminate_backend...` and the `if` block that follows the first rename with:

```bash
sql postgres "ALTER DATABASE salespilot WITH ALLOW_CONNECTIONS false"
sql postgres "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname IN ('salespilot','$NEW') AND pid<>pg_backend_pid()" >/dev/null
if ! sql postgres "ALTER DATABASE salespilot RENAME TO $OLD"; then
  sql postgres "ALTER DATABASE salespilot WITH ALLOW_CONNECTIONS true"
  echo "Swap failed; nothing was changed"; exit 1
fi
if ! sql postgres "ALTER DATABASE $NEW RENAME TO salespilot"; then
  sql postgres "ALTER DATABASE $OLD RENAME TO salespilot"
  sql postgres "ALTER DATABASE salespilot WITH ALLOW_CONNECTIONS true"
  echo "Swap failed; the original database is back in place"; exit 1
fi
```

This replaces the original rename line too. To look inside the kept old database later, first run `ALTER DATABASE <name> WITH ALLOW_CONNECTIONS true`.

### `.github/workflows/deploy.yml`

Change `timeout-minutes: 60` to `timeout-minutes: 120`. Then add these two steps **between** "Deploy on the server" and "Check the public site":

```yaml
      # The first credentials last one hour; a slow build and rollout can take longer.
      - uses: aws-actions/configure-aws-credentials@v6
        if: vars.APP_ASG != ''
        with:
          role-to-assume: ${{ vars.AWS_DEPLOY_ROLE_ARN }}
          aws-region: ${{ vars.AWS_REGION }}

      - name: Roll out to the app servers
        if: vars.APP_ASG != ''
        env:
          APP_ASG: ${{ vars.APP_ASG }}
          WORKER_ASG: ${{ vars.WORKER_ASG }}
        run: bash deploy/node/rollout.sh "$TAG"
```

Until you create the variable `APP_ASG` (Part 9), both steps are skipped and deploys work as they do today.

### Allow GitHub to roll out

IAM → Roles → `salespilot-github-deploy` → edit the inline policy and add to `Statement`:

```json
{ "Effect": "Allow", "Action": ["ssm:GetParameter", "ssm:PutParameter"],
  "Resource": "arn:aws:ssm:us-west-2:078434747640:parameter/salespilot/prod/current-tag" },
{ "Effect": "Allow", "Action": ["autoscaling:StartInstanceRefresh", "autoscaling:CancelInstanceRefresh"],
  "Resource": "arn:aws:autoscaling:us-west-2:078434747640:autoScalingGroup:*:autoScalingGroupName/salespilot-*" },
{ "Effect": "Allow", "Action": ["autoscaling:DescribeInstanceRefreshes", "autoscaling:DescribeAutoScalingGroups"],
  "Resource": "*" }
```

---

# Part 4: Release this to the current server

1. **Add two values to the secret first.** Secrets Manager → `salespilot/prod/env` → Edit:

   | Key | Value |
   |---|---|
   | `DATA_HOST` | `<DATA_HOST>`, the private IP |
   | `REDIS_PASSWORD` | Output of `openssl rand -hex 32` (hex only) |

2. Merge the branch into `dev`, then `dev` → `main`. Postgres and Redis restart once, so expect up to a minute of interruption. Choose a quiet hour.

3. Check, on the server as root:

   ```bash
   docker ps                                   # still 7 containers
   ss -ltn | grep -E ':5432|:6379'             # 127.0.0.1 and the private IP, never 0.0.0.0
   docker exec salespilot-redis-1 redis-cli ping            # PONG
   docker exec salespilot-postgres psql -U salespilot -Atc 'show max_connections'   # 300
   ```

4. Read the version, `cat /opt/salespilot/current-tag`, then **Systems Manager → Parameter Store → Create parameter**:
   - Name `/salespilot/prod/current-tag`, tier Standard, type **String**
   - Value: the 12 characters you just read

---

# Part 5: The load balancer

### 5.1 Certificate

**Certificate Manager** (in us-west-2) **→ Request → Public**, domain `sales.mkmahmud.dev`, **DNS validation**. Add the CNAME it shows at your DNS provider (on Cloudflare: DNS only). Wait for **Issued**. Keep that CNAME forever: AWS uses it to renew the certificate.

### 5.2 Target group

**EC2 → Target Groups → Create**

| Setting | Value |
|---|---|
| Target type | **Instances** |
| Name | `salespilot-app-tg` |
| Protocol, port, version | HTTP, 80, HTTP1 |
| VPC | `<VPC>` |
| Health check path | `/api/v1/health/ready` |
| Healthy / unhealthy threshold | 2 / 3 |
| Timeout / interval | 5 s / 10 s |
| Success codes | 200 |
| Targets | **None.** The ASG adds them |

After creating it, **Attributes → Edit**: deregistration delay **120 s**, algorithm **Least outstanding requests**, stickiness **off**.

This health check deliberately does not test the database. If it did, a short database problem would mark every server unhealthy, and the ASG would terminate them all.

### 5.3 Load balancer

**EC2 → Load Balancers → Create → Application Load Balancer**

| Setting | Value |
|---|---|
| Name | `salespilot-alb` |
| Scheme, IP type | Internet-facing, IPv4 |
| Network | `<VPC>`, **two** availability zones; one must be the data server's zone |
| Security group | `salespilot-alb-sg` **only** |
| Listener HTTPS 443 | Forward to `salespilot-app-tg`, certificate from ACM |
| Listener HTTP 80 | **Redirect** to HTTPS 443, code 301 |

Then **Attributes → Edit**: idle timeout **300 s** (live AI job updates use WebSockets), deletion protection **on**, "X-Forwarded-For header" mode **Append** (the default).

Note the DNS name as `<ALB_DNS>`. The load balancer's IP addresses change, so never put one in DNS.

---

# Part 6: The server image and launch template

### 6.1 Build the image (AMI)

Docker is installed once in the image, so new servers start faster and do not depend on package sites during a spike. The image contains **no** secrets and no application code.

1. Launch a temporary instance: `salespilot-ami-builder`, Ubuntu 24.04 x86, `t3.medium`, 20 GB gp3 encrypted, your key pair, a new security group with SSH from **My IP**. No IAM role.
2. Connect with SSH, `sudo -i`, then:

   ```bash
   apt-get update && apt-get -y upgrade
   apt-get install -y ca-certificates curl unzip jq unattended-upgrades
   install -m 0755 -d /etc/apt/keyrings
   curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
   echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
   apt-get update
   apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
   systemctl enable docker

   curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscli.zip
   unzip -qo /tmp/awscli.zip -d /tmp && /tmp/aws/install --update

   fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile
   echo "/swapfile none swap sw 0 0" >> /etc/fstab
   mkdir -p /etc/salespilot /opt/salespilot/releases
   docker compose version && aws --version
   ```

3. Remove what must not be copied, then power off:

   ```bash
   rm -rf /tmp/aws* /home/ubuntu/.ssh/authorized_keys /root/.ssh/authorized_keys /root/.bash_history
   cloud-init clean --logs --machine-id
   poweroff
   ```

4. EC2 → select it → **Actions → Image and templates → Create image**: `salespilot-node-YYYY-MM-DD`. When the AMI is **Available**, terminate the builder and delete its security group.

### 6.2 Launch template

**EC2 → Launch Templates → Create**

| Setting | Value |
|---|---|
| Name | `salespilot-app` |
| Auto Scaling guidance | Tick |
| AMI | **My AMIs** → `salespilot-node-...` |
| Type | `t3.medium` |
| Key pair | **Don't include**. Use Session Manager to connect |
| Subnet | **Don't include** |
| Security group | `salespilot-app-sg` |
| Auto-assign public IP | **Enable**, under advanced network configuration: they need outbound internet for ECR and AI providers. Set the security group on this network interface. Only the load balancer can connect in |
| Disk | 20 GB gp3, encrypted |
| Instance tag | `Name` = `salespilot-app` |
| Advanced → IAM instance profile | `salespilot-app-role` |
| Advanced → Metadata version | V2 only |
| Advanced → **Metadata response hop limit** | **2** |
| Advanced → Detailed CloudWatch monitoring | **Enable** (1-minute data, so scaling reacts faster) |
| Advanced → User data | Below |

```bash
#!/bin/bash
set -euo pipefail
ROLE=app
cat > /etc/salespilot/server.env <<'EOF'
AWS_REGION=us-west-2
ECR_REGISTRY=078434747640.dkr.ecr.us-west-2.amazonaws.com
OPS_BUCKET=sales-pilot-bucket
SECRET_ID=salespilot/prod/env
EOF
export HOME=/root PATH=$PATH:/usr/local/bin AWS_DEFAULT_REGION=us-west-2
TAG=$(aws ssm get-parameter --name /salespilot/prod/current-tag --query Parameter.Value --output text)
DIR=/opt/salespilot/releases/$TAG
mkdir -p "$DIR"
aws s3 cp --only-show-errors "s3://sales-pilot-bucket/releases/$TAG.tgz" /tmp/release.tgz
tar xzf /tmp/release.tgz -C "$DIR"
bash "$DIR/deploy/node/start.sh" "$TAG" "$ROLE"
```

User data is not secret storage: never put a password in it.

---

# Part 7: The Auto Scaling group

### 7.1 Create it

**EC2 → Auto Scaling Groups → Create**

| Setting | Value |
|---|---|
| Name | `salespilot-app` |
| Launch template, version | `salespilot-app`, **Latest** |
| Network | `<VPC>`, the subnets of the **same two zones** as the load balancer |
| Load balancing | Attach to existing → target group `salespilot-app-tg` |
| **Elastic Load Balancing health checks** | **Turn on** |
| Health check grace period | 300 s |
| Desired / Min / Max | **2 / 2 / 4** |
| Scaling policy | **Target tracking**: name `cpu-50`, Average CPU utilization, target **50** |
| Instance warmup | 180 s |
| Instance maintenance policy | **Launch before terminating**: min 100%, max 150% |
| Monitoring | Enable group metrics collection |

The maximum also limits your bill and your database connections. Before raising it above 4, recalculate the connections (Part 3).

### 7.2 Check the servers

Wait about 5 minutes: **Target Groups → `salespilot-app-tg` → Targets** must show two **healthy**. If not, see Troubleshooting.

### 7.3 Test the load balancer before moving the domain

From your computer, in Git Bash. This reaches the load balancer while the domain still points to the old server:

```bash
ALB_IP=$(nslookup <ALB_DNS> 8.8.8.8 | grep -oE '([0-9]+\.){3}[0-9]+' | tail -1)
curl -s --resolve sales.mkmahmud.dev:443:$ALB_IP https://sales.mkmahmud.dev/api/v1/health/ready
curl -s -o /dev/null -w '%{http_code}\n' --resolve sales.mkmahmud.dev:443:$ALB_IP https://sales.mkmahmud.dev/login
```

Expect `"status":"ready"` and `200`.

For a real test in the browser, add `<that IP> sales.mkmahmud.dev` to `C:\Windows\System32\drivers\etc\hosts`, log in, upload a logo, and run an AI job. Remove the line afterwards.

---

# Part 8: Move the domain

1. At your DNS provider, **replace** the A record:

   | Type | Name | Value | TTL |
   |---|---|---|---|
   | CNAME | `sales` | `<ALB_DNS>` | 300 |

   On Cloudflare keep it **DNS only**.

2. Check that `nslookup sales.mkmahmud.dev` shows the load balancer name, then use the site normally: log in, open leads, upload a file, run an AI job.

**To go back:** replace the CNAME with the old A record to the Elastic IP. The old server still runs everything, so both work at the same time with the same database.

Leave it like this for **two days** before Part 9.

---

# Part 9: Finish the switch

1. **Let deploys reach the app servers.** GitHub → Settings → Secrets and variables → Actions → Variables: `APP_ASG` = `salespilot-app`.

   > If you deployed during the two days, the app servers are still on the older version until the next deploy. Best: do not deploy between Part 7 and this step.

2. **Make the current server data-only.** On a feature branch:

   - In `docker-compose.prod.yml`, add this line to `caddy`, `web` and `api`:

     ```yaml
         profiles: [app]
     ```

   - In `deploy/deploy.sh`: change `for svc in worker beat caddy; do` to `for svc in worker beat; do`, change `!= 3` to `!= 2`, and change the log line to `compose "$TAG" logs --tail 40 worker beat || true`.
   - In `deploy/restore-db.sh`: change `up -d api worker beat` to `up -d worker beat`, and `compose stop api worker beat` to `compose stop worker beat`.

   Merge it to `main`. The migrations still run on this server, because `docker compose run api` works with a profile.

3. After that deploy succeeds, remove the old containers once, on the data server as root:

   ```bash
   docker rm -f salespilot-caddy-1 salespilot-web-1 salespilot-api-1
   docker ps                # 4: postgres, redis, worker, beat
   ```

4. In `salespilot-sg`, **delete the rules for ports 80 and 443**. Keep SSH from My IP, and 5432 and 6379 from the security groups. Keep the Elastic IP.

## How a deploy works now

1. GitHub builds the images, as before.
2. The data server backs up, migrates, and updates `worker` and `beat`.
3. GitHub saves the version in `/salespilot/prod/current-tag` and starts an **instance refresh**: new servers start, pass the health check, and only then are old ones removed.

Deploys take about 15 minutes longer, but visitors should see no interruption.

- **Migration rule:** old and new code now run at the same time during *every* deploy. A migration must work with the previous version.
- **Roll back:** as before, Actions → Run workflow with the earlier tag. Only tags released **after Part 4** work, because older ones have no `deploy/node` folder.
- **Change a secret:** edit it and run the workflow. Changing it without a deploy gives new servers the new value and old servers the old one.
- **Never change an app server by hand.** It will be deleted.

---

# Part 10: Scale the background workers (optional)

Do this only if AI jobs, campaigns or emails wait too long while the website itself is fast. CPU is a poor signal here, because workers mostly wait for AI providers. Use the number of waiting tasks instead.

The data server keeps its own worker, so this group normally has **0** servers and costs nothing for servers.

**Before adding workers, check your AI provider's rate limit.** More workers send more requests at once. If the provider already answers 429, they will not help.

### 10.1 Publish the queue length

Add `deploy/queue-metric.sh`:

```bash
#!/usr/bin/env bash
# Publishes the number of waiting Celery tasks. Runs on the data server every minute.
set -Eeuo pipefail
# shellcheck disable=SC1091
source /etc/salespilot/server.env
export AWS_DEFAULT_REGION="$AWS_REGION"
TOTAL=0
for q in ai research email sending metrics inbox meetings campaigns analytics billing celery; do
  N="$(docker exec salespilot-redis-1 redis-cli --raw LLEN "$q")"
  TOTAL=$((TOTAL + N))
done
aws cloudwatch put-metric-data --namespace SalesPilot --metric-name QueueBacklog --value "$TOTAL" --unit Count
```

Add `deploy/systemd/salespilot-queue.service`:

```ini
[Unit]
Description=Publish SalesPilot queue length
[Service]
Type=oneshot
Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
ExecStart=/bin/bash /opt/salespilot/current/deploy/queue-metric.sh
```

Add `deploy/systemd/salespilot-queue.timer`:

```ini
[Unit]
Description=Publish SalesPilot queue length every minute
[Timer]
OnCalendar=*:*:00
AccuracySec=5s
[Install]
WantedBy=timers.target
```

Deploy, then once on the data server as root:

```bash
systemctl enable --now salespilot-queue.timer
systemctl start salespilot-queue.service && systemctl status salespilot-queue.service --no-pager
```

### 10.2 Worker group

1. Launch template `salespilot-worker`: copy `salespilot-app`, but set security group `salespilot-worker-sg`, tag `Name` = `salespilot-worker`, and `ROLE=worker` in the user data.
2. Auto Scaling group `salespilot-worker`: that template, the same subnets, **no** load balancer, EC2 health checks only, Desired/Min/Max **0 / 0 / 2**, no scaling policy yet.
3. The group → **Instance management → Lifecycle hooks → Create**: name `drain`, transition **Instance terminate**, heartbeat timeout **180 s**, default result **CONTINUE**. Without it, a running task is cut off and starts again only about an hour later.
4. GitHub variable `WORKER_ASG` = `salespilot-worker`.

### 10.3 Scaling rules

Create two CloudWatch alarms on `SalesPilot` / `QueueBacklog`, missing data **treat as missing**:

| Alarm | Condition |
|---|---|
| `queue-high` | Average over 1 minute ≥ **50**, 5 of 5 datapoints |
| `queue-low` | Average over 1 minute ≤ **5**, 15 of 15 datapoints |

The group → **Automatic scaling → Create dynamic scaling policy → Step scaling**:

| Policy | Alarm | Action |
|---|---|---|
| `workers-out` | `queue-high` | **Set to 1** when 50 to 200, **Set to 2** when 200 or more |
| `workers-in` | `queue-low` | **Set to 0** when 5 or less |

50 and 5 are starting values. Look at your real `QueueBacklog` graph after a week and adjust them.

If a mailbox provider allows only listed IP addresses, note that extra workers do not use your Elastic IP.

---

# Part 11: Prove it works

**Scale out.** EC2 → select each app server → Connect → **Session Manager**. Run this on **both**, because the rule uses the average:

```bash
for i in 1 2; do timeout 900 yes > /dev/null & done
```

Watch ASG → **Activity**. Within about 7 minutes a third server starts, and the target group shows it healthy.

**Scale in.** After the 15 minutes end, wait about 20 more. The group returns to 2.

**Self-healing.** Terminate one app server in the EC2 console. The site must stay up and a replacement must appear.

**Real load.** Test realistic pages with a tool such as k6, at a quiet hour, and watch the data server's CPU at the same time. If *its* CPU is the one near 100%, more app servers will not help.

## Alerts

Use the SNS topic `salespilot-alerts`:

| Alarm | Metric | Condition |
|---|---|---|
| Servers unhealthy | `ApplicationELB` / `UnHealthyHostCount` (target group + load balancer), Maximum, 1 minute | 1 or more, 10 of 10 |
| No servers | `ApplicationELB` / `HealthyHostCount`, Minimum, 1 minute | Lower than 1, 2 of 2, missing data **bad** |
| Errors | `ApplicationELB` / `HTTPCode_Target_5XX_Count`, Sum, 5 minutes | More than 20 |
| Load balancer errors | `ApplicationELB` / `HTTPCode_ELB_5XX_Count`, Sum, 5 minutes | More than 20 |
| At maximum | `AutoScaling` / `GroupInServiceInstances` for `salespilot-app`, Minimum, 5 minutes | 4 or more, 3 of 3 |
| Data server busy | `EC2` / `CPUUtilization` for the **data server**, Average, 5 minutes | More than 80, 3 of 3 |

Keep the existing backup, disk and server alarms.

---

# Running it

| Task | How |
|---|---|
| App logs | CloudWatch → Log groups → `/salespilot/app` |
| Open a shell | EC2 → instance → Connect → Session Manager |
| Boot log | On the server: `cat /var/log/cloud-init-output.log` |
| Expecting a big day | Raise **Min** beforehand, for example to 3, and lower it afterwards |
| Save money at night | ASG → Automatic scaling → Scheduled actions: Min 1 at night, Min 2 in the morning. Set Desired too |
| Monthly | Rebuild the AMI (6.1), create a new launch template version with it, run a deploy. Delete old AMIs and their snapshots |
| Database connections | `docker exec salespilot-postgres psql -U salespilot -Atc 'select count(*) from pg_stat_activity'` |

**Replacing the data server** (disaster recovery table in the first guide): also update `DATA_HOST` in the secret if the private IP changed, then run the deploy. App servers cannot work until then.

**Known limit:** each open live AI-progress view holds one database connection in the API. One app server has about 30, so around 30 open views on one server can block its other requests **while CPU is still low**, and scaling does not react. If you get near that, change the WebSocket code (`apps/api/app/api/v1/ws_ai_jobs.py`) to use a short database session for each check.

**When to go further:** move Postgres to RDS Multi-AZ and Redis to ElastiCache when the data server's CPU is the bottleneck, or when an outage of that one server is no longer acceptable.

---

# Troubleshooting

| Symptom | Cause and fix |
|---|---|
| ASG launches and terminates servers in a loop | The app does not start. Read `/var/log/cloud-init-output.log` quickly, or ASG → Details → Advanced → **Suspend** `Terminate` while you look, then resume it |
| `403` or `404` on the release download | The `.tgz` for `current-tag` is missing, or `salespilot-app-role` lacks access |
| `No such file ... deploy/node/start.sh` | `current-tag` is a release from before Part 4 |
| `DATA_HOST` or `REDIS_PASSWORD` is required | Missing in the secret |
| API cannot connect to 5432 or 6379 | Security group rule (Part 1), or wrong `DATA_HOST` |
| Data server deploy: `cannot assign requested address` | `DATA_HOST` is not this server's private IP |
| `NOAUTH` or `WRONGPASS` from Redis | Servers have different passwords. Run a deploy |
| `too many clients already` | Lower Max, or raise `max_connections` after checking the server's memory |
| Container fails with an `awslogs` error | Log group `/salespilot/app` does not exist, or the role lacks `logs:` permissions |
| Target unhealthy: timeout | `salespilot-app-sg` does not allow port 80 from `salespilot-alb-sg` |
| 502 from the load balancer | App containers are not running. See the logs |
| 503 | No healthy targets |
| 504 | A request took longer than 300 s, or the database is stuck |
| "Too many login attempts" for everyone | `trusted_proxies` is missing in `deploy/node/Caddyfile`, so all visitors look like one IP |
| New server launch fails: `VcpuLimitExceeded` | Quota (Part 1) |
| CPU high but no new server | Already at Max, the average of all servers is below 50%, or a warmup is running. See ASG → Activity |
| Deploy: `AccessDenied` on `StartInstanceRefresh` | Policy addition in Part 3 is missing |
| Deploy: `InstanceRefreshInProgress` | One is already running. Wait, or cancel it in ASG → Instance refresh |
| Scheduled tasks run twice | A second `beat` is running somewhere. Only the data server may have one |

---

# Final checklist

- [ ] vCPU quota is 18 or more
- [ ] The `releases` lifecycle rule is deleted
- [ ] 5432 and 6379 are open to security groups only, never to `0.0.0.0/0`
- [ ] Certificate issued; HTTP redirects to HTTPS
- [ ] Two healthy targets in two availability zones
- [ ] Login, upload and a live AI job work through the load balancer
- [ ] Login sessions on the account page show your real IP, not `172.31...`
- [ ] CPU test added a server, and it was removed afterwards
- [ ] A terminated server was replaced while the site stayed up
- [ ] A deploy replaced the servers without interruption
- [ ] A rollback to an earlier tag (after Part 4) works
- [ ] Exactly one `beat`, on the data server
- [ ] Backups still arrive every 30 minutes, and `restore-db.sh test latest` passed
- [ ] Ports 80 and 443 are closed on the data server
- [ ] All alarms exist; the budget alert is raised
