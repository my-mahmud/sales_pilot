# SalesPilot: deploy to AWS on one EC2 server

This guide goes from nothing to a live site that deploys automatically. Do the parts in order.

It replaces the two-server RDS design in `docs/aws-deployment.md`. Section 13.1 of that file (creating Stripe products and prices) still applies.

## What you are building

```
 developer ── feature/* ──PR──▶ dev ──PR──▶ main        only biplobcoder1 can merge
                                             │
                                   GitHub Actions (automatic)
                                   1. builds the images ──▶ ECR
                                   2. tells the server to deploy (SSM, no SSH)
                                             │
 users ──HTTPS──▶ your domain ──▶ ┌──────────▼─────────────────────────┐
                                  │ EC2 (Ubuntu 24.04, t3.medium)      │
                                  │  caddy  HTTPS, automatic TLS       │
                                  │  web    Next.js                    │
                                  │  api    FastAPI                    │
                                  │  worker + beat   Celery            │
                                  │  postgres + redis  on /data disk   │
                                  └───────┬───────────────────┬────────┘
                                 every 30 min                 uploads
                                          ▼                   ▼
                                  S3 ops bucket        S3 media bucket
```

| Your requirement | How it is met |
|---|---|
| Developers cannot push to `main` | Branch protection: changes only through a pull request |
| Only `biplobcoder1` can merge to `main` | "Restrict who can push" contains only `biplobcoder1` |
| Only `dev` can be merged into `main` | Required check `source-branch` |
| A merge deploys automatically | `deploy.yml` runs on every update of `main` |
| Database on the EC2 server | Postgres container with its files on a separate disk |
| Backup to S3 every 30 minutes | systemd timer, plus an email alert if backups stop |
| Secrets in AWS Secrets Manager | One secret, read by the server on every deploy |
| Your own domain | One DNS record and one setting; HTTPS is automatic |

**Cost:** about $40 a month in us-west-2 (t3.medium about $30, 60 GB of disk about $5, public IP about $4, Secrets Manager $0.40, the rest small). This is an estimate; check the AWS calculator for your region.

**Limits of one server:**
- You can lose up to 30 minutes of data if the data disk is destroyed.
- Each deploy causes a few seconds of interruption.
- If the server is down, the site is down.

### Your values

These are already filled in everywhere below. Only the last three rows are still open.

| Name | Value |
|---|---|
| `REPO` | `my-mahmud/sales_pilot` |
| `REGION` | `us-west-2` (Oregon) |
| `ACCOUNT_ID` | `078434747640` |
| `DOMAIN` | `sales.mkmahmud.dev` |
| `OPS_BUCKET` | `sales-pilot-bucket` |
| `MEDIA_BUCKET` | `sales-pilot-media-bucket` |
| `DEPLOY_ROLE_ARN` | `arn:aws:iam::078434747640:role/salespilot-github-deploy` (exists after 4.3, if you use that exact name) |
| `KEY_FILE` | Path of your `.pem` file, without `.pem`: replace `<KEY_FILE>` in 3.3 and Part 13 |
| `INSTANCE_ID` | **after Part 3**: replace `<INSTANCE_ID>` in 4.3 and 4.4 |
| `PUBLIC_IP` | **after Part 3**: replace `<PUBLIC_IP>` in 3.3, Part 5 and Part 13 |

---

# Part 1: The GitHub repository

Already done:

