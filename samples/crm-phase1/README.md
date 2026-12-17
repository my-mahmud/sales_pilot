# CRM Phase 1 sample lead files

Made-up people for trying the Phase 1 import features. Every email uses
`example.com`, `example.org` or `example.net` (domains reserved for
documentation), so nothing can reach a real inbox. Phones use the fictional
555-01xx range.

All column headers are detected automatically by the import wizard
(Leads > Import), so the suggested mapping can be accepted as is.

| File | Rows | Import into an empty organization, in this order | Shows |
|---|---|---|---|
| `01-valid-leads-25.csv` | 25 | 25 created | A clean import; each lead gets a linked contact |
| `02-duplicates-and-errors.csv` | 20 | 15 created, 2 duplicates, 3 failed | Cleaning and rejection, see below |
| `03-overlap-with-01.csv` | 20 | 10 created, 10 duplicates (after file 01) | Skipping emails that already belong to a lead |
| `04-google-sheet-source.csv` | 20 | 20 created | A Google Sheet source, see below |
| `05-large-10000-rows.csv` | 10,000 | 10,000 created | Background import progress and timing |

## What file 02 contains

- Rows 2–11: ten normal rows.
- Rows 12–13: the people from rows 2 and 3 again, with the email in upper case
  or padded with spaces. Skipped: "Same email as row 2 in this import."
- Rows 14–15: emails written as `mailto:…` and `<…>`. Cleaned and imported.
- Row 16: no email. Failed: "Email is required."
- Rows 17–18: `not-an-email` and `someone@`. Failed: not a valid email address.
- Row 19: company size "lots of people". Imported, with the size left blank and a warning.
- Row 20: company size "250". Imported as 201-1000.
- Row 21: phone written as `(555) 010-2030`. Imported.

After the import, "Download problem rows" gives a CSV of the 5 rows that were
skipped or failed, with the reason in the first columns.

## Using file 04 as a Google Sheet source

1. Create a Google Sheet and import `04-google-sheet-source.csv` into it
   (File > Import > Upload).
2. Share it as "Anyone with the link can view".
3. In SalesPilot open Leads > Sheet sources > Add source, paste the link and
   click "Load columns". All 8 columns map automatically.
4. Click Run now. The first run creates 20 leads; every later run skips all 20
   as duplicates.

## Timing (file 05)

Measured through the import pipeline on a Windows development machine, not
in Docker: queueing took 2.6 s and the background import 92 s. The Phase 1
goals are under 2 s to queue and under 3 minutes to import, measured on
Docker.

## Regenerating

```
python samples/crm-phase1/generate.py
```

The output is the same every run (fixed seed).
