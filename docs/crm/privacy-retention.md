# Privacy and Retention (PRD section 11)

Needs owner review before Phase 1 merges. Legal/compliance review is required before
automatic acquisition (ACQ-12) or outbound marketing in each target market.

| Data | Retention | Mechanism |
|---|---|---|
| Contact core fields | Until contact is deleted | Soft delete, hard delete on correction/erasure request |
| Normalized verification result | Until contact is deleted | `email_verification_results` row kept, `provider_response` nulled at 12 months |
| Raw provider responses | **12 months** (decision 13) | Daily `crm.retention.purge` |
| Research source snapshots | **12 months** | Same purge; URL and title kept, snippet removed |
| Import files | 30 days | Storage lifecycle on uploads |
| `import_rows.raw` | 90 days | Purge job |
| Audit logs | Existing policy (unchanged) | |
| Merge snapshots (`contact_merges`) | 12 months, then recovery no longer possible | Purge job |

## Rules

- Provider API keys: encrypted in `integrations`, never returned to the browser, never logged.
- Logs: contact ids only, never emails, phones or names.
- Exports: `contacts.export` (owner/admin) and every export audited.
- Erasure request: delete contact, verification results, enrichment results, list
  memberships, ICP scores; anonymize activities. Linked **leads are separate** (decision 1)
  and must be erased through the existing lead flow as well. The erasure tool should offer
  both in one action.
- Verification is not consent. Suppression and unsubscribe stay authoritative (Phase 6).
