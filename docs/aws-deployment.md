# Deploying SalesPilot to AWS — `sales.codexmine.com` (VPC, Free Tier + GitHub Actions CI/CD)

> **Superseded by [aws-ec2-deployment.md](aws-ec2-deployment.md)**, which is what `.github/workflows/deploy.yml` now
> deploys. Kept for section 13.1 (Stripe) and the old two-server design.

This is a start-to-finish guide to put SalesPilot live on AWS at `https://sales.codexmine.com`
inside a purpose-built VPC: a public subnet running the Next.js frontend, a private subnet
running the API/worker/beat/Redis, a private database, and S3 for uploaded files. Written for
someone new to AWS — every step is spelled out, including exactly how each service talks to
the others.

> **This is not a pure Free Tier deployment.** A real public/private network split needs
> outbound internet access from the private subnet (LLM API calls, SMTP, Google OAuth, ECR
> pulls), and AWS has no free way to provide that — see §1 for the honest cost breakdown
> (roughly **$40-50/month** beyond what Free Tier covers, mostly the NAT Gateway). If you want
> a genuinely $0 deployment instead, use the single-instance design in this guide's previous
> revision — ask and it can be restored — but it can't offer real network-tier isolation. This
> guide is the tradeoff you chose: better architecture, real ongoing cost.

---

## 0. What you're building

SalesPilot is 5 processes + 2 datastores: `web` (Next.js), `api` (FastAPI), `worker` (Celery),
`beat` (Celery scheduler), `redis` (queue/cache), and Postgres. `worker`/`beat` are not
optional — they run every AI job, scheduled email send, campaign step, and metrics rollup.
File uploads (organization/company logos, lead/company attachments) go to S3 — see §0.1.

**Architecture:**

```
                                     Route 53 (public zone: codexmine.com)
                                     sales.codexmine.com → web instance EIP
                                                │
                                                ▼
   ┌───────────────────────────── VPC 10.0.0.0/16 ─────────────────────────────────────┐
   │                                                                                     │
   │  ┌─────────── Public subnet 10.0.1.0/24 ───────────┐                               │
   │  │                                                   │                              │
   │  │   ┌─────────────────────┐    ┌──────────────────┐│                              │
   │  │   │ EC2 salespilot-web  │    │ NAT Gateway       ││                              │
   │  │   │ (Elastic IP)        │    │ salespilot-nat-gw ││                              │
   │  │   │  nginx :80/:443 TLS │    │ (managed, its own ││                              │
   │  │   │  → web (Next.js)    │    │  Elastic IP)      ││                              │
   │  │   │  → backend (proxy)  │    │                   ││                              │
   │  │   └──────────┬──────────┘    └────────▲──────────┘│                              │
   │  └──────────────┼─────────────────────────┼──────────┘                              │
   │                 │ private VPC route        │ 0.0.0.0/0 (private subnet's route)     │
   │                 ▼                          │                                        │
   │  ┌─────────── Private subnet 10.0.2.0/24 ───┼────────┐   ┌ Private subnet 10.0.3.0/24┐│
   │  │                                          │        │   │ (empty — RDS subnet group ││
   │  │   ┌──────────────────────────────────────┘        │   │  needs a 2nd AZ)          ││
   │  │   │ EC2 salespilot-backend (no public IP)          │   └───────────────────────────┘│
   │  │   │  api :8000 ← nginx (from web instance)         │                                │
   │  │   │  worker, beat, redis (internal only)            │                                │
   │  │   └───────────────┬─────────────────────────────────┘                                │
   │  │                   │ :5432                                                            │
   │  │                   ▼                                                                  │
   │  │      RDS salespilot-db (db.t3.micro, private, no public access)                       │
   │  └─────────────────────────────────────────────────────────────────────────────────────┘
   │                                                                                          │
   └──────────────────────────────────────────────────────────────────────────────────────────┘
                 │
                 ▼
   S3 bucket (logos public via bucket policy; attachments private, presigned URLs)

   GitHub Actions (push to main)
        │
        ├─ build+push Docker images ──▶ Amazon ECR (salespilot-api, salespilot-web)
        └─ SSH into web instance ──▶ deploy web tier, then SSH-hop to backend
                                       instance (private) ──▶ deploy backend tier
                                       + run `alembic upgrade head`
```

### 0.1 Why this shape

- **Public/private split**: only the `web` instance (nginx + Next.js) is reachable from the
  internet. The API, Celery workers, Redis, and the database are unreachable from outside the
  VPC even if someone finds their IPs — the security groups don't allow it.
- **NAT Gateway for outbound internet**: the private subnet still needs it (the backend calls
  LLM provider APIs, sends SMTP mail, exchanges Google OAuth tokens, and pulls its own Docker
  image from ECR). A managed NAT Gateway costs ~$33+/month with no free tier at all — a
  hand-rolled NAT instance (a small EC2 doing iptables MASQUERADE) is cheaper, but is also the
  most common point of quiet failure in a DIY VPC (source/destination-check, iptables
  persistence, AMI assumptions) — see Phase 4 for why this guide defaults to the managed
  version.
