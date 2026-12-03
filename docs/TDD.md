# TDD and verification evidence

Implementation uses `SRS.md` as its behavioral contract. The initial implementation preserved the v1.0 draft. The user subsequently approved the organizer/customer role change; the current v1.1 draft records that change and the original is archived at [archive/SRS_v1.0.md](archive/SRS_v1.0.md). Neither version is represented as a formally frozen baseline.

## Observed red → green development runs

| Slice | Red observation recorded before implementation | Green observation |
|---|---|---|
| Exact field and money rules | `tickets.rules` missing; test collection failed | 32 rule tests passed |
| Accounts and order lifecycle | `tickets.services` missing; account and booking tests failed collection | Service suite passed after implementation |
| CRUD, catalog, promos, reports | Service module missing; management and reporting tests failed collection | Combined rules/services suite: 93 passed |
| HTTP interface | Requested routes returned 404; login challenge implementation absent | HTTP and PostgreSQL concurrency suite: 15 passed |
| Initial delivery data | `seed_demo` command did not exist | Seed delivery/idempotency test passed |
| Local runtime configuration | Inherited `DEBUG=release` disabled local debug/static serving | Two configuration regression tests passed after introducing `SUPERIOR_DEBUG` |

Original observed red outputs are retained under [tdd/](tdd/). These are historical development failures, not current failures. Additional contract-edge tests are regression coverage; they are not represented as earlier failing TDD cycles.

## Initial implementation verification

Command:

```bash
.venv/bin/pytest -q --cov=tickets --cov-report=term-missing --junitxml=artifacts/test-results.xml
```

Result: **145 passed**, one third-party pytest fixture deprecation warning, in 21.47 seconds. Statement coverage: **95% overall**, 99% for transactional services, 100% for pure rules and models. This is statement coverage, not a branch-coverage or mutation score. [Full output](tdd/final-tests.txt).

After the final presentation edits, the HTTP and real-browser suites were rerun separately; their output is retained in `tdd/final-ui.txt`.

Coverage includes exact deadline equality; whole-order failures and rollback; two customers competing for the same seat; concurrent same-account purchases under the two-ticket limit; payment failure/retry/replay; zero-value payment/refund; cancellation confirmation and idempotency; residual seat cleanup after resale; permanent real-name locking; role/ownership checks; CAPTCHA lifecycle and leading zeros; price/promo snapshots; all six CRUD groups and five reports; empty rows and historical records; seed idempotency; and ERD field consistency.

Concurrency tests use separate PostgreSQL connections and a thread barrier. Browser acceptance uses Chromium against Django's live test server. It covers customer booking through payment/refund, administrator promo creation and all five reports, plus 390px mobile catalog/seat layouts. The pytest-only ORM setting needed by Playwright does not affect application processes.

## Delivery checks

- `manage.py check`: no issues.
- `manage.py makemigrations --check --dry-run`: no pending model changes.
- `manage.py collectstatic --noinput`: completed.
- `scripts/check_traceability.py`: all **96** original/refined SRS IDs map to existing test functions.
- ERD regression check: documented fields match all ten application models.
- Local runtime smoke check: home, FAQ, both login pages and the CSS asset returned HTTP 200.
- Actual seeded catalog: three concerts, two dates each, available/sold_out/ended derived from real time and paid occupancy.
- Desktop and mobile screenshots inspected; no horizontal overflow or browser JavaScript errors in the seeded home-page check.

Screenshots and JUnit XML are in ignored `artifacts/`. Dependency versions are pinned in `requirements.txt`.

## Verification limits

No production deployment, real payment provider, external mail/phone delivery, high-load benchmark, mutation run or exhaustive browser compatibility test was performed. The SRS calls for simulated financial actions and external contact links. The global transaction lock favors correctness and was tested for races, not throughput. Passing tests and ID mapping are evidence of the tested scenarios rather than a proof of all possible execution paths.

## Bilingual interface delivery

The user requested a Traditional Chinese interface with English switching. Before implementation, the new localization suite recorded 10 failing tests and one passing test; the red output is [retained here](tdd/red-i18n.txt). Two further failing regression tests exposed untranslated duplicate-field validation, then passed after replacing internal database labels with translated user labels.

Current full-suite command:

```bash
.venv/bin/pytest -q --cov=tickets --cov-report=term-missing --junitxml=artifacts/test-results-i18n.xml
```

Result at the bilingual delivery stage: **162 passed**, one existing third-party pytest deprecation warning, in 35.28 seconds; **95% statement coverage**. [Full output at that stage](tdd/i18n-tests.txt).

New checks cover first-visit Traditional Chinese even with an English browser header; Chinese/English switching; same-page/query-string returns; persistence across navigation, login and logout; unsupported cookies/languages; external redirect rejection; CSRF; translated forms, required/duplicate/domain errors, status and success messages, admin navigation and all five reports; and preservation of real transaction values and user content. The catalog regression test compares every source translation with the compiled artifact and validates named placeholders.

Three added Chromium acceptance cases cover mobile language switching and complete customer payment plus administrator reports in each language. The original three English browser journeys remain in the suite with an explicit English preference. Chinese mobile and administrator report screenshots were inspected. Django's system check, migration drift check, translation compilation/format check and all 96 existing SRS traceability references also pass. This interface change requires no schema migration.

