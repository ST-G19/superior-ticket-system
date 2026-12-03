# Architecture

The application implements `SRS.md` v1.1 Review Draft after the approved organizer/customer scope change. The approved implementation plan is delivered as a local Django application with PostgreSQL, server-rendered HTML, pytest and Playwright.

## Boundaries

- `tickets/rules.py`: pure SRS input rules and decimal calculations.
- `tickets/models.py`, `tickets/migrations/`: physical relational model and constraints.
- `tickets/services.py`: authorization, transaction boundaries, expiry, state transitions, configuration and report calculations.
- `tickets/forms.py`, `tickets/views.py`, `templates/tickets/`, `static/tickets/`: user interface; forms never save models directly.
- `tests/`: boundary, domain, database concurrency, HTTP and browser acceptance tests.

Account identity is role-scoped. An email can belong to one customer and one organizer. Customers also have a unique phone. Account data, order contact data and ticket holder names are separate fields. Passwords use Django password hashing; sessions are server-side and logout destroys the current session. All mutations require CSRF-protected POSTs in the web interface.

## Transactions and concurrency

Every service mutation and business snapshot takes PostgreSQL transaction advisory lock `73140211`. This deliberately coarse lock serializes this small course project's operations, including booking versus configuration changes. It is an implementation choice, not a throughput commitment. It is suitable for demonstrating the SRS invariants; larger-scale operation would require measured optimization.

The clock is sampled after acquiring the lock. Expiry cleanup precedes mutations. The requested mutation runs in a nested savepoint: failure rolls back its own changes while independent expiry cleanup commits. The outer transaction is committed before a business rejection is raised to the caller. Read snapshots use the same lock without business writes: expired pending orders project as cancelled, active-claim queries exclude expired reservations, and reports use that same effective status. Order-detail tickets share their parent snapshot so ticket and order state agree.

A seat has at most one active `Claim`, enforced with a unique database relation. The same seat can have many historical tickets. Creating an order creates all tickets and claims atomically; paying changes the order state without creating additional claims. Cancellation and expiry remove only claims owned by the affected order. Ticket state derives from its order. A permanent `paid_at` timestamp keeps holder names locked even after cancellation/refund.

All entry points use the services. No generic Django administration interface is exposed. Database-owner access is outside the application's user roles.

## Time and money

Timezone-aware instants are stored in PostgreSQL and displayed in Asia/Taipei. Promotion dates are inclusive local business dates. The payment deadline is the earlier of creation plus 15 minutes and show start; equality is expired. An injectable `services.clock` makes boundary tests deterministic.

Money uses `Decimal`. Percentage discounts round the whole order once with `ROUND_HALF_UP`. Each ticket stores its unit price; each order stores subtotal, discount, amount due and original promo text. Promo records are retained with `removed=True`; their normalized original identity cannot be reused.

## Public states and reports

Shows without seats are unpublished. Published show states derive from time and effective active claims; concert states aggregate available, then sold_out, then ended. Status flags are never seeded or manually editable. `manage.py expire_orders --loop` persists due cancellations every five seconds, and mutations reconcile before writing. `scripts/dev.sh` owns a worker for its server lifetime. Read correctness and booking safety do not depend on worker punctuality; GET never persists order cancellations or releases claims. Session/CSRF lifecycle updates are separate from business data.

Reports calculate under the same transaction lock and clock sample. Revenue and usage count only paid, uncancelled orders. Historical tickets remain in ticket-status counts after cancellation. Report revenue counts each order once; it never allocates whole-order discounts across tickets.

## HTTP example contracts

Management write responses include `X-Record-ID`, identifying that specific saved object independently of HTML listings or concurrent writes. Authorized order-detail responses include `X-Order-ID`, `X-Order-Status`, `X-Payment-State`, `X-Order-Total` and `X-Refund-Amount`, derived from the same snapshot as the rendered page, with `Cache-Control: private, no-store`. The example client verifies each transition and refund amount from these headers. The verification-code parser tracks the identified element boundary regardless of presentation tag.

Checkout accepts only explicit preview/create actions. Checkout and edit forms both key holders by seat ID. All five CRUD removals require confirmed=yes and a visible checkbox. Demo CLI writes require --allow-write, and the server advertises permission only when DEBUG and the explicit SUPERIOR_ALLOW_DEMOS setting are enabled; default permission is denied. Isolated pytest demos create and destroy their own test database; deliberate writes to an existing development server preserve SRS transaction history.

## Deliberate scope

Payment and refunds are simulations. Login codes are visible six-digit course verification challenges, not external OTPs. Contacts open external mail/phone apps. FAQ content is fixed. The system does not add real payments, ticket scanning, messaging, partial refunds or account ownership verification.

## Interface languages

Django gettext catalogs provide Traditional Chinese (`zh-hant`) and English (`en`). `PreferredLocaleMiddleware` defaults first visits to Traditional Chinese and accepts only an explicit supported language cookie; unrelated browser language headers do not override this choice. Django's CSRF-protected POST language endpoint stores the preference in a separate year-long, HttpOnly, SameSite=Lax cookie, validates the return URL, and preserves the page/query string. It survives session rotation during sign-in and logout. Responses vary by Cookie and declare Content-Language.

Templates use translate/blocktranslate, forms use lazy field labels, and service rejections translate at request time. Named interpolation keeps dynamic values safely separate from message text. Display filters translate controlled status/type labels; report translation is restricted to categorical columns. User-entered event data, account identity, prices, dates and order state remain unchanged. Both source `.po` and compiled `.mo` catalogs ship with the project; a regression test detects empty/fuzzy translations, changed placeholders, or stale compiled output.

## Organizer self-service ownership (v1.1)

The only authenticated roles are customer and organizer. Organizer signup atomically creates the account and its public contact profile. Account.organizer is null for customers and required for organizers, enforced by a check constraint. The application does not expose independent platform administrators, account invitations, adding unrelated organizer records, organizer-profile removal, or ownership transfer. A profile may retain multiple preexisting scoped accounts during migration; public registration always creates a new scope.

`require` reloads account authority from the database, so callers cannot forge organization fields on an in-memory account. `records` and `get_owned` apply the same ownership paths to record lists, details, form foreign-key choices and mutations. Orders are scoped via show/concert ownership; all five report sets filter concerts and promo records by the authenticated organization. Public browsing remains cross-organization. Promos are uniquely identified by organization plus normalized original code, including removed identities, and checkout resolves a code only in the show's organization.

Forward migration 0002 preserves account IDs, emails and password hashes. Unambiguous legacy ownership is assigned without granting arbitrary global authority; unmatched historical profiles receive unusable login credentials until deliberately provisioned. Legacy globally available promos are copied per organization, and historical order promo foreign keys are reassigned to the appropriate copy while their original code and all monetary snapshots remain fixed. Migration regression tests run old-schema data through the actual forward migration in disposable PostgreSQL databases. A pre-migration dump is retained locally; the data migration intentionally has no automatic reverse operation.