- The repository is [`my-mahmud/sales_pilot`](https://github.com/my-mahmud/sales_pilot), **private**. `main` and `dev` are pushed.
- `biplobcoder1` is the only owner and the only member of the `my-mahmud` organization.
- In the project folder, `origin` points to it. The old remotes are kept as `codex-mine` and `biplobcoder1`.

Still to do:

1. **Upgrade the organization to GitHub Team** (paid per user): organization `my-mahmud` → **Settings → Billing and plans**. GitHub refuses to lock a branch in a private repository on the Free plan.
2. **After the lock in Part 8 is on**, invite developers: organization → **People → Invite member**, role **Member**, never Owner. Then repository → **Settings → Collaborators and teams** → give them **Write**, not Maintain or Admin. An owner or repository admin can switch the rules off.
3. Each developer runs:

   ```bash
   git clone https://github.com/my-mahmud/sales_pilot.git
   cd sales_pilot && git checkout dev
   ```

> **Until the lock is on, do not give anyone Write access.** Today only `biplobcoder1` can push or merge, because nobody else has access. On the Free plan, anyone with Write could push straight to `main`.

**If you do not want to pay for Team:** give developers **Read** only. They work in forks and open pull requests into `dev`, and only `biplobcoder1` has Write. Private forks are off now: turn them on in organization **Settings → Member privileges → Allow forking of private repositories**, then in repository **Settings → General → Allow forking**. For CI to run on those pull requests, also enable **Settings → Actions → General → Run workflows from fork pull requests**, without write tokens or secrets. Skip the branch protection in Part 8. `biplobcoder1` could then still push to `main` directly, and `source-branch` would show a failure but not block a merge.

---

# Part 2: AWS account and storage

## 2.1 Account safety

1. Sign in as root once: **Security credentials** → turn on **MFA**. Do not create root access keys.
2. **IAM Identity Center** or **IAM → Users**: create an admin user for daily work, with MFA. Use it from here on.
3. **Billing → Budgets → Create budget** → monthly, $60, with an email alert.
4. Choose **US West (Oregon) `us-west-2`** at the top right and stay in it. Secrets, ECR, the server and both buckets must all be there.

## 2.2 Private bucket for backups and releases

**S3 → Create bucket**
- Name: `sales-pilot-bucket`
- **Block all public access: ON**
- **Bucket Versioning: Enable**
- Encryption: SSE-S3 (the default)

Then bucket → **Management → Create lifecycle rule**, once per row:

| Rule name | Prefix | Action |
|---|---|---|
| `frequent` | `db/frequent/` | Expire current versions after **14** days |
| `predeploy` | `db/predeploy/` | Expire current versions after **30** days |
| `daily` | `db/daily/` | Expire current versions after **90** days |
| `releases` | `releases/` | Expire current versions after **180** days |
| `old-versions` | whole bucket | Permanently delete noncurrent versions after **14** days; delete incomplete multipart uploads after 2 days |

## 2.3 Bucket for uploaded files

Company logos must be public. Lead and company attachments stay private.

**S3 → Create bucket**
- Name: `sales-pilot-media-bucket`
- Block public access: keep the two **ACL** options ticked and untick the two **bucket policy** options
- **Bucket Versioning: Enable**

Bucket → **Permissions → Bucket policy**:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Sid": "PublicReadLogosOnly",
    "Effect": "Allow",
    "Principal": "*",
    "Action": "s3:GetObject",
    "Resource": "arn:aws:s3:::sales-pilot-media-bucket/logos/*"
  }]
}
```

## 2.4 Image repositories

**ECR → Private repositories → Create**, twice: `salespilot-api` and `salespilot-web`.

In each one: **Lifecycle policy → Create rule** → image status *Any*, *Image count more than* **20**, action *Expire*.

---

# Part 3: The EC2 server

## 3.1 Role for the server

**IAM → Policies → Create policy → JSON**, named `salespilot-server`:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Sid": "Settings", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
      "Resource": "arn:aws:secretsmanager:us-west-2:078434747640:secret:salespilot/prod/env-??????" },
    { "Sid": "BackupsNoDelete", "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": "arn:aws:s3:::sales-pilot-bucket/db/*" },
    { "Sid": "Releases", "Effect": "Allow", "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::sales-pilot-bucket/releases/*" },
    { "Sid": "Media", "Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::sales-pilot-media-bucket/*" },
    { "Sid": "List", "Effect": "Allow", "Action": "s3:ListBucket",
      "Resource": ["arn:aws:s3:::sales-pilot-bucket", "arn:aws:s3:::sales-pilot-media-bucket"] },
    { "Sid": "Metrics", "Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
      "Condition": { "StringEquals": { "cloudwatch:namespace": "SalesPilot" } } }
  ]
}
```

The `-??????` matches the six random characters AWS adds to every secret ARN. Keep it as written.

The server has no delete permission on the backup bucket, and versioning keeps overwritten files for 14 days. A hacked server therefore cannot erase your backups.

**IAM → Roles → Create role** → AWS service → **EC2** → attach:
- `salespilot-server`
- `AmazonSSMManagedInstanceCore`
- `AmazonEC2ContainerRegistryReadOnly`

Name it `salespilot-server-role`.