## Current verification: organizer self-service and ownership

The user chose two login roles, customer and organizer, while retaining public ticket sales. Before implementation, the service ownership suite recorded **1 failure and 16 setup errors** because organizer registration was unsupported ([red output](tdd/red-organizer-ownership.txt)). The HTTP suite then recorded **9 failures** against the previous routes and unrestricted management behavior ([red output](tdd/red-organizer-web.txt)). All 26 cases now pass.

New checks cover atomic organizer/profile registration, authoritative account lookup, cross-organization read/write denial, scoped parent selectors, forged owner fields, nontransferable ownership, organization-specific promo codes, own-profile editing, scoped orders/reports, and cancellation restricted to the organizer's own unpaid orders. Two additional Chromium cases complete organizer signup, login, concert/show/zone/seat creation and report isolation in Traditional Chinese and English; they also verify the created event appears publicly.

Two migration regressions run the actual migrations against disposable PostgreSQL databases containing one or multiple legacy organizers. They verify account IDs and password hashes, order and payment amounts/times, ticket holder names, seat claims, and promo attribution survive the conversion. These migration subprocesses are not included in the parent process's statement-coverage measurement.

Full-suite command:

```bash
.venv/bin/pytest -q --cov=tickets --cov-report=term-missing --junitxml=artifacts/test-results-organizer.xml
```

Result: **192 passed**, including **8 Chromium cases**, one existing third-party fixture deprecation warning, in **55.57 seconds**. Statement coverage is **94% overall**, **98% for services**, and **100% for models, forms and rules**. [Full output](tdd/organizer-tests.txt).

System checks and migration drift checks pass. All 96 retained requirement IDs resolve to executable tests; the ERD matches the current schema. The live database was backed up before applying `0002_organizer_ownership`; it retains 8 customers, 1 organizer account, 3 concerts, 17 orders and 2 owned promos. Home, FAQ, customer login, organizer login and organizer signup return HTTP 200 with Traditional Chinese by default; the removed `/login/admin/` returns 404. The Chinese organizer report screenshot was visually inspected. Verification limits above still apply.

## API documentation and executable examples

The API document describes the existing HTML/form HTTP contract; no JSON API or application routes were added. Before writing the example client, two live-server tests failed because its module did not exist ([red output](tdd/red-api-examples.txt)). The first implementation then exposed a real integration issue: checkout GET needs the selected seats in its query string to render a form. The corrected example supplies those seats and reuses the returned form for preview and creation.

The completed examples run against Django's live test server with real cookies and CSRF validation. They register an organizer, create all event configuration, register a customer, apply the 10% discount, preview/book a seat, simulate failed/successful payment, cancel/refund, and check the persisted TWD 900 refund and released claim. The same workflow passes in Traditional Chinese and English. An additional test verifies login failure, original redirect preservation, role denial and client URL restrictions.

Command: `.venv/bin/pytest tests/test_http_examples.py -q`. Result: **3 passed in 4.09 seconds** ([output](tdd/api-examples-tests.txt)). These are additional example-specific checks; the preceding 192-test result records the application delivery stage. The read-only CLI was also run against the existing local server. Documentation links and coverage of all current route patterns were checked separately. No production data was created by the demonstration write flows during verification.

## Current verification: four review issues fixed

Before implementation, the new review regression module recorded **19 failures and 1 passing case** ([red output](tdd/red-review-fixes.txt)). The failures reproduced tag-dependent challenge parsing, list-difference record discovery, missing/invalid checkout actions creating orders, unconfirmed CRUD removal, inconsistent holder keys, GET expiry writes, absent background cleanup, false-positive demo success, and missing demo write guards.

The implementation now returns the exact saved record ID in its write response and authorized order-state/amount headers from the same snapshot rendered to the user. The client checks each payment/cancellation transition and refund amount, and negative live-server tests deliberately return 302 without successful payment or cancellation. Challenge extraction follows the identified element boundary, including nested content in strong/span/div elements. Both checkout and edit use seat-based holder keys, all removals require confirmation, and invalid checkout actions are rejected before creating an order.

Reads project expired orders as cancelled and exclude expired claims without business writes. A separately tested, interruptible expiry worker persists cleanup; booking mutations reconcile expiry under the existing transaction lock. The GET regression compares order/claim rows before and after catalog, show, checkout, management, reports and order-detail reads. Demo writes need both explicit CLI opt-in and development-server permission. The isolated example integration tests destroy their database; manual opted-in demos intentionally preserve transaction history.

Full command: `.venv/bin/pytest -q --cov=tickets --cov-report=term-missing --junitxml=artifacts/test-results-review-fixes.xml`.

Result: **219 passed in 64.64 seconds**, including **10 Chromium cases**, with one preexisting third-party fixture deprecation warning. Statement coverage: **95% overall**, **98% services**, **100% expiry command** ([full output](tdd/review-fixes-tests.txt)). New browser cases check that removal cannot submit without the visible confirmation checkbox in both interface languages. System checks, migration drift, catalog completeness, shell syntax and requirement-map checks pass. No schema migration was needed. The live database retains 9 accounts, 3 concerts and 17 orders; public home returns 200 and demo writes are denied by default. The existing local server was retained, and a separate expiry worker was started for it.