- **Private Route 53 hosted zone, not a hardcoded IP**: nginx on the web instance proxies API
  requests to `backend.salespilot.internal` (Phase 5), not a raw IP. If the backend instance
  is ever replaced, you update one DNS record instead of editing and redeploying nginx config.
- **S3 for uploads**: `apps/api/app/services/storage_service.py` now supports an S3 backend
  (this guide assumes that code is in place — see the module's docstring). Logos are public
  (branding images, low sensitivity) via a bucket-policy scoped to a `logos/` prefix;
  lead/company attachments stay private and are served through short-lived presigned URLs
  generated fresh on every read. This also removes the old single-point-of-failure of uploads
  living only on one EC2 instance's disk.
- **ECS/Fargate was considered and rejected**: it has no free tier at all — every task bills
  per vCPU-hour from minute one, and this stack needs 4+ always-on tasks. Free Tier EC2 hours
  are the only way to keep most of this deployment inexpensive.

---

## 1. Cost reality check (read this before you start)

| Resource | Count | Free Tier covers | Realistic cost beyond Free Tier |
|---|---|---|---|
| EC2 `t3.micro`/`t2.micro` | 2 (`web`, `backend`) | 750 **account-wide** hours/month for 12 months — shared across ALL micro instances, not 750 each | 2 instances × ~730 hrs/month = ~1,460 hrs; ~710 hrs billed at ~$0.0104/hr ≈ **$7.4/month** |
| NAT Gateway | 1 (`salespilot-nat-gw`) | **No free tier at all, any size** | ~$0.045/hr (~**$32.85/month** just for it existing) **+** ~$0.045/GB processed — this is the single biggest line item in this design |
| EBS (root volumes) | 2 × 30 GB | 30 GB/month total for 12 months | ~30 GB over the limit × ~$0.08/GB-month (gp3) ≈ **$2.40/month** |
| Elastic IP | 2 (`web`, NAT Gateway's) | Free while attached to a *running* instance/NAT Gateway | $0 as long as both stay attached & in-use — **billed hourly the instant either is released/unattached** |
| RDS PostgreSQL | `db.t3.micro`/`db.t4g.micro`, 20 GB, single-AZ | 750 hrs + 20 GB for 12 months | ~$12-15/month after 12 months |
| S3 | uploads + logos | 5 GB storage, 20k GET, 2k PUT/month (Always Free) | Pennies for a Phase-1 app's upload volume |
| ECR | Docker image storage | 500 MB-month for 12 months | ~$0.10/GB-month beyond that — a few cents |
| Route 53 public zone | `codexmine.com` (already exists) | Not free — you already pay ~$0.50/mo | Unchanged, not new spend |
| Route 53 private zone | `salespilot.internal` (new, Phase 5) | Not free | **+$0.50/month** |
| Data transfer out | Low-traffic MVP | 100 GB/month (Always Free) | Pay-as-you-go past 100 GB |
| Let's Encrypt (TLS) | via certbot | Free forever | $0 |

**Bottom line: expect roughly $40-50/month beyond whatever Free Tier offsets, and the NAT
Gateway alone is most of it** (~$33/month baseline, running whether or not `backend` is making
any calls, plus metered per-GB on top). That's real money for a Phase-1 app — if this starts to
sting, the cheaper alternative is a hand-rolled NAT instance (~$3-8/month depending on Free
Tier hours remaining) instead of the managed NAT Gateway; see the note at the end of Phase 4
for why this guide defaults to the gateway anyway.

Two account-safety steps to do right now, before touching anything else:

1. AWS Console → search **Budgets** → **Create budget** → a **Monthly cost budget** of e.g.
   $30 with an alert at 80% — since this design isn't free, a zero-spend budget will fire
   immediately and isn't useful here; set a realistic threshold instead.
2. AWS Console → your account name (top right) → **Security credentials** → enable **MFA** on
   the root account, and avoid using the root login for anything after this guide's IAM step.

---

## 2. Prerequisites

  - AWS account with `codexmine.com` already in Route 53 (confirm at Route 53 → Hosted zones).
- A GitHub repo (this one) with admin access, to add Actions secrets.
- Pick one AWS region and use it for every step below. Examples here use `us-east-1` —
  substitute consistently if you pick another; don't mix regions (cross-region traffic between
  EC2/RDS/S3/ECR adds latency and cost, and some steps below assume everything is co-located).
- Basic comfort with SSH — you'll SSH into the `web` instance, and from there hop to the
  `backend` instance (it has no direct internet-facing IP).

---

## 3. Phase 1 — IAM setup (don't deploy as root)

1. IAM → **Users** → **Create user** → name `salespilot-deployer` → **Access key – Programmatic
   access** only. Attach an inline policy scoped to just the two ECR repos you'll create in
   Phase 9 (least privilege — this user can only push/pull Docker images):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "ECRAuth",
         "Effect": "Allow",
         "Action": "ecr:GetAuthorizationToken",
         "Resource": "*"
       },
       {
         "Sid": "ECRPushPull",
         "Effect": "Allow",
         "Action": [
           "ecr:BatchCheckLayerAvailability",
           "ecr:GetDownloadUrlForLayer",
           "ecr:BatchGetImage",
           "ecr:PutImage",
           "ecr:InitiateLayerUpload",
           "ecr:UploadLayerPart",
           "ecr:CompleteLayerUpload"
         ],
         "Resource": [
           "arn:aws:ecr:us-east-1:ACCOUNT_ID:repository/salespilot-api",
           "arn:aws:ecr:us-east-1:ACCOUNT_ID:repository/salespilot-web"
         ]
       }
     ]
   }
   ```

   Replace `ACCOUNT_ID` with your 12-digit account ID (top right of console) and `us-east-1`
   with your region. Save the generated **Access Key ID**/**Secret Access Key** — you paste
   these into GitHub Actions secrets in Phase 13; you can't view the secret again after this
   screen.

2. IAM → **Roles** → **Create role** → trusted entity **AWS service → EC2** → attach managed
   policy **`AmazonEC2ContainerRegistryReadOnly`** → name it **`salespilot-web-role`**. Attach
   this to the `web` EC2 instance in Phase 8 — lets it pull its own image from ECR with no
   stored credentials.

3. IAM → **Roles** → **Create role** → trusted entity **AWS service → EC2** → attach
   **`AmazonEC2ContainerRegistryReadOnly`** again, plus this inline policy for S3 access
   (replace `salespilot-media` with the bucket name you'll create in Phase 6):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "MediaBucketObjects",
         "Effect": "Allow",
         "Action": ["s3:PutObject", "s3:GetObject", "s3:DeleteObject"],
         "Resource": "arn:aws:s3:::salespilot-media/*"
       },
       {
         "Sid": "MediaBucketList",
         "Effect": "Allow",
         "Action": "s3:ListBucket",
         "Resource": "arn:aws:s3:::salespilot-media"
       }
     ]
   }
   ```

   Name this role **`salespilot-backend-role`**. `s3:ListBucket` is needed because replacing a
   logo (which may have a different file extension than the one it's replacing) requires
   listing existing keys under a prefix before deleting them — see
   `StorageService._delete_keys_with_prefix` in `storage_service.py`.

---

## 4. Phase 2 — VPC and subnets

VPC Console → **Your VPCs** → **Create VPC** → **VPC only** (not "VPC and more" — that wizard
creates its own NAT Gateway with a subnet layout that won't match the manual plan below; you'll
create the NAT Gateway yourself against these exact subnets in Phase 4):

1. Name: `salespilot-vpc`, IPv4 CIDR: `10.0.0.0/16`. Create.
2. **Subnets** → **Create subnet**, in `salespilot-vpc`, create three:

   | Name | AZ | CIDR | Purpose |
   |---|---|---|---|
   | `salespilot-public-1a` | e.g. `us-east-1a` | `10.0.1.0/24` | `web` instance + the NAT Gateway |
   | `salespilot-private-1a` | same AZ as above | `10.0.2.0/24` | `backend` instance + RDS |
   | `salespilot-private-1b` | a **different** AZ, e.g. `us-east-1b` | `10.0.3.0/24` | empty — RDS requires a subnet group spanning 2 AZs even for a single-AZ database |

3. **Internet Gateway**: VPC Console → **Internet gateways** → **Create internet gateway** →
   name `salespilot-igw` → create → **Actions → Attach to VPC** → select `salespilot-vpc`.
4. **Route tables** → **Create route table**:
   - `salespilot-public-rt`, VPC `salespilot-vpc`. After creating: **Edit routes** → add
     `0.0.0.0/0` → target **Internet Gateway** → `salespilot-igw`. **Subnet associations** →
     associate `salespilot-public-1a`.
   - `salespilot-private-rt`, VPC `salespilot-vpc`. Leave routes as just `local` for now — the
     `0.0.0.0/0` → NAT Gateway route gets added in Phase 4, after the NAT Gateway exists.
     **Subnet associations** → associate both `salespilot-private-1a` and
     `salespilot-private-1b`.
5. **Subnet auto-assign public IP**: `salespilot-public-1a` → **Actions → Edit subnet settings**
   → enable **Auto-assign public IPv4 address**. Leave it disabled (default) for both private
   subnets — that's what makes them actually private.

---

## 5. Phase 3 — Security groups

EC2 Console → **Security groups** → **Create security group**, all in `salespilot-vpc`:

**`salespilot-web-sg`**

| Direction | Type | Port | Source/Destination |
|---|---|---|---|
| Inbound | SSH | 22 | **My IP** (see the CI/CD note in §16 — you'll widen this before first running GitHub Actions) |
| Inbound | HTTP | 80 | `0.0.0.0/0` and `::/0` |
| Inbound | HTTPS | 443 | `0.0.0.0/0` and `::/0` |
| Outbound | All traffic | all | `0.0.0.0/0` (default) |

> Skip a `salespilot-nat-sg` — Phase 4 uses a managed NAT Gateway, which has no security group
> of its own (traffic through it is controlled entirely by the route tables and the security
> groups on `web`/`backend`, not on the gateway itself).

**`salespilot-backend-sg`**

| Direction | Type | Port | Source/Destination |
|---|---|---|---|
| Inbound | Custom TCP | 8000 | `salespilot-web-sg` (select the security group itself, not an IP — this is how nginx reaches the API) |
| Inbound | SSH | 22 | `salespilot-web-sg` (the bastion hop — GitHub Actions and you both SSH to `web` first, then to `backend` from there) |
| Outbound | All traffic | all | `0.0.0.0/0` (default — egress actually flows via the NAT Gateway, per the private route table) |

**`salespilot-db-sg`**

| Direction | Type | Port | Source/Destination |
|---|---|---|---|
| Inbound | PostgreSQL | 5432 | `salespilot-backend-sg` |
| Outbound | — | — | default |

---

## 6. Phase 4 — NAT for the private subnet's outbound internet

**Use a managed NAT Gateway.** A hand-rolled NAT instance (iptables MASQUERADE on a plain EC2
box) is cheaper but has more ways to silently fail — wrong AMI networking assumptions,
source/destination-check left on, iptables rules not persisting across reboot — and isn't
worth the fragility once you've hit that once. A NAT Gateway costs more (§1) but is a managed
AWS service: you point a route at it and it works.

1. VPC Console → **NAT gateways** → **Create NAT gateway**.
2. Name: `salespilot-nat-gw`. Subnet: **`salespilot-public-1a`** (a NAT Gateway always lives in
   a *public* subnet — that's what gives it internet access to relay through).
3. Connectivity type: **Public**.
4. Elastic IP allocation: **Allocate Elastic IP** (or pick one you already allocated).
5. Create. It takes a minute or two to become **Available**.
6. VPC Console → **Route tables** → `salespilot-private-rt` → **Edit routes** → add
   `0.0.0.0/0` → target **NAT Gateway** → select `salespilot-nat-gw`. If a stale route to the
   old NAT instance is still there from an earlier attempt, delete that row first — a route
   table can only have one `0.0.0.0/0` route.
7. Confirm both private subnets are still associated with `salespilot-private-rt` (**Subnet
   associations** tab) — `salespilot-private-1a` (where `backend` will live) and
   `salespilot-private-1b`.

**Clean up the abandoned NAT instance**, if you launched one: EC2 Console → select
`salespilot-nat` → **Instance state → Terminate**. Then **Elastic IPs** → find the one that was
associated with it → **Actions → Release Elastic IP address** (an unattached Elastic IP bills
hourly even doing nothing — this is the single easiest way to rack up a surprise charge after
switching approaches like this). If you also created `salespilot-nat-sg`, you can leave it
unattached (security groups cost nothing) or delete it for tidiness.

You won't be able to fully verify outbound connectivity works until the `backend` instance
exists (Phase 8) — come back and test with `curl -I https://api.anthropic.com` from `backend`
once it's launched.

> If you'd rather revisit the cheaper NAT-instance route later (once the rest of the
> deployment is working and you understand the moving parts better), the previous revision of
> this guide had the full iptables/systemd setup — ask and it can be added back as an
> alternative alongside this section.

---

## 7. Phase 5 — DNS: public record + private hosted zone

**Public record** (browser → `web` instance):

1. Route 53 Console → **Hosted zones** → `codexmine.com` → **Create record**.
2. Record name: `sales`, type `A`, value: the `web` instance's Elastic IP (from Phase 8 —
   come back to this after launching it, or note the placeholder for now).
3. TTL 300, routing policy Simple. Save.

**Private hosted zone** (nginx on `web` → API on `backend`, entirely inside the VPC):

1. Route 53 Console → **Hosted zones** → **Create hosted zone**.
2. Domain name: `salespilot.internal` (doesn't need to be a real/purchasable domain — it's
   only resolvable from inside your VPC).
3. Type: **Private hosted zone**. VPC: select `salespilot-vpc` in your region.
4. Create. Then **Create record**: name `backend`, type `A`, value: the `backend` instance's
   private IP (from Phase 8 — come back after launching it). This is what `docker/nginx.conf`
   proxies to (`backend.salespilot.internal:8000`) — already committed in this repo, no
   editing needed once this DNS record exists.

---

## 8. Phase 6 — S3 bucket for uploads

1. S3 Console → **Create bucket**. Name it something globally unique, e.g.
   `sales-codexmine-media` (S3 bucket names are global across all AWS accounts — add a random
   suffix if that's taken). Region: same as everything else.
2. **Block Public Access settings**: uncheck **only** "Block public access to buckets and
   objects granted through *new* public bucket or access point policies" and "Block public and
   cross-account access to buckets and objects through *any* public bucket or access point
   policies" — leave the ACL-related two checked (this bucket never uses ACLs, only the bucket
   policy below, scoped to one prefix).
3. Create the bucket, then **Permissions → Bucket policy** → paste (replace the bucket name):

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "PublicReadLogos",
         "Effect": "Allow",
         "Principal": "*",
         "Action": "s3:GetObject",
         "Resource": "arn:aws:s3:::sales-codexmine-media/logos/*"
       }
     ]
   }
   ```

   This makes **only** objects under the `logos/` prefix public — lead/company attachments
   (everything outside that prefix) stay private and are only reachable via a presigned URL
   the API generates on demand (`build_media_url()` in `storage_service.py`).
4. Nothing else to configure — no static website hosting, no CORS needed for plain `<img>`
   tags or download links (the two ways this app surfaces media URLs). If a future feature
   fetches these via JS `fetch()`/XHR instead, add a CORS rule allowing `GET` from
   `https://sales.codexmine.com` at that point.