## 3.2 Launch the server

**EC2 → Launch instance**

| Setting | Value |
|---|---|
| Name | `salespilot` |
| AMI | **Ubuntu Server 24.04 LTS**, 64-bit **x86** |
| Type | `t3.medium` (4 GB). Do not go smaller: seven containers run here |
| Key pair | Create or choose one, and keep the `.pem` file safe. Never put it in the project or GitHub |
| Network | Default VPC, a public subnet, auto-assign public IP **Enable** |
| Security group | New, `salespilot-sg`: allow **HTTP 80** and **HTTPS 443** from anywhere, and **SSH 22 from My IP only** (never `0.0.0.0/0`) |
| Root disk | 30 GB gp3, encrypted |
| Second disk (**Add new volume**) | 30 GB gp3, encrypted, device `/dev/sdf`, **Delete on termination: No** |
| Advanced → IAM instance profile | `salespilot-server-role` |
| Advanced → Termination protection | Enable |
| Advanced → Metadata version | V2 only (token required) |
| Advanced → **Metadata response hop limit** | **2** (with 1, containers may fail to reach S3) |

Then **EC2 → Elastic IPs → Allocate → Associate** with this instance. Associating it changes the server's public IP, so an open SSH session drops: connect again with the Elastic IP.

If SSH times out later, your own IP has probably changed: security group → **Edit inbound rules** → SSH → **My IP**.

## 3.3 Prepare the server (SSH terminal)

Run everything here **on the server**, one block at a time, in order. If a block shows an error, stop there.

**1. Connect and become root.** From your computer:

```bash
ssh -i <KEY_FILE>.pem ubuntu@<PUBLIC_IP>
```

Then, on the server. The prompt must end with `#`:

```bash
sudo -i
```

**2. Read the server's own details.** Write down the instance ID and public IP:

```bash
T=$(curl -sX PUT http://169.254.169.254/latest/api/token -H "X-aws-ec2-metadata-token-ttl-seconds: 300")
M() { curl -s -H "X-aws-ec2-metadata-token: $T" "http://169.254.169.254/latest/meta-data/$1"; echo; }
M instance-id                        # INSTANCE_ID
M public-ipv4                        # PUBLIC_IP (must be the Elastic IP)
M placement/region                   # must be us-west-2
M iam/security-credentials/          # must be salespilot-server-role
grep PRETTY_NAME /etc/os-release     # must be Ubuntu 24.04
uname -m                             # must be x86_64
```

If the role shows `404`: EC2 → select the instance → **Actions → Security → Modify IAM role** → `salespilot-server-role`.

**3. Find the data disk.**

```bash
lsblk -o NAME,SIZE,TYPE,FSTYPE,MOUNTPOINT
```

You should see two entries of type `disk` (ignore the `loop` lines):
- The **system disk** has partitions under it, and one is mounted on `/`. **Never touch this one.**
- The **data disk** has nothing under it and no mount point. It is usually `nvme1n1`.

Both can be 30 GB, so do not choose by size. If there is only one disk: EC2 → **Volumes → Create volume** (30 GB gp3, encrypted, the **same availability zone** as the server) → **Attach volume** as `/dev/sdf`, then run `lsblk` again.

**4. Format and mount it.** Change the first line if your data disk has another name:

```bash
DEV=/dev/nvme1n1
lsblk "$DEV"                         # check again: no partitions, no mount point
blkid -p "$DEV"                      # a blank disk prints nothing
```

- `blkid` printed **nothing**: the disk is blank. Format it with the next block.
- It printed `TYPE="ext4"`: it already holds data from an earlier setup. **Skip the next block.**
- **Anything else: stop.** It is the wrong disk.

```bash
mkfs.ext4 -L salespilot "$DEV"
```

Mount it:

```bash
mkdir -p /data /etc/salespilot /opt/salespilot/releases
grep -q ' /data ' /etc/fstab || echo "UUID=$(blkid -s UUID -o value "$DEV") /data ext4 defaults,nofail 0 2" >> /etc/fstab
systemctl daemon-reload
mount /data
df -h /data                          # must show about 30G on /data
```

Make Docker wait for that disk. Without this, Postgres could start on an empty folder after a reboot:

