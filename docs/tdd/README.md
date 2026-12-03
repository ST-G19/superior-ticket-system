# TDD Verification Evidence Logs

This directory contains historical `pytest` output snapshots recorded during Test-Driven Development (TDD) cycles for **Superior Ticket**. For the full narrative summary of each milestone, see [../TDD.md](../TDD.md).

> **Note:** Files prefixed with `red-` are historical pre-implementation failures captured *before* implementing each slice. They are retained as TDD audit evidence and do **not** represent current test failures.

## Red-Phase Logs (Observed Before Implementation)

| File | Development Slice | Recorded Outcome |
|---|---|---|
| [red-rules.txt](./red-rules.txt) | Exact field, validation, and money rules (`tickets.rules`) | 1 collection error (`tickets.rules` missing) |
| [red-services.txt](./red-services.txt) | Accounts and order lifecycle (`tickets.services`) | 2 collection errors (`tickets.services` missing) |
| [red-management.txt](./red-management.txt) | CRUD, catalog, promos, and reports | 2 collection errors (service module missing) |
| [red-web.txt](./red-web.txt) | HTML HTTP interface and login challenge | 12 failed |
| [red-seed.txt](./red-seed.txt) | Initial `seed_demo` management command | 1 failed |
| [red-configuration.txt](./red-configuration.txt) | Local runtime `SUPERIOR_DEBUG` config | 1 failed, 1 passed |
| [red-i18n.txt](./red-i18n.txt) | Bilingual Traditional Chinese / English UI | 10 failed, 1 passed |
| [red-i18n-duplicates.txt](./red-i18n-duplicates.txt) | Translated duplicate-field validation errors | 2 failed |
| [red-organizer-ownership.txt](./red-organizer-ownership.txt) | Organizer self-service and data ownership (service layer) | 1 failed, 16 errors |
| [red-organizer-web.txt](./red-organizer-web.txt) | Organizer routes and scoped management UI | 9 failed |
| [red-api-examples.txt](./red-api-examples.txt) | Executable HTML/form HTTP client examples | 2 failed |
| [red-review-fixes.txt](./red-review-fixes.txt) | Four review-issue regression checks (expiry, confirmations, headers, guards) | 19 failed, 1 passed |

## Green-Phase Logs (Milestone Verification Runs)

| File | Milestone | Recorded Outcome |
|---|---|---|
| [final-tests.txt](./final-tests.txt) | Initial implementation full suite + coverage | 145 passed (95% statement coverage) |
| [final-ui.txt](./final-ui.txt) | Post-presentation-edit HTTP & browser rerun | 19 passed |
| [i18n-tests.txt](./i18n-tests.txt) | Bilingual interface delivery full suite + coverage | 162 passed (95% statement coverage) |
| [organizer-tests.txt](./organizer-tests.txt) | Organizer self-service & ownership full suite + coverage | 192 passed (94% statement coverage) |
| [api-examples-tests.txt](./api-examples-tests.txt) | Executable HTTP client example tests | 3 passed |
| [review-fixes-tests.txt](./review-fixes-tests.txt) | Review-fixes full suite + coverage | 219 passed (95% statement coverage) |

## Running Current Tests

To verify the live codebase from the project root:

```bash
.venv/bin/pytest -q
# Without Playwright browser tests:
.venv/bin/pytest -m 'not browser' -q
```