You'll set `S3_BUCKET_NAME` and `S3_REGION` in the backend's `.env.production` in Phase 11.

---

## 9. Phase 7 — RDS PostgreSQL (private subnets)

1. RDS Console → **Create database** → **Standard create** → Engine **PostgreSQL** (version
   16.x, matching `postgres:16-alpine` used locally).
2. Templates → **Free tier**.
3. Settings: DB instance identifier `salespilot-db`, master username `salespilot_admin`,
   generate a strong password and save it now.
4. Connectivity:
   - VPC: `salespilot-vpc`.
   - **DB subnet group** → **Create new DB subnet group** → select both
     `salespilot-private-1a` and `salespilot-private-1b`.
   - Public access: **No**.
   - VPC security group: **Choose existing** → `salespilot-db-sg`.
5. Additional configuration: initial database name `ai_sales_agent`, backup retention 7 days.
   Leave Multi-AZ off (not free-tier eligible).
6. Create. Note the **Endpoint** once available (e.g.
   `salespilot-db.xxxxxxxxx.us-east-1.rds.amazonaws.com`) for `DATABASE_URL` in Phase 11.

---

## 10. Phase 8 — Launch the `web` and `backend` EC2 instances

### `web` (public subnet)

1. EC2 Console → **Launch instance** → name `salespilot-web`.
2. AMI: Amazon Linux 2023. Type: `t3.micro`/`t2.micro`. Key pair: `salespilot-key`.
3. Network: VPC `salespilot-vpc`, subnet `salespilot-public-1a`, auto-assign public IP
   **enable**, security group `salespilot-web-sg`.