```bash
mkdir -p /etc/systemd/system/docker.service.d
printf '[Unit]\nRequiresMountsFor=/data\n' > /etc/systemd/system/docker.service.d/data.conf
systemctl daemon-reload
```

**5. Add swap:**

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
grep -q '^/swapfile ' /etc/fstab || echo "/swapfile none swap sw 0 0" >> /etc/fstab
free -h                              # Swap must show 2.0Gi
```

**6. Install Docker:**

```bash
apt-get update
apt-get install -y ca-certificates curl unzip jq unattended-upgrades
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu noble stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin
systemctl enable --now docker
```

If it says it could not get a lock, the server is installing its own updates. Wait two minutes and run the block again.

**7. Install the AWS CLI:**

```bash
curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscli.zip
unzip -qo /tmp/awscli.zip -d /tmp && /tmp/aws/install --update
```

Do **not** run `aws configure`. The server uses its role, so no AWS keys belong on it.

**8. Save the server settings:**

```bash
cat > /etc/salespilot/server.env <<'EOF'
AWS_REGION=us-west-2
ECR_REGISTRY=078434747640.dkr.ecr.us-west-2.amazonaws.com
OPS_BUCKET=sales-pilot-bucket
SECRET_ID=salespilot/prod/env
EOF
```

**9. Check everything:**

```bash
docker compose version
aws sts get-caller-identity --query Arn --output text    # must contain salespilot-server-role
aws s3 ls s3://sales-pilot-bucket                        # no error (empty is fine)
snap services amazon-ssm-agent                           # must say active
```

You connect with SSH, but **GitHub deploys through SSM**, so the last line matters. If the agent is missing or inactive:

```bash
snap install amazon-ssm-agent --classic
snap start --enable amazon-ssm-agent
```

If you attached the role after launching the server, also run `snap restart amazon-ssm-agent`. Then open AWS console → **Systems Manager → Fleet Manager**: the server must be listed as **Online** within a few minutes. If it is not, deploys cannot work.

**10. Reboot and check that it comes back.** This closes your SSH session:

```bash
reboot
```

Wait a minute, connect again, run `sudo -i`, then:

```bash
df -h /data && free -h && systemctl is-active docker     # /data mounted, 2.0Gi swap, active
```

---

# Part 4: Let GitHub deploy without stored keys

GitHub gets temporary AWS credentials for each run, and only for the `main` branch. There is nothing to leak, and code on another branch cannot deploy.

## 4.1 Identity provider

**IAM → Identity providers → Add provider** (skip it if it already exists)
- Type: **OpenID Connect**
- URL: `https://token.actions.githubusercontent.com`
- Audience: `sts.amazonaws.com`

## 4.2 Your exact subject

GitHub includes numeric IDs in the subject for this repository, so subjects copied from older guides fail. Yours is:

```
repo:my-mahmud@362774836/sales_pilot@1476896040:ref:refs/heads/main
```

If the repository is ever deleted and created again, the IDs change. Get the new one with:

```bash
gh api repos/my-mahmud/sales_pilot/actions/oidc/customization/sub --jq '.sub_claim_prefix + ":ref:refs/heads/main"'
```

## 4.3 Deploy role

**IAM → Roles → Create role → Custom trust policy**:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": { "Federated": "arn:aws:iam::078434747640:oidc-provider/token.actions.githubusercontent.com" },
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:my-mahmud@362774836/sales_pilot@1476896040:ref:refs/heads/main"
      }
    }
  }]
}
```

Never use `*` in the subject: it would let other branches deploy.

Name it `salespilot-github-deploy`. Then add an **inline policy**:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*" },
    { "Effect": "Allow",
      "Action": ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:CompleteLayerUpload",
                 "ecr:GetDownloadUrlForLayer", "ecr:InitiateLayerUpload", "ecr:PutImage", "ecr:UploadLayerPart"],
      "Resource": ["arn:aws:ecr:us-west-2:078434747640:repository/salespilot-api",
                   "arn:aws:ecr:us-west-2:078434747640:repository/salespilot-web"] },
    { "Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::sales-pilot-bucket/releases/*" },
    { "Effect": "Allow", "Action": "ssm:SendCommand",
      "Resource": ["arn:aws:ssm:us-west-2::document/AWS-RunShellScript",
                   "arn:aws:ec2:us-west-2:078434747640:instance/<INSTANCE_ID>"] },
    { "Effect": "Allow", "Action": "ssm:GetCommandInvocation", "Resource": "*" }
  ]
}
```

