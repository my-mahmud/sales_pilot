# SalesPilot

**An AI sales assistant that finds the right words, sends the emails, follows up, reads the replies, and books the meeting — so your sales team can stop doing it by hand.**

SalesPilot is a full multi-tenant SaaS product: sign up, invite your team, upload your leads, and let it run cold-email campaigns for you end to end. Built with FastAPI + Next.js 15, with real AI (LangGraph agents), real email sending and tracking, real calendar booking, and real Stripe billing.

---

## The problem it solves

A sales development rep (SDR) spends most of the day on repetitive work:

1. Research a company to find something personal to say.
2. Write a cold email that doesn't sound like a template.
3. Send it, then remember to follow up 3 days later, then again after 7.
4. Watch the inbox for a reply, figure out if it was interested or a "no".
5. If interested, trade 4 emails just to agree on a meeting time.

That's hours per day, per rep, and it doesn't scale. SalesPilot automates all five steps and leaves the human in charge of the strategy — and, if you want, of approving every email before it goes out.

---

## How it works

```
   Upload leads          AI researches           AI writes a
   (CSV or manual)  ──►  the company       ──►   personalized  ──►  Human approves
                         (site + web)            email               (optional)
                                                                          │
                                                                          ▼
   Meeting booked   ◄──  AI reads the      ◄──  Reply lands    ◄──   Email is sent
   on your calendar      reply & decides        in the inbox         on a schedule
                         what it means                               (send windows,
                                                                      warm-up limits)
```

**Step by step:**

1. **Bring your leads.** Import a CSV, add them manually, or group them into companies. Every lead is scoped to your organization — no other tenant can ever see it.
2. **Build a campaign.** A campaign is a *sequence*: step 1 today, step 2 in 3 days, step 3 in 7 days. You choose the tone, the goal, and the sending window (e.g. "weekdays only, 9am–5pm in the lead's timezone").
3. **The AI does the homework.** Before writing, an agent researches the company — website, public info — and pulls out an angle worth mentioning.
4. **The AI writes the email.** Using your prompt templates and the research, it drafts a personalized message. Cost per generation is tracked per organization.
5. **You approve — or you don't.** Campaigns run in one of two modes:
   - **Reviewed** — every draft waits in a queue for a human to approve. Safest way to start.
   - **Autonomous** — research → write → send with nobody in the loop.
6. **It sends and tracks.** Delivery, opens, clicks, bounces, and spam complaints all land as events. Unsubscribes and suppression lists are respected automatically.
7. **It reads replies.** An inbound pipeline (IMAP polling or provider webhook) matches replies back to the original email, then classifies them: *interested*, *not interested*, *out of office*, *unsubscribe*. Anything positive pauses the follow-up sequence so the prospect never gets a robotic "just bumping this" after saying yes.
8. **It books the meeting.** Connect Google Calendar, and SalesPilot offers real free slots on a public booking page, then writes the confirmed meeting into your calendar and sends reminders.
9. **You watch the numbers.** Dashboard and reports show sent, opened, replied, meetings booked — per campaign, per sender, over time.

---

## What's inside

| Area | What you get |
|---|---|
| **Accounts & teams** | Registration, email verification, login with rotating refresh cookies, password reset, invitations, and roles (`owner`, `admin`, `member`) with custom roles supported |
| **Multi-tenancy** | Every record belongs to an organization; every query is organization-scoped. One database, hard boundaries |
| **CRM** | Leads, companies, notes, activity timeline, CSV import/export, lead status tracking, suppression lists |
| **AI** | Provider-agnostic — Anthropic, OpenAI, Groq, Google, or a local Ollama model. Per-organization model settings, versioned prompt templates, configurable agents, and per-token cost tracking |
| **Campaigns** | Multi-step sequences, send windows, enrollment rules, retry policies, exactly-once step execution, live campaign monitoring |
| **Email** | Your own sender (SMTP or ESP), open/click tracking, delivery webhooks, unsubscribe handling, scheduled sending |
| **Inbox** | Inbound reply capture, thread matching, AI reply classification, automated sequence pausing |
| **Meetings** | Google Calendar OAuth, availability planning, a public booking page, reminders |
| **Analytics** | Dashboard metrics, scheduled report delivery, per-campaign funnels |
| **Billing** | Stripe subscriptions, plans, entitlements, usage counters, invoices, payment methods, dunning |
| **Notifications** | In-app notifications and real-time AI job status over WebSocket |

---

## Tech stack

**Backend** — Python 3.12, FastAPI, SQLAlchemy 2 (async), PostgreSQL 16, Alembic migrations, Redis, Celery (workers + beat scheduler), LangChain/LangGraph, Stripe, structlog.