4. Storage: 30 GB gp3.
5. **Advanced details → IAM instance profile** → `salespilot-web-role`.
6. Launch. **Elastic IPs** → allocate → associate with `salespilot-web`. Go back to Phase 5
   and finish the public Route 53 `A` record now that you have this IP.

### `backend` (private subnet)

1. EC2 Console → **Launch instance** → name `salespilot-backend`.
2. AMI: Amazon Linux 2023. Type: `t3.micro`/`t2.micro`. Key pair: `salespilot-key` (same one).
3. Network: VPC `salespilot-vpc`, subnet `salespilot-private-1a`, auto-assign public IP
   **disable** (default for this subnet), security group `salespilot-backend-sg`.
4. Storage: 30 GB gp3.
5. **Advanced details → IAM instance profile** → `salespilot-backend-role`.
6. Launch. Note its **Private IPv4 address** (EC2 Console → instance → Details) — go back to
   Phase 5 and create the `backend.salespilot.internal` record now that you have it.

### Prepare both instances

You reach `backend` only by first SSHing into `web`, then from there to `backend`'s private
IP. Copy your key onto `web` once so it can make that second hop (both later manually and from
the GitHub Actions deploy script):

```bash
scp -i salespilot-key.pem salespilot-key.pem ec2-user@<WEB_ELASTIC_IP>:~/.ssh/salespilot-key.pem
ssh -i salespilot-key.pem ec2-user@<WEB_ELASTIC_IP> "chmod 400 ~/.ssh/salespilot-key.pem"
```