Its ARN must be `arn:aws:iam::078434747640:role/salespilot-github-deploy`.

## 4.4 GitHub variables

Repository → **Settings → Secrets and variables → Actions → Variables** tab. These are variables, not secrets.

| Variable | Value |
|---|---|
| `AWS_REGION` | `us-west-2` |
| `AWS_DEPLOY_ROLE_ARN` | `arn:aws:iam::078434747640:role/salespilot-github-deploy` |
| `EC2_INSTANCE_ID` | `<INSTANCE_ID>` |
| `OPS_BUCKET` | `sales-pilot-bucket` |
| `DOMAIN` | `sales.mkmahmud.dev`, without `https://` |

Delete the old secrets if they exist: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `EC2_SSH_KEY`, `EC2_HOST`, `EC2_USER`, `BACKEND_PRIVATE_IP`. Then delete that old access key in IAM too.

---

# Part 5: Your domain

At your DNS provider, add:

| Type | Name | Value | TTL |
|---|---|---|---|
| A | `sales` (in the `mkmahmud.dev` zone) | `<PUBLIC_IP>` | 300 |

- Do not add an AAAA record.
- On Cloudflare, set the record to **DNS only** (grey cloud).

Check that it returns your IP: `nslookup sales.mkmahmud.dev`. Do not continue until it does. Caddy obtains the HTTPS certificate on the first deploy and renews it by itself.

---

# Part 6: Secrets in AWS Secrets Manager

All settings live in **one secret**, `salespilot/prod/env`, as JSON. Nothing secret is stored in git or GitHub. On every deploy the server reads the secret with its role, checks it, and writes `/opt/salespilot/.env.production`, readable by root only.

1. Generate the values in AWS **CloudShell** or Git Bash:

   ```bash
   echo "POSTGRES_PASSWORD=$(openssl rand -hex 32)"
   echo "JWT_SECRET_KEY=$(openssl rand -hex 48)"
   echo "CREDENTIALS_ENCRYPTION_KEY=$(openssl rand -base64 32 | tr '+/' '-_')"
   echo "EMAIL_WEBHOOK_SIGNING_SECRET=$(openssl rand -hex 32)"
   ```

   **Save these in your password manager.** A database backup is not fully usable without `CREDENTIALS_ENCRYPTION_KEY`, because mailbox and AI credentials are encrypted with it.

2. Copy [`deploy/production.secrets.example.json`](../deploy/production.secrets.example.json) to a place **outside the project** and replace **every** `CHANGE_ME`.

   | Key | Value |
   |---|---|
   | `DOMAIN` | `sales.mkmahmud.dev`, without `https://` |
   | `ACME_EMAIL` | Your email, for HTTPS certificate notices |
   | `CORS_ORIGINS`, `FRONTEND_URL`, `API_BASE_URL` | `https://sales.mkmahmud.dev`, no slash at the end |
   | `S3_BUCKET_NAME` / `S3_REGION` | `sales-pilot-media-bucket` / `us-west-2` |
   | `SMTP_*` | Account emails: verification, password reset, invitations |
   | `OUTREACH_SMTP_*` | Campaign emails. Use a different sender from `SMTP_*` |
   | AI keys | At least the key for `AI_DEFAULT_PROVIDER` |
   | `STRIPE_*` | Start with test keys |

   Leave optional values as `""`; they are skipped and the app uses its default. Do not add `DATABASE_URL` or `REDIS_URL`: they are set automatically.

3. **Secrets Manager → Store a new secret**
   - Type: **Other type of secret**
   - **Plaintext** tab: delete what is there and paste the filled JSON
   - Encryption key: `aws/secretsmanager`
   - Name: exactly `salespilot/prod/env`
   - Automatic rotation: **off**. Rotating these values by themselves would break the database login or log everyone out

4. Check it from the server as root (this does not print the values):

   ```bash
   aws secretsmanager get-secret-value --secret-id salespilot/prod/env --region us-west-2 \
     --query SecretString --output text | jq 'keys | length'
   ```

**To change a setting later:** Secrets Manager → the secret → **Retrieve secret value → Edit**. Then GitHub → **Actions → Deploy to AWS → Run workflow**. Nothing changes on the site until you deploy.

