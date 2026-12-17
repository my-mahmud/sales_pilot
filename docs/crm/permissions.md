# CRM Permissions

Added to `RESOURCE_ACTIONS` and `DEFAULT_ROLE_PERMISSIONS` in
`apps/api/app/security/permissions.py` and seeded by migration M10. Routes use
`require_permission(resource, action)` only. Custom roles start empty, as today.

Decision 14: export, merge, bulk verify and bulk enrich are **owner and admin only**.

## New resources

| Resource | Actions |
|---|---|
| `contacts` | `create`, `read`, `update`, `delete`, `import`, `export`, `bulk`, `merge` |
| `verification` | `run`, `bulk`, `manage` |
| `enrichment` | `run`, `bulk`, `manage` |
| `icp` | `read`, `manage` |
| `lists` | `create`, `read`, `update`, `delete` |
| `segments` | `create`, `read`, `update`, `delete` |
| `duplicates` | `read`, `resolve` |

`manage` = settings (providers, freshness, quotas, ICP profile). `resolve` = dismiss a
duplicate candidate; merging needs `contacts.merge`.

## Default grants

| Permission | Owner | Admin | Manager | Sales | Member | Viewer |
|---|---|---|---|---|---|---|
| contacts.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| contacts.create / update | ✓ | ✓ | ✓ | ✓ | | |
| contacts.delete (archive) | ✓ | ✓ | ✓ | | | |
| contacts.import | ✓ | ✓ | ✓ | | | |
| **contacts.export** | ✓ | ✓ | | | | |
| **contacts.bulk** | ✓ | ✓ | | | | |
| **contacts.merge** | ✓ | ✓ | | | | |
| verification.run (single) | ✓ | ✓ | ✓ | ✓ | | |
| **verification.bulk** | ✓ | ✓ | | | | |
| verification.manage | ✓ | ✓ | | | | |
| enrichment.run (single) | ✓ | ✓ | ✓ | ✓ | | |
| **enrichment.bulk** | ✓ | ✓ | | | | |
| enrichment.manage | ✓ | ✓ | | | | |
| icp.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| icp.manage | ✓ | ✓ | | | | |
| lists.read / segments.read | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| lists.* / segments.* write | ✓ | ✓ | ✓ | ✓ | | |
| duplicates.read / resolve | ✓ | ✓ | ✓ | | | |

`contacts.import` follows the existing `leads.import` grant (manager included), because CSV
import is acquisition, not one of the four restricted actions. Change here if the owner wants
import restricted too.

## Notes

- Existing `leads.*` and `companies.*` grants are unchanged.
- Existing manager `leads.export` / `leads.bulk` stay as they are; the restriction applies to
  the new `contacts` resource.
- Segment evaluation and list reads filter by what the caller may read (SEG-10). With today's
  model every role with `contacts.read` sees all org contacts; owner-scoped visibility is a
  later decision.