Run this setup on **both** `web` and `backend` (SSH into `web` directly; SSH into `backend` by
hopping through `web`: `ssh -i ~/.ssh/salespilot-key.pem ec2-user@<BACKEND_PRIVATE_IP>` from
inside a `web` session):

```bash
sudo dnf update -y
sudo dnf install -y docker git
sudo systemctl enable --now docker
sudo usermod -aG docker ec2-user
exit   # log out and back in so the group membership takes effect
```

```bash
mkdir -p ~/.docker/cli-plugins
curl -SL https://github.com/docker/compose/releases/latest/download/docker-compose-linux-x86_64 \
  -o ~/.docker/cli-plugins/docker-compose
chmod +x ~/.docker/cli-plugins/docker-compose
docker compose version
```

Add swap (both are still only 1 GB RAM):

```bash
sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile swap swap defaults 0 0' | sudo tee -a /etc/fstab
free -h
```

Now verify the NAT setup from Phase 4 actually works — from **`backend`** (not `web`, which
has its own direct internet route):

```bash
curl -I https://api.anthropic.com   # or any external host — just confirm it doesn't hang/time out
```

If this hangs, recheck: the NAT Gateway shows **Available** (not still Pending/Failed), the
private route table's `0.0.0.0/0` route target actually points at `salespilot-nat-gw` (not a
leftover NAT-instance route), and `salespilot-backend-sg`'s outbound rule allows all traffic.

Clone the repo onto **both** instances (each runs its own half of the stack):

```bash
git clone https://github.com/<your-username>/<your-repo>.git ~/salespilot
```

---

## 11. Phase 9 — Amazon ECR

1. ECR Console → **Create repository** (repeat for both): `salespilot-api`, `salespilot-web`.
   Leave "Scan on push" enabled.
2. Note the registry URL (`ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com`) — needed for both
   manual deploys and GitHub Actions secrets.

---

## 12. Phase 10 — The compose files and nginx config

Already committed in this repo:

- [`docker-compose.web.yml`](../docker-compose.web.yml) — runs on `web`: `nginx` (TLS
  termination) + `web` (Next.js), pulling prebuilt images from ECR.
- [`docker-compose.backend.yml`](../docker-compose.backend.yml) — runs on `backend`: `api`,
  `worker`, `beat`, `redis`.
- [`docker/nginx.conf`](../docker/nginx.conf) — proxies `sales.codexmine.com/` to `web` and
  `/api/` to `backend.salespilot.internal:8000` (WebSocket-upgrade-aware, so the live AI job
  status stream at `/api/v1/ws/ai-jobs/{id}` works). No `/media/` route — uploads are served
  directly from S3.

Both files are versioned and reviewed in PRs rather than hand-edited on a server, so what's
deployed always matches what's in `main`.

---

## 13. Phase 11 — Application secrets (backend only)

Only `backend` needs application secrets — `web` has none (its one env var,
`NEXT_PUBLIC_API_URL`, is baked into the Docker image at build time by GitHub Actions, not set
at runtime — see `apps/web/Dockerfile`).

```bash
# on backend
cd ~/salespilot
cp docker/.env.backend.example .env.production
nano .env.production
chmod 600 .env.production
```

Fill in real values — at minimum `DATABASE_URL` (RDS endpoint from Phase 7), `JWT_SECRET_KEY`
(`openssl rand -base64 48`), `S3_BUCKET_NAME`/`S3_REGION` (Phase 6), SMTP credentials, and
whichever LLM provider key(s) you use. Full list and comments are in
[`docker/.env.backend.example`](../docker/.env.backend.example). Never commit this file — it's
already covered by this repo's `.gitignore` `.env.*` pattern, but double-check with
`git status` before any `git add` on the server regardless.

### 13.1 Stripe billing

Billing (plans, checkout, the customer portal, dunning) runs through Stripe. The infrastructure
above needs no changes for it: the API reaches Stripe through the NAT, and Stripe reaches the
API through nginx's existing `/api/` route. You need four things on the Stripe side.

1. **API keys.** Stripe Dashboard → **Developers → API keys**. Put the secret key in
   `STRIPE_SECRET_KEY` and the publishable key in `STRIPE_PUBLISHABLE_KEY`. Start with the
   `sk_test_…` / `pk_test_…` keys, and switch to live keys only after the go-live checklist
   (§16) passes in test mode.

2. **Products and prices.** The billing migration seeds four plans (`free`, `pro`, `team`,
   `business`), and their `stripe_price_id_monthly` / `stripe_price_id_annual` columns start
   empty. Create one Product per paid plan in Stripe, with a monthly and an annual recurring
   Price (annual = 10× monthly, which matches the seeded `price_annual`). Then save the Price
   IDs on the plans:

   ```bash
   # on backend, after `alembic upgrade head` (Phase 12)
   docker compose -f docker-compose.backend.yml exec -T api python - <<'EOF'
   import asyncio
   from sqlalchemy import text
   from app.database.session import engine

   PRICES = {  # slug: (monthly price_..., annual price_...)
       "pro":      ("price_xxx", "price_xxx"),
       "team":     ("price_xxx", "price_xxx"),
       "business": ("price_xxx", "price_xxx"),
   }

   async def main():
       async with engine.begin() as conn:
           for slug, (m, a) in PRICES.items():
               await conn.execute(text(
                   "UPDATE plans SET stripe_price_id_monthly=:m, stripe_price_id_annual=:a "
                   "WHERE slug=:s"), {"m": m, "a": a, "s": slug})

   asyncio.run(main())
   EOF
   ```

   Or run the same `UPDATE` with `psql` against RDS from the backend instance. Test-mode and
   live-mode Price IDs are different, so repeat this step when you switch to live keys.
   Webhooks are matched to plans by Price ID, so a missing ID means a paid checkout never
   upgrades the organization.

3. **Webhook endpoint.** Stripe Dashboard → **Developers → Webhooks → Add endpoint**:
   - URL: `https://sales.codexmine.com/api/v1/webhooks/billing/stripe`
   - Events: `checkout.session.completed`, `customer.subscription.updated`,
     `customer.subscription.deleted`, `invoice.paid`, `invoice.payment_failed`

   Copy the endpoint's signing secret (`whsec_…`) into `STRIPE_WEBHOOK_SECRET`. The API
   rejects every event with a 401 if this value is missing or wrong. Test mode and live mode
   each have their own endpoint and their own secret.

4. **Customer portal.** Stripe Dashboard → **Settings → Billing → Customer portal**: turn it
   on and allow plan switching and cancellation. Set `BILLING_PORTAL_RETURN_URL` to
   `https://sales.codexmine.com/settings/billing`.

Make sure `worker` and `beat` are running. Usage rollup, webhook retries and dunning are
Celery tasks on the `billing` queue, so an API-only deployment takes payments but never
processes their follow-up work.

---

## 14. Phase 12 — First deploy (manual, so you can verify each step)

### Backend first