**Rules.** Every deploy checks these. If one fails, it stops with a clear message and leaves the running site alone.
- Values must be simple text without a single quote, backslash or line break. `$`, `#`, spaces and double quotes are fine.
- `POSTGRES_PASSWORD` must be hex, as generated above. Do not change it after the first deploy without also running `ALTER USER salespilot PASSWORD '...'` in Postgres.

---

# Part 7: The project files

These files are already in the project.

| File | Purpose |
|---|---|
| `.github/workflows/ci.yml` | Web build, API tests, migrations, and starting the real images |
| `.github/workflows/pr-policy.yml` | Only `dev` may be merged into `main` |
| `.github/workflows/deploy.yml` | Automatic deploy. Replaces the old SSH workflow |
| `apps/api/Dockerfile`, `.dockerignore`, `constraints.txt` | API image with locked package versions |
| `apps/web/Dockerfile`, root `.dockerignore` | Small web image that does not run as root |
| `docker-compose.prod.yml`, `deploy/Caddyfile` | The production stack and HTTPS |
| `deploy/deploy.sh` | Runs on the server: back up, migrate, switch, check, roll back if unhealthy |
| `deploy/render-env.sh` | Turns the Secrets Manager JSON into settings, with checks |
| `deploy/backup-db.sh`, `deploy/restore-db.sh`, `deploy/systemd/*` | Backups every 30 minutes, and restore |
| `deploy/production.secrets.example.json` | Template for the secret |
| `.gitattributes` | Keeps Linux line endings on scripts |

They are committed and pushed to the `dev` branch. `main` still has the older code until the first release in Part 9.

A push to `dev` runs nothing. **CI** runs when a pull request `dev` → `main` is open, and again on each push to `dev` while it stays open. Once Part 8 is done, a failing check blocks the merge.

**Adding or upgrading a Python package:** change `pyproject.toml`, install it in your venv, run the tests, then update its line in `apps/api/constraints.txt`. Images use exactly those versions.

---

# Part 8: Lock the branches

Do this after upgrading to Team (Part 1). Run this once in Git Bash, logged in as `biplobcoder1` (`gh auth status`):

```bash
gh api -X PUT repos/my-mahmud/sales_pilot/branches/main/protection --input - <<'EOF'
{
  "required_status_checks": { "strict": false, "contexts": ["source-branch", "web", "api", "docker"] },
  "enforce_admins": true,
  "required_pull_request_reviews": { "required_approving_review_count": 0 },
  "restrictions": { "users": ["biplobcoder1"], "teams": [], "apps": [] },
  "allow_force_pushes": false,
  "allow_deletions": false
}
EOF
```

`Upgrade to GitHub Pro or make this repository public` means the Team upgrade is not active yet. Do not make the repository public.

Then check the result, or set it by hand instead. By hand, GitHub lists a check only after it has run once: open the pull request `dev` → `main` first, **but do not merge it**.

Repository → **Settings → Branches → Add classic branch protection rule**, or edit the rule the command created.

**Rule for `main`**

| Option | Set to |
|---|---|
| Branch name pattern | `main` |
| Require a pull request before merging | ON |
| → Require approvals | OFF. You cannot approve your own PR, and only you can merge anyway |
| Require status checks to pass | ON: `source-branch`, `web`, `api`, `docker` |
| → Require branches to be up to date | OFF |
| **Do not allow bypassing the above settings** | **ON** |
| **Restrict who can push to matching branches** | **ON: add only `biplobcoder1`** |
| Allow force pushes / Allow deletions | OFF |

Pushing and merging are the same permission on GitHub, so this means only `biplobcoder1` can merge. Because a pull request is also required, even `biplobcoder1` cannot push directly.

**Rule for `dev`**: pattern `dev`, with force pushes and deletions OFF.

**Settings → General → Pull Requests**: allow **merge commits** only. Turn off squash and rebase, because they make `dev` and `main` drift apart. Turn off "Automatically delete head branches".

**Test the lock** from a developer account:

| Try | Expected |
|---|---|
| `git push origin main` | Rejected: protected branch |
| Merge a PR into `main` | Merge button unavailable |
| PR from `feature/x` to `main` | `source-branch` check fails |

---

# Part 9: First deploy