**Frontend** — Next.js 15 (App Router), React 19, TypeScript in strict mode, TanStack Query for server state, Zustand for small client state, Zod for validation.

**Infrastructure** — Docker Compose (web, api, worker, beat, postgres, redis), S3-compatible file storage, deployable to AWS.

---

## Quick start

You need Docker. Nothing else.

```bash
git clone <this-repo>
cd sales_pilot

cp apps/api/.env.example apps/api/.env   # the api/worker/beat containers read this
cp .env.example .env                     # root-level defaults

# then set JWT_SECRET_KEY in apps/api/.env to a long random string

docker compose up --build
```

`docker compose up` also loads `docker-compose.override.yml`, which runs everything in dev mode: your source is mounted into the containers, the API and Celery restart when you save a `.py` file, the web app hot-reloads, and pending migrations run when the API starts. Rebuild (`docker compose up -d --build -V`) only after changing dependencies. For the production-style images, use `docker compose -f docker-compose.yml up --build`.

Then open:

- **App** — http://localhost:3000
- **API docs** — http://localhost:8000/docs
- **Health check** — http://localhost:8000/api/v1/health/live

Register an account, and you're in. AI features need an API key from at least one provider (Anthropic, OpenAI, Groq, Google, or a local Ollama) — add it in **Settings → AI**. Sending needs a mailbox connected in **Settings → Email sender**.

### Running without Docker

```bash
# API
cd apps/api
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000

# Worker + scheduler (separate terminals)
celery -A app.workers.celery_app worker --loglevel=info -Q ai,research,email,sending,metrics,inbox,meetings,campaigns,analytics,billing,verification,enrichment,crm,celery
celery -A app.workers.celery_app beat --loglevel=info

# Web
npm install
npm run dev:web
```

Full instructions — database reset, seeding, the whole auth flow — are in the [local development guide](docs/local-development.md).

---

## Repository layout

```
apps/web/       Next.js app. Organized by feature (leads, campaigns, inbox…),
                not by file type — each feature owns its components, hooks,
                API calls and types
apps/api/       FastAPI service
  app/api/v1/   HTTP routes — thin, no business logic
  app/services/ Business logic, grouped by domain (ai, campaigns, email,
                communication, billing, calendar…)
  app/repositories/  Database access
  app/models/   SQLAlchemy models + ERD documentation
  app/workers/  Celery tasks and the beat schedule
  alembic/      Database migrations
docker/         Deployment assets
docs/           Architecture, deployment, and lifecycle documentation
scripts/        Developer automation
```

---

## How the code is organized

The rules that keep this codebase from turning into a pile:

- **Routes stay thin.** An endpoint validates input, calls one service, returns a response. Logic lives in services.
- **One consistent API envelope.** Every response is `{ success, data, message, errors, meta }` under `/api/v1`.
- **Providers are swappable.** There is exactly *one* file that imports each vendor SDK — `llm_client.py` for AI, `sender_client.py` for email, `payment_provider.py` for Stripe. Everything else talks to a small interface, so swapping a vendor touches one file.
- **The tenant boundary is never crossed.** Every query takes an organization scope. No exceptions.
- **Background work is idempotent.** A campaign step is claimed under a row lock before any work starts, so a redelivered message does nothing instead of sending a duplicate email.
- **Status never moves backwards.** Email state lives in an append-only event table; the cached status is a projection, and terminal states are sticky.
- **Strict typing.** TypeScript strict with no `any`; Pydantic on the API, Zod on the web.
- **Nothing sensitive is logged.** No credentials, JWTs, or raw refresh tokens.
- **Schema changes ship with an Alembic migration.** Always.

---

## Documentation

| Doc | What's in it |
|---|---|
| [Architecture](docs/architecture.md) | Layering, boundaries, and the tenancy model |
| [Local development](docs/local-development.md) | Docker and non-Docker setup, database reset, full auth flow |
| [Email lifecycle](docs/email-lifecycle.md) | How an email travels out and back, and what each status really means |
| [Billing architecture](docs/billing-architecture.md) | Plans, entitlements, usage, and Stripe webhooks |
| [Deployment](docs/deployment.md) · [AWS](docs/aws-ec2-deployment.md) | Getting it to production |
| [Roadmap](docs/roadmap.md) | Phased delivery plan and acceptance criteria |
| [Contributing](docs/contributing.md) | Conventions for pull requests |

---

## Status

Actively built. Identity, tenancy, CRM, AI orchestration, campaign execution, email sending and tracking, inbound replies, meeting booking, analytics, and billing are implemented. See the [roadmap](docs/roadmap.md) for what each phase covered and what's next.