```bash
# on backend
cd ~/salespilot
aws ecr get-login-password --region us-east-1 \
  | docker login --username AWS --password-stdin <ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com

export ECR_REGISTRY=<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com
export IMAGE_TAG=bootstrap
docker build -f apps/api/Dockerfile -t $ECR_REGISTRY/salespilot-api:$IMAGE_TAG apps/api
docker push $ECR_REGISTRY/salespilot-api:$IMAGE_TAG

docker compose -f docker-compose.backend.yml up -d
docker compose -f docker-compose.backend.yml exec -T api alembic upgrade head
docker compose -f docker-compose.backend.yml logs --tail=50 api worker

curl http://localhost:8000/api/v1/health/live
# expect: {"success": true, ...}
```

From `web`, confirm it can reach `backend` over the private hosted zone before moving on:

```bash
# on web
curl http://backend.salespilot.internal:8000/api/v1/health/live
```

If this fails: recheck the private hosted zone's VPC association (Phase 5), the `A` record's
IP, and `salespilot-backend-sg`'s inbound rule for port 8000 from `salespilot-web-sg`.

### Web tier + TLS

```bash
# on web
cd ~/salespilot
export ECR_REGISTRY=<ACCOUNT_ID>.dkr.ecr.us-east-1.amazonaws.com
export IMAGE_TAG=bootstrap
docker build -f apps/web/Dockerfile \
  --build-arg NEXT_PUBLIC_API_URL=https://sales.codexmine.com/api/v1 \
  -t $ECR_REGISTRY/salespilot-web:$IMAGE_TAG .
docker push $ECR_REGISTRY/salespilot-web:$IMAGE_TAG

docker compose -f docker-compose.web.yml up -d web   # nginx not started yet — needs a cert first
```