1. As `biplobcoder1`, open the pull request `dev` → `main`. Wait for four green checks.
2. Click **Merge pull request**.
3. Watch **Actions → Deploy to AWS**. The first run is the slowest, because every image is built and pulled for the first time.
4. Open `https://sales.mkmahmud.dev`.

The database starts empty and the migrations create every table and the billing plans. Register your first account through the website.

On the server (SSH, then `sudo -i`):

```bash
docker ps                                       # 7 containers
curl -s https://sales.mkmahmud.dev/api/v1/health/ready    # "status":"ready"
systemctl list-timers salespilot-backup.timer
```

---

# Part 10: Prove the backups work

A backup you have never restored is not a backup. On the server as root:

```bash
systemctl start salespilot-backup.service
journalctl -u salespilot-backup -n 5 --no-pager           # "Backup OK"
/opt/salespilot/current/deploy/restore-db.sh list
/opt/salespilot/current/deploy/restore-db.sh test latest  # "Restore test PASSED"
```

The test restores into a scratch database and drops it, so it is safe on the live server. **Repeat it every month.**

| Backup | When | Kept |
|---|---|---|
| `db/frequent/` | Every 30 minutes | 14 days |
| `db/daily/` | First backup each day (UTC) | 90 days |
| `db/predeploy/` | Before every deploy | 30 days |

## Alerts

**SNS → Topics → Create** (Standard), `salespilot-alerts` → **Create subscription** → Email → **click the link in the email you receive**.

**CloudWatch → Alarms → Create alarm**, three times, each sending to that topic:

| Alarm | Metric | Condition | Missing data |
|---|---|---|---|
| Backup stopped | `SalesPilot` / `BackupSuccess`, Sum, 1 hour | Lower than 1 | **Treat as bad** |
| Disk filling | `SalesPilot` / `DataDiskUsedPercent`, Maximum, 1 hour | Greater than 80 | Default |
| Server failing | `AWS/EC2` / `StatusCheckFailed` for your instance, Maximum, 1 minute | 1 or more, 5 of 5 datapoints | Default |

The first two metrics appear only after the first backup. "Treat as bad" matters most: if backups silently stop, you get an email. Add a free uptime monitor on `https://sales.mkmahmud.dev/api/v1/health/ready` as well.

---

# Part 11: Connect outside services

| Service | What to set |
|---|---|
| **Email** | SMTP values in the secret. Use port **587**; AWS blocks port 25 by default. Add SPF, DKIM and DMARC records for the sending domain |
| **Stripe webhook** | `https://sales.mkmahmud.dev/api/v1/webhooks/billing/stripe` with events `checkout.session.completed`, `customer.subscription.updated`, `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`. Put its `whsec_...` in `STRIPE_WEBHOOK_SECRET` |
| **Stripe prices** | Follow `docs/aws-deployment.md` section 13.1. Without the price IDs, a paid checkout does not upgrade the customer |
| **Google Calendar** | Redirect URI in Google Cloud must match exactly: `https://sales.mkmahmud.dev/api/v1/integrations/google-calendar/callback` |
| **AI** | API key matching `AI_DEFAULT_PROVIDER` |

To run the Stripe price script from section 13.1 on this server, open Python in the API container:

```bash
docker exec -it "$(docker ps -qf label=com.docker.compose.service=api)" python
```

After any change, edit the secret and run the deploy workflow.

---

# Part 12: Daily work

**Developer**

```bash
git checkout dev && git pull
git checkout -b feature/my-task
# work, commit
git push -u origin feature/my-task      # open a PR into dev
```

**biplobcoder1, to release:** open a PR `dev` → `main`, review it, merge it. The deploy is automatic.

**Urgent fix:** branch from `dev`, PR into `dev`, then `dev` → `main`. There is no shortcut around `dev`.

**Migration rule:** rolling back returns the code, not the database, so a migration must also work with the previous version. Add columns first; remove old ones in a later release.

---

# Part 13: Running it

**Roll back:** Actions → **Deploy to AWS → Run workflow** → branch `main` → enter the first 12 characters of an earlier deployed commit. ECR keeps the last 20 images.

**Common commands** (as root on the server):

```bash
cat /opt/salespilot/current-tag                              # running version
docker ps
docker logs --tail 100 -f salespilot-api-1                   # or -worker-1, -beat-1, -web-1, -caddy-1
docker exec -it salespilot-postgres psql -U salespilot salespilot
df -h / /data && free -h
```

