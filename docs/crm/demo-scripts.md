# CRM Demo Scripts: Phases 4 and 5

Click-through scripts for the phase pass reviews. They cover B2B and B2C contacts,
timelines, duplicates and merge, lists, segments, and explain.

Each step says what to do, then what you should see (→).

## Before you start

1. Apply the migrations:
   `cd apps/api && alembic upgrade head`
   → The head is `e1a4c7b9d2f6` (crm lists and segments).
2. Restart the API and worker so they load the new routes, and the worker picks up the `crm`
   queue. With Docker, run `docker compose up -d --build api worker beat`.
3. Sign in as an **owner** or **admin**. Merge and export are owner/admin only (decision 14).
4. In the sidebar, open **CRM**.
   → The group contains Contacts, Companies, Lists, Segments, Duplicates and Enrichment
   review. Leads stays at the top level.

## Phase 4: CRM experience

### A. B2C contact (no company)

1. Go to **Contacts → Create contact**. Enter first name `Bea` and email `bea@example.com`.
   Leave the company empty.
2. Set the **Company** filter to *No company*.
   → Bea is listed.
3. Click **Bea**.
   → The contact page opens with these tabs: Overview, Companies (empty), Timeline, Lists &
   segments, and Audit history.
4. Open **Timeline**.
   → It shows one item: *Contact created*.
5. Add a **Note**, then log a **Call**: Outbound, Connected, 5 minutes.
   → Both appear at the top of the timeline.
6. Double-click the submit button on another note.
   → It is saved once.

### B. B2B contact with two companies

1. Create the companies **Acme** and **Globex**.
2. Create contact **Ada** (`ada@acme.com`) with company **Acme**.
3. On Ada, open **Companies → Link company**. Pick Globex, type *Advisor*, and leave
   *primary* off.
   → Acme is shown as primary and Globex as current.
4. On Globex, choose **Make primary**.
   → Globex becomes primary. Acme stays current, with no primary badge.
5. Open **Acme → People**.
   → Ada is listed. **Show past contacts** reveals ended relationships.
6. Open **Acme → Timeline**. *Include activity of this company's contacts* is on by default.
   → Ada's events appear. Switch it off to see only the company's own events.
7. On Ada, choose **End relationship** for Acme.
   → It moves to past. The timeline shows *Ada no longer linked to Acme*.

### C. Duplicates and merge

1. Create **Al** with phone `555 000 1111`, then **Al** again with phone `555-000-1111` and a
   different email.
2. Open **Duplicates**.
   → One pair: *Same phone number*, 90%.
3. Click **Review**.
   → The two records are shown side by side.
   - Pick the record to keep.
   - For each field that differs, pick the value to keep.
   - Click **Merge into …**.
4. Open the kept contact.
   → It has the leads, activities, notes and companies of both records, plus a
   *Merged* activity.
5. Go to **Duplicates → Merge history → Undo**.
   → Both contacts are back, with their own activities and lists.
6. Click **Scan all contacts**.
   → A toast reports when the scan finishes. The scan runs as a background job.
7. Create two contacts that share only a first and last name.
   → Duplicates stays empty. A shared name is never enough on its own (decision 8).

### D. Contacts list

1. Select a few rows with the checkboxes.
   → A bar appears with Add to list, Verify, Enrich, Export and Clear.
2. Click **Export**.
   → A CSV downloads with only the selected rows.
   → Cells that start with `=`, `+`, `-` or `@` are escaped so they are not read as formulas.
3. Sort by **Last activity**.
4. Sign in as a **sales** user.
   → Export is not shown, and `/duplicates` says you don't have access.

## Phase 5: Lists and segments

### E. Static list

1. Go to **Lists → New list**, and name it `Q1 webinar`.
2. Go to **Contacts**, select 3 contacts, then **Add to list** and pick *Q1 webinar*.
   → The toast says *Added 3*. Adding the same contacts again says *0 added, 3 already in
   the list*.
3. Open the list.
   → The members are shown in the contacts table, which keeps all its filters.
4. Remove one contact from the list using the row menu.
   → That contact's timeline shows *Removed from list Q1 webinar*.
5. **Archive** the list.
   → It is hidden from Lists until you switch on *Show archived*, and adding contacts to it
   is blocked.

### F. Segment builder

1. Go to **Segments → New segment**.
2. Add these conditions:
   - Industry *is* `SaaS`
   - Employees *is at least* `50`
   - Email verification *is* Valid
3. **Add group**. Set it to *Any of these* and add:
   - ICP score *is at least* `70`
   - Seniority *is any of* VP, C-level

   → The count and the list of matching contacts update as you type.
   → The summary reads: *Industry is "SaaS", Employees is at least 50, Email verification is
   Valid and (ICP score is at least 70 or Seniority is any of VP, C-level)*.
4. Add a condition with no value.
   → The count shows *—* with *Fill in every condition…*.
5. **Save segment**.
   → Each matching row now has a **Why?** button.
6. Click **Why?** on a row.
   → Each condition is ticked or crossed, with this contact's actual value.
7. Change a matching contact so it no longer fits, for example set its ICP score below 70,
   then reopen the segment.
   → It has left the segment. There is no refresh step (SEG-07).
8. Click **Add to list** on the segment and pick a list.
   → The members are added by a background job, with progress shown in the dialog.
9. Open a matching contact's **Lists & segments** tab.
   → It shows the contact's lists, each with how and when it was added, and the segments it
   matches.

### G. Safety

1. Call the API with a bad rule:

   ```
   POST /api/v1/segments/preview
   {"rules":{"op":"and","conditions":[{"field":"contact.password","operator":"eq","value":"x"}]}}
   ```

   → `422`, with `errors["rules.conditions[0].field"]`.
2. Sign in to a second organization, and preview a segment with no rules.
   → Only that organization's contacts appear.
   → Using the first organization's list id in a rule returns `422`.
3. Sign in as a **viewer**.
   → Viewers can see lists and segments and run previews. Viewers cannot create or edit them,
   and those buttons are hidden.

## Automated checks behind these scripts

- `apps/api/app/tests/test_crm_experience.py` covers Phase 4, including the speed goals.
- `apps/api/app/tests/test_lists_segments.py` covers Phase 5:
  - the operator matrix and nested groups;
  - validation, explain and lists;
  - jobs, merges and tenancy;
  - the 100,000-contact preview.