Get the TLS certificate (Let's Encrypt via certbot). Start nginx in a minimal HTTP-only mode
first, so certbot's webroot challenge has somewhere to answer from:

```bash
mkdir -p ~/certbot-www ~/letsencrypt
docker run --rm -p 80:80 -v ~/certbot-www:/var/www/certbot \
  -v $(pwd)/docker/nginx-bootstrap.conf:/etc/nginx/conf.d/default.conf:ro \
  --name nginx-bootstrap -d nginx:1.27-alpine

docker run --rm \
  -v ~/letsencrypt:/etc/letsencrypt \
  -v ~/certbot-www:/var/www/certbot \
  certbot/certbot certonly --webroot -w /var/www/certbot \
  -d sales.codexmine.com \
  --email mahmudulmk.dev2@gmail.com --agree-tos --no-eff-email --non-interactive

docker stop nginx-bootstrap
docker compose -f docker-compose.web.yml up -d
```

Verify:

```bash
curl -I https://sales.codexmine.com
curl https://sales.codexmine.com/api/v1/health/live
```

### Certificate auto-renewal

```bash
crontab -e
```

Add:

```
0 3 * * * docker run --rm -v /home/ec2-user/letsencrypt:/etc/letsencrypt -v /home/ec2-user/certbot-www:/var/www/certbot certbot/certbot renew --webroot -w /var/www/certbot --quiet && docker exec $(docker ps -qf "name=nginx") nginx -s reload
```

---

## 15. Phase 13 — GitHub Actions CI/CD

From here on, every push to `main` builds fresh images, pushes them to ECR, deploys `web`, and
hops through it to deploy `backend` — see
[`.github/workflows/deploy.yml`](../.github/workflows/deploy.yml).

### Add repository secrets

GitHub repo → **Settings → Secrets and variables → Actions**:

**Secrets:**

| Name | Value |
|---|---|
| `AWS_ACCESS_KEY_ID` | from `salespilot-deployer` (Phase 1) |
| `AWS_SECRET_ACCESS_KEY` | from the same IAM user |
| `AWS_ACCOUNT_ID` | your 12-digit account ID |
| `EC2_HOST` | the `web` instance's Elastic IP |
| `EC2_USER` | `ec2-user` |
| `EC2_SSH_KEY` | full contents of `salespilot-key.pem` |
| `BACKEND_PRIVATE_IP` | the `backend` instance's private IP (same value as the Route 53 private-zone record) |

**Variables:**

| Name | Value |
|---|---|
| `AWS_REGION` | `us-east-1` (or whatever you chose) |

### What the workflow does

`build-and-push`: builds both images (the `web` build passes `NEXT_PUBLIC_API_URL` as a
`--build-arg`, since Next.js needs it baked in, not set at runtime), tags with the short git
SHA and `latest`, pushes both.

`deploy`: SSHes into `web` only — `git pull`, ECR login via the `salespilot-web-role` instance
role, pull+restart `docker-compose.web.yml`, prune old images. Then, **from that same SSH
session**, it hops via `ssh -i ~/.ssh/salespilot-key.pem` to `backend`'s private IP and repeats
the process there with `docker-compose.backend.yml`, finishing with
`alembic upgrade head`. GitHub Actions never connects to `backend` directly — it can't, since
that instance has no public IP.

---

## 16. Go-live checklist

- [ ] Before the first Actions run: widen `salespilot-web-sg`'s SSH rule from **My IP** to
      `0.0.0.0/0` — GitHub-hosted runners don't have fixed IPs, so a "My IP"-only rule blocks
      CI. Key-pair auth still protects the box.
- [ ] `https://sales.codexmine.com` loads over HTTPS with a valid padlock.
- [ ] `https://sales.codexmine.com/api/v1/health/live` returns `{"success": true, ...}`.
- [ ] Register a new account; confirm the verification email arrives.
- [ ] Log in, refresh, confirm the session persists (cookies with `SECURE_COOKIES=true`).
- [ ] Trigger one AI job and confirm the live progress stream updates (exercises the WebSocket
      path through nginx → `backend.salespilot.internal`, and confirms `worker` is consuming
      the queue).
- [ ] Upload a logo — confirm it renders from an `https://<bucket>.s3...amazonaws.com/logos/...`
      URL (public, permanent).
- [ ] Upload a lead/company attachment — confirm the download link works and is a presigned
      `https://<bucket>.s3...` URL with an `X-Amz-Signature` query param (private, temporary).
- [ ] `docker compose -f docker-compose.backend.yml logs beat` (on `backend`) shows the
      scheduler tick.
- [ ] Stripe (test mode): upgrade to a paid plan with card `4242 4242 4242 4242`. The org's
      plan changes, and the Stripe Dashboard shows the webhook deliveries as `200`.
- [ ] Stripe: open the billing portal, cancel, and confirm you return to
      `/settings/billing` and the cancellation shows up in the app.
- [ ] Only then: switch to live keys, live Price IDs and the live webhook secret (§13.1),
      then restart `api`, `worker` and `beat`.

---

## 17. Ongoing operations

**Deploying:** merge to `main`. Nothing else to do.

**Watching costs:** Billing Console → **Bills**, monthly — this design has real recurring
cost (§1), so don't skip this the way you could with a $0 design.

**Backups:** RDS automated backups (7-day retention) cover the database. S3 already durably
stores uploads (11 nines, multi-AZ by default) — no separate backup step needed there, unlike
the old local-disk design.

**Logs:**

```bash
# on web
docker compose -f docker-compose.web.yml logs -f nginx web
# on backend
docker compose -f docker-compose.backend.yml logs -f api worker beat
```

**Rotating a secret:** edit `~/salespilot/.env.production` on `backend`, then
`docker compose -f docker-compose.backend.yml up -d --force-recreate api worker beat`.

---

## 18. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `backend` has no internet access (`curl` hangs) | NAT Gateway isn't in **Available** state yet, the private route table's `0.0.0.0/0` route isn't pointing at `salespilot-nat-gw` (check for a stale route to an old NAT instance), or `salespilot-backend-sg`'s outbound rule was narrowed from the default "all traffic". |
| `web`'s nginx can't reach the API | `backend.salespilot.internal` DNS record missing/wrong, the private hosted zone isn't associated with `salespilot-vpc`, or `salespilot-backend-sg` doesn't allow port 8000 from `salespilot-web-sg`. |
| RDS creation fails / can't pick free tier | The DB subnet group needs subnets in ≥2 AZs — confirm `salespilot-private-1b` exists in a different AZ than `salespilot-private-1a`. |
| GitHub Actions SSH step fails at the `web` hop | `EC2_HOST`/`EC2_SSH_KEY` secrets wrong, or `salespilot-web-sg` port 22 is still "My IP"-restricted (see the go-live checklist). |
| GitHub Actions fails specifically at the `backend` hop | `BACKEND_PRIVATE_IP` secret wrong/stale (instance was replaced), or `~/.ssh/salespilot-key.pem` isn't present/correct on `web` (redo the `scp` from Phase 8). |
| Logo uploads 403 | S3 bucket policy prefix doesn't match `S3_PUBLIC_PREFIX` in `.env.production`, or Block Public Access is still fully enabled on the bucket. |
| Attachment download link expired/403 | Expected after `S3_PRESIGNED_URL_EXPIRE_SECONDS` (default 1 hour) — the frontend should re-fetch the attachment list to get a fresh URL, not cache the old one. |
| WebSocket (live AI job status) doesn't connect | Confirm `docker/nginx.conf`'s `/api/` location still has the `Upgrade`/`Connection` headers — don't strip them if you ever hand-edit this file. |

---

## 19. Future improvements

- **Multiple `backend`/`web` instances behind a real load balancer**, once the NAT/EC2 cost of
  this design is already being paid and traffic justifies horizontal scaling.
- **RDS Multi-AZ** for automatic failover once uptime matters more than the extra cost.
- **A VPC Gateway endpoint for S3** (genuinely free, unlike the NAT Gateway) routes `backend`'s
  S3 traffic directly instead of through the NAT Gateway — since the NAT Gateway bills per GB
  processed, this is worth doing fairly early once upload/download volume grows, not just a
  someday optimization. Interface endpoints for ECR exist too but cost ~$0.01/hr each per AZ,
  so weigh that against how much image-pull traffic is actually flowing through the NAT Gateway
  before adding them.
- **CloudFront** in front of `web`'s nginx for CDN caching of Next.js static assets — skipped
  here because caching in front of cookie-authenticated dynamic routes is an easy way to leak
  one user's page to another if misconfigured; worth doing carefully later, not on day one.
- **AWS Systems Manager Session Manager** instead of SSH entirely, removing the need for the
  `salespilot-web-sg`/`salespilot-backend-sg` port-22 rules altogether.