**Use a database tool from your computer.** Keep this SSH tunnel open in a terminal:

```bash
ssh -i <KEY_FILE>.pem -N -L 15432:127.0.0.1:5432 ubuntu@<PUBLIC_IP>
```

Connect to `localhost:15432`, user and database `salespilot`.

**Change the domain:** update DNS, the GitHub variable `DOMAIN`, and every URL in the secret. Then run the deploy **without** a tag, because the address is built into the web image. Update Stripe and Google too.

**Monthly:** restore test, `apt-get update && apt-get upgrade -y` plus a reboot at a quiet hour, check the AWS bill.

## Disaster recovery

| Problem | Do this | Data lost |
|---|---|---|
| Bad release | Roll back (above) | None |
| Data deleted or damaged | `restore-db.sh list`, then `restore-db.sh restore <KEY>`. The current data is kept in a second database | Since that backup |
| Server broken, data disk fine | Stop it and detach the data disk. Launch a new server in the **same availability zone**, attach the old disk, do 3.3 (in step 4, **skip the format block**). Move the Elastic IP. Update `EC2_INSTANCE_ID` **and** the instance ID in the 4.3 policy. Run the deploy | None |
| Data disk lost | Same, with a new disk. Deploy, then `restore-db.sh restore latest` **using a backup from before the failure**: pick its key from `list`, because `latest` is the new empty database | Up to 30 minutes |

Practise the server replacement once before you have real customers.

---

# Part 14: Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Deploy job is **skipped** | Someone other than `biplobcoder1` merged or re-ran it. That is intended |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The subject is wrong. Repeat 4.2 and compare it with the trust policy, character by character |
| `InvalidInstanceId` | Server stopped, wrong `EC2_INSTANCE_ID`, or role without `AmazonSSMManagedInstanceCore` |
| `AccessDenied` on `SendCommand` | Instance ID in the 4.3 policy is old |
| `/data is not mounted` | `mount /data`, then check `/etc/fstab` |
| `Missing settings` or `Still CHANGE_ME` | Complete the secret (Part 6) and run the deploy again |
| `AccessDenied` on `GetSecretValue` | The policy in 3.1 has a wrong region or account, or lost `-??????` |
| `ResourceNotFoundException` for the secret | Its name is not exactly `salespilot/prod/env`, or it is in another region |
| `SECRET_ID: unbound variable` | `/etc/salespilot/server.env` is missing that line (3.3) |
| `bad interpreter: ^M` | `.gitattributes` is missing. Add it, run `git add --renormalize .`, commit |
| No HTTPS certificate | DNS does not point to the Elastic IP, port 80 is closed, or Cloudflare is not grey. See `docker logs salespilot-caddy-1` |
| Browser calls `localhost:8000` | `DOMAIN` was empty at build time. Fix the variable and deploy again |
| Upload fails with a credentials error | Metadata hop limit is 1. Set it to 2: EC2 → Actions → Instance settings → Modify instance metadata options |
| Emails or campaigns do not run | `docker logs salespilot-worker-1` and `salespilot-beat-1` |
| Opens and clicks are not tracked | `API_BASE_URL` must be `https://sales.mkmahmud.dev` |
| PR waits for a check forever | A job was renamed. Match the names in the branch rule |

---

# Final checklist

- [ ] Repository is in an organization on Team; `biplobcoder1` is the only owner
- [ ] A developer account **cannot** push to or merge into `main` (tested)
- [ ] A PR from a branch other than `dev` fails `source-branch` (tested)
- [ ] Merging `dev` → `main` deployed automatically
- [ ] `https://sales.mkmahmud.dev` works and the certificate is valid
- [ ] Registering, email verification and login work
- [ ] A logo upload shows up; an attachment downloads
- [ ] Backups appear in S3 every 30 minutes
- [ ] `restore-db.sh test latest` passed
- [ ] The SNS email is confirmed and all three alarms exist
- [ ] Secrets are in Secrets Manager, with a copy of the Part 6 keys in the password manager
- [ ] Port 22 is open to your IP only, and there are no AWS keys in GitHub or on the server
- [ ] Stripe test payment upgrades the account, then live keys are set
- [ ] Server reboot tested: the site comes back by itself
