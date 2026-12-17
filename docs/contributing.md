# Contributing

Use small, focused changes. Run `npm run typecheck`, `npm run test`, and the API tests (`cd apps/api && pytest -n 4`) before opening a pull request. `-n 4` runs four workers in parallel, each on its own test database and Redis DB (see `apps/api/app/tests/conftest.py`); use at most 8. The tests never send mail or call paid APIs: `conftest.py` blanks the SMTP and provider keys from your `.env`. Include a migration for every persistent-schema change and update the API contract when endpoints change.
