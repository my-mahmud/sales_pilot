# Global Pass Standards (apply to every phase)

A phase **passes** only when every gate below is green **and** the phase's own Pass Standard
is met. If one gate fails, the phase is not done. Do not start the next phase.

---

## A. Non-negotiable rules

1. **Do not remove or break the existing application.** Leads, companies, campaigns, AI,
   sending, tracking, inbox, meetings, analytics and billing keep working. Extend; do not
   rewrite.
2. Do not change authentication, the RBAC model or the design system. Add new permissions
   through the existing RBAC mechanism.
3. Every new table has `organization_id`. Every query is organization-scoped. No exceptions.
4. Business rules live in services and repositories, not in route handlers (PRD section 12).
5. Long-running or bulk work runs in Celery and returns a job ID. No request waits for bulk
   processing (PRD sections 7 and 9).
6. Keep lifecycles separate. Never fold verification, enrichment, research or campaign state
   into `contact.status` or `lead.status` (PRD section 5.5).
7. Provider integrations go through adapters. Credentials stay server-side and are never
   logged or sent to the client.
8. Do not silently overwrite user-maintained or manually verified data (ACQ, ENR-10).
9. Label AI-inferred values as inferred. Never present them as verified fact (PRD section 5.4).

## B. Database and migrations

- [ ] One Alembic migration per schema change, with a working `downgrade()`.
- [ ] `alembic upgrade head` then `alembic downgrade -1` then `alembic upgrade head` runs clean
      on a copy of real-shaped data.
- [ ] Backfills of existing rows are idempotent and safe to re-run.
- [ ] Indexes exist for every new filter, sort and foreign key column used in lists.
- [ ] Uniqueness that prevents duplicates is enforced by the database, not only in code (DQ-06).

## C. API

- [ ] Routes follow the existing `/api/v1` conventions, response envelope and error handlers.
- [ ] Every route uses `require_permission(...)` and plan gates where the feature is paid.
- [ ] List endpoints paginate and filter with permissions applied.
- [ ] Bulk endpoints return `202` with a job ID.
- [ ] Mutations that can be retried accept an idempotency key or are naturally idempotent.
- [ ] `docs/` API contract updated for every new or changed endpoint.

## D. Frontend

- [ ] Uses existing layouts, components, hooks, TanStack Query and Zod patterns from
      `apps/web/DESIGN_SYSTEM.md`.
- [ ] Every new screen has loading, empty, error and permission-denied states.
- [ ] Error messages say what happened and what the user can do next.
- [ ] Existing pages (`/leads`, `/companies`, `/campaigns` and others) still render and work.

## E. Testing

- [ ] Unit tests for every new pure function (normalizers, matchers, mappers, scorers, rule
      evaluators).
- [ ] Integration tests against PostgreSQL for each new endpoint: success, validation failure,
      permission denied, cross-tenant access denied.
- [ ] Failure paths are tested: provider timeout, quota exceeded, malformed response, retry
      exhaustion, worker restart, duplicate job delivery (PRD section 17).
- [ ] **Regression:** the full existing suite passes unchanged.
      `pytest apps/api`, `npm run typecheck` and `npm run test` all green.
- [ ] New code coverage is at least 85% lines for services and repositories added in the phase.

## F. Observability and operations

- [ ] Each new job type emits status, duration, attempt count and failure reason through the
      existing telemetry (`app/core/telemetry.py`).
- [ ] Provider calls record latency, outcome and usage counts.
- [ ] Logs contain no secrets and no unnecessary personal data (PRD section 11).
- [ ] Important state changes write an audit log entry (actor, action, before/after).

## G. Security and compliance

- [ ] Tenant isolation tested: user from org A cannot read, write or infer org B data.
- [ ] Exports, merges, bulk verify and bulk enrich are permission-gated.
- [ ] New personal-data fields have a stated retention rule.

## H. Delivery

- [ ] Work is on a feature branch; small focused commits.
- [ ] PR into `main` passes CI.
- [ ] Phase file updated: checklist ticked, Decision log filled, any deviations from the PRD
      written down with the reason.
- [ ] A short demo script (steps a reviewer can click through) is attached to the PR.

---

## Pass levels

| Level | Meaning | Can the next phase start? |
|---|---|---|
| **PASS** | All gates A to H green and every phase Must item done | Yes |
| **PASS WITH NOTES** | All Must items and gates A, B, E, G green; some Should items deferred and logged | Yes, deferred items listed in the next phase |
| **FAIL** | Any Must item, or any gate in A, B, E or G, not met | No |
