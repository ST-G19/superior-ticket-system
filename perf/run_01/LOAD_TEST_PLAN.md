# Superior Ticket | Load, correctness and recovery plan

**Draft for review · 2026-12-13 · source inspected at `c56766c` · no new results**

We want to decide what demand this build can sustain, whether a crowded sale keeps its promises to buyers, and how long customers remain affected after a fault. Report each answer with the tested configuration, uncertainty and evidence. A fast response that promises the wrong seat fails the experiment.

[The SRS, §§8–10](../../SRS.md) requires transaction correctness and leaves quantitative performance targets open. All rates, traffic mixes, timeouts and performance budgets below are proposed laboratory assumptions. Replace them with actual demand and service objectives if available before freezing the protocol. Keep the original and revised plans with reasons for any changes.

## 1. Decisions and proposed criteria

| Decision | Measure | Rule for the report |
| --- | --- | --- |
| Can we trust the tickets? | Acknowledged operations, effective inventory, history, payments and refunds | Zero confirmed violations in every phase, including faults. Any violation blocks a recommendation. Unresolved evidence prevents a clean pass. |
| Can we serve ordinary demand? | Per-route p95, unexpected errors and completed journeys | Read p95 ≤500 ms, write p95 ≤1 s, unexpected requests ≤0.5%, at least 99% of scheduled journeys reach the correct end state. Evaluate each repeat. |
| Can we handle the sale? | Unique winners, verified conflicts, unknowns, time to allocate, customer response times | For a complete contest require exactly one winner per targeted seat, all other responses explained, no technical failures and checkout p95 ≤2 s. Report a failed service target independently of ledger integrity. |
| Can we recover? | Time from fault removal to sustained service, backlog, acknowledged writes lost | Target sustained recovery within 120 s, zero lost acknowledged changes and zero unresolved writes for a clean verdict. Separately target expiry cleanup within 15 s of worker restart. |
| Can the figures support a decision? | Schedule delivery, evidence completeness, repeatability | Match every scheduled start to a send or recorded miss, every attempt to a terminal client outcome and every mutation to a reconciliation record. Flag underpowered or invalid comparisons. |

The first scope is the real HTTP JSON API under `/api/v1`, Django, Gunicorn, PostgreSQL and the expiry worker. The report must identify what remains untested, including browser rendering, internet latency, external payment systems and multi-host failover. Payments here are simulated. No finite campaign proves correctness for all possible interleavings.

## 2. Team and execution order

| Owner | Responsibility | Review before moving on |
| --- | --- | --- |
| Workload lead | Seeded open-arrival driver, session mix, traffic log, generator calibration | Correctness lead verifies the planned input counts and expected outcomes independently. |
| Correctness lead | SQL evidence, history checks, adversarial cases, replayable verdicts | Manager reviews known-good and intentionally broken examples, including ambiguous commits. |
| Recovery lead | Isolated stack, observability, fault controller, restoration and no-fault controls | Workload lead confirms observers and generator have headroom. Manager checks isolation and restoration. |
| Manager | Freeze scenarios, budgets, seeds and exclusions. Schedule runs, review anomalies and sign off on claims. | Require raw evidence and a counterexperiment for each asserted cause. Publish failed and inconclusive runs. |

Run harness validation first, then a calibration pilot, normal demand, flash sale, recovery, targeted diagnosis and paired retests. Develop the tools independently. Use one experiment at a time on a shared host. Exclude pilots from scoring and freeze the confirmatory protocol before collecting scored data.

### Environment and safety

- Retain the dedicated PostgreSQL 16 database, role, catalog marker, loopback binding and guarded reset from [the test environment](../../docs/TEST_ENVIRONMENT.md). Use a dedicated Compose project and volume with synthetic accounts. Verify the actual target before writes or fault injection. Do not use the regular deployment, its credentials or its volumes.
- [Test Compose](../../compose.test.yaml) runs Django's development server with debug enabled in its settings and has no worker. Use it for functional checks. Build an isolated performance profile matching [Dockerfile](../../Dockerfile) and [Compose](../../compose.yaml) defaults with debug off, 2 Gunicorn workers × 2 threads, 60 s server timeout, 60 s database connection age and a 5 s expiry loop. Record actual versions, image hashes, CPU, memory, storage, resource limits, database settings, polling and health-check traffic.
- Pin or isolate generator resources. Check the generator against a fast local stub at twice the highest planned arrival rate with simulated slow responses. Record scheduling lag, CPU, network, file descriptors and connection pool waits. Require zero dropped starts and p99 dispatch lag below 10 ms in calibration and scored runs. Shortfalls attributable to the driver invalidate capacity claims. Retain the missed starts.
- Bound every fault with an independent restoration timer. Stop new traffic and restore on a wrong target, confirmed corruption, missing fault control, unsafe resource pressure or loss of monitoring. Preserve evidence before cleanup. No resets between fault onset and recovery. Before the next reset, drain requests and transactions, archive snapshots, then stop the app, worker and observers. [The current helper](../../scripts/test_env.py) stops only the app.

## 3. Experiment matrix

For all arms, precompute a request schedule and expected outcomes from the new run manifest. Map the same seed to logical customers and seats because database IDs change between resets. Schedule journey starts independently of response speed. Use a seeded permutation of the specified mix and jitter within ordinary arrival slots. Keep synchronized contests on their fixed group schedule. Steps within a journey depend on the previous result. Use 1–3 s seeded pauses between browsing decisions and before payment. Show journey wall time and service time separately. Disable automatic retries, use a 5 s per-request client deadline and log late server completions. Never replay an uncertain checkout blindly.

### N · Ordinary traffic and capacity

**N1 — normal proxy.** Start with 500 customers and three shows of 100 seats each. Warm up with 60 s of reads, then start one journey per second for 15 minutes. Use distinct eligible buyers and preassigned, nonoverlapping one-seat selections balanced across shows. Use the default TWD 1,000 price, no discounts. Authenticate buyers before timing. Measure login separately in a paired run with the same buyers logging in during their journeys.

| Journeys | Customer actions | Expected result if fully served |
| ---: | --- | --- |
| 720 | List concerts, view concert, view seat map | Three valid reads per journey |
| 135 | Browse, preview, check out, pay, verify order | 135 paid orders |
| 45 | Complete the same purchase, cancel, verify refund and release | 45 refunded orders and 45 reusable seats |

Before any resale, expect **180 historical tickets, 135 active claims, 165 available seats, TWD 45,000 refunded and TWD 135,000 net paid**. Preserve early exits and count skipped downstream steps. Verify the expected inventory independently of any successful HTTP count.

**N2 — find the limit.** On fresh identical fixtures screen 0.5, 1, 2, 4 and 8 journeys/s for 120 s each with the same mix. At 8/s this uses 192 distinct buyer seats. A rate qualifies only if every scored repeat meets the ordinary-demand criteria with a valid schedule and no persistent growth in outstanding work. Bisect the pass/fail interval until it is within 20% of the passing rate. If results are nonmonotonic, repeat the disputed points and report the instability. Repeat both boundaries in randomized order. Report the highest repeatable **120 s** passing rate, next failing rate, and queue growth. If no failure occurs, report a lower bound. Give the 15-minute rate its own verdict. For longer confirmation at higher rates, size a larger fixed inventory in advance and rerun the baseline on that same inventory.

**N3 — endurance.** Run 40 minutes at 0.5 journeys/s with the same mix, yielding 240 buyer attempts. Plot memory, connections, database waits, latency and throughput over time alongside inventory and history growth. Use the worker drill below for actual unattended expirations.

### S · Hypothetical headline sale

**S1 — paired sale.** Use the same three shows, target one empty 100-seat show and leave another untouched for a one-per-second seat-map probe. Pre-authenticate 500 different customers. Assign exactly five customers to each seat. Issue direct checkout requests from a previously observed available map. Group the five starts together, permute seat order by seed and replay the same assignments in each arm.

| Arm | Offer schedule | Purpose |
| --- | --- | --- |
| Probe only | Identical read schedule without competing checkouts | Establish unrelated-show latency |
| Spread | 100 groups over 300 s, about 1.67 attempts/s | Same scarcity and work at a modest average rate |
| Burst | 100 groups over 10 s, 50 attempts/s | Isolate the impact of compressing demand |

Measure the probe for 60 s before and at least 120 s after demand. Compare matched time windows and display the short burst as individual samples. Capture actual client overlap and server timings. Hold payment, cancellation and retries until the first reconciled snapshot, before any 15-minute expiry. With full delivery and processing, expect **100 distinct reservations and 400 specific seat conflicts**. An 80% rejection rate can be correct. Report buyer success, technical loss and time to the last allocation separately. If inventory remains, state how many seats were left and why.

**S2 — concentrated contention.** Repeat the burst with all 500 buyers targeting A1. Expect one winner and 499 evidenced conflicts if fully served. Compare with S1 to distinguish demand concentration from request volume. Add small synchronized races below while unrelated ordinary traffic runs. Keep these runs separate from the fixed-count sale.

### R · Recovery after abnormal conditions

For each drill run a time-matched control without the fault. Use the same schedule, seeds, starting data and monitoring. Repeat each drill independently. For R1–R3 establish a stable 180 s baseline at N1 demand, lower it to a documented passing rate if necessary, and continue demand for 300 s after removal. Keep a fixed read probe every second and a distinct-seat purchase and verification every 10 s throughout both arms. Include their cost in the baseline. Preallocate enough inventory and users for all scheduled attempts.

| Drill | Single intervention | Evidence required |
| --- | --- | --- |
| R1 | Add 30 s of seat-map traffic at 1.5× the saturation rate from a separate read-only ramp, then withdraw only the excess | Queue growth and drain, tail latency, missed purchases, continued service on other shows |
| R2 | Interrupt the experiment app for 15 s during active writes, then restore it | Failed connections, in-flight outcomes, first verified purchase and persistence of earlier orders |
| R3 | Stop the experiment PostgreSQL service for 15 s, then restart on the same volume | Connection recovery, worker retries, rollback or commit of in-flight writes, acknowledged history after restart |
| R4 | Stop only the worker before a cohort of pending orders reaches its actual 15-minute deadlines | Correct API projection at expiry, stale physical claims, time until worker-only cleanup finishes |

Record actual fault onset, removal command, readiness, first good read, first verified purchase and full recovery. Time recovery from **removal command** so startup delay counts. Define sustained recovery as the end of three consecutive 30 s windows with at least 95% of baseline journey throughput, read-probe p95 at most 120% of baseline, no unexpected failures, successful purchase probes and no growing backlog. Also report total disruption from onset. If the observation ends first, report a lower bound on recovery time. Check acknowledged writes against durable history even after the service appears healthy.

For R4, create 30 pending one-seat orders for distinct customers in advance and stop all business writes before the first deadline. Read the order, public seat map and raw database on both sides of expiry. GET must show cancellation and availability even if stale claims remain. Restart only the worker 30 s after the last deadline and time the drain to zero expired pending orders and zero stale claims. The control keeps the worker on. In a separate repeat, keep the worker down and try late payment and resale. [Mutations clean up expiry](../../tickets/services.py) even when the requested action is rejected, so these paths need separate trials.

## 4. Correctness independent of performance

At each consistent checkpoint, every seat must be available, validly reserved or sold, with the three counts summing to capacity. Each effective ticket must have one matching claim and each seat at most one effective owner. Count paid and unexpired pending tickets together for the two-ticket customer limit per show. Cancelled history and expired holds confer no rights.

Start with [the existing HTTP scenarios](../../docs/TICKET_RECONCILIATION.md) for a seat race, pending and paid limits, and cancellation with resale. Replay both good and intentionally broken evidence. Add synthetic cases for a missing acknowledgment, wrong refund, unexplained 400 and duplicated request record. Verify the checker catches each before trusting a campaign.

| SRS coverage | Discriminating experiment | Required observation |
| --- | --- | --- |
| RR-11a, RR-03b, RR-10a | Race [A,B] against [B,C] | One complete pair succeeds, the other leaves zero partial orders, tickets or claims |
| RR-06a, RR-07a | One pending or paid seat, then race two more for the same buyer and show | At most two effective tickets combined, with allowance restored after release |
| RR-04a, RR-08a, RR-10b | Simulated failed payment, retry, duplicate pay and cancel, pay racing cancel, then resale | Failure can return HTTP 200 with pending status. One effective payment at most, full refund exactly once if paid then cancelled, historical ticket retained |
| RR-10c, RR-18a/b | Deadline and earlier show-start boundary, before, at and after | Deadline equals the earlier of creation plus 15 minutes and show start. Equality is expired. No payment or sale past the applicable cutoff |
| RR-01c, RR-08b | Known non-owner attempts a read and a mutation in a dedicated negative control | No private data returned, no unauthorized change |

Use dedicated keys and fresh state for each small race. Target 30 verified overlapping trials per race, both idle and under background load. List attempts without overlap separately. Check whether each small history admits a legal ordering respecting completed-before-started operations. Observe intermediate API and database state before cancellation, resale and expiry cleanup. Use the existing injectable service clock for deterministic equality tests, alongside real wall-clock HTTP drills. Seed a near-start show separately because the [standard fixture](../../tickets/experiment_data.py) starts about 30 days out.

**Reconcile every run.** Join the run manifest, client attempts, server traces and independent read-only repeatable-read SQL snapshot. Preserve [the reconciler's](../../scripts/reconcile_tickets.py) original output. Extend evidence with creation and cancellation times, cancellation reason, totals, ticket prices, payment and refund history. Match promises in both directions, including orders without acknowledged creates. Check customer, show, seat set, claims, statuses, timestamps and exact decimal amounts. Recheck after recovery. A final snapshot alone cannot establish every intermediate state.

The current checker accepts a detailed 400 without proving the reason, skips query body checks, marks 5xx as failures and keeps timeouts inconclusive. Add scenario-specific assertions. Classify each uncertain write as committed, absent after drain or unresolved using unique test identities and correlated evidence. Keep the missing client acknowledgment visible in all three cases. Preserve the raw verdict alongside separate service, ledger and evidence verdicts.

## 5. Measurement and analysis

- **Denominators.** Show scheduled, started, completed, timed out, missed and skipped counts by phase. Unexpected request rate is unexpected responses plus transport failures and timeouts divided by sent attempts, counting each once. Classify only a verified expected rejection as a business outcome. Report affected buyers and correct completed journeys per scheduled journey alongside requests/s, verified purchases/s and sold seats/s. Include injected-fault errors in the impact timeline.
- **Timing.** Log scheduled, dispatched and finished times, monotonic durations and UTC correlation timestamps. Show scheduling lag and schedule-to-result latency alongside send-to-result latency to expose queues. Report sample count, p50, p95, p99 and max per route, phase and outcome. Flag sparse tails, show censored timeouts and never drop slow failures from the accounting. Track concurrent in-flight work and queue growth.
- **Telemetry.** Join request IDs to Gunicorn events, transaction spans, SQL counts/time, advisory-lock acquisition wait and hold duration, PostgreSQL waiters, blockers and connections, host and container CPU, memory, I/O, worker cycles and expired backlog. Capture one-second time series and higher-resolution request spans for bursts. Check observer overhead against an uninstrumented control.
- **Replication.** Use five independent seeds for N1, the N2 boundary pair, S1/S2 and optimization comparisons. Use three independent runs for N3 and each paired recovery drill. Randomize arm order within matched seeds. Reset between independent runs. Show each repeat, median and range, and paired differences. Never average percentiles. Treat the run as the independent unit because requests share queues. For comparisons requiring statistical inference, use pilot variability to set the repeat count for a meaningful effect before scoring, then give a 95% interval for paired run differences. Label small samples descriptive. Zero observed defects must include the number of opportunities tested.
- **Audit trail.** Under `artifacts/experiments/<run_id>/` retain the frozen plan, source revision and diff hash, configuration, fixture manifest, seeds, commands, all-traffic timeline, compatible `requests.jsonl` for reconciliation, resource traces, fault events, snapshots, verdicts and checksums. Give each attempt a distinct ID and link retries to the logical operation. Exclude passwords, tokens, cookies and identifying fields from shared evidence. Keep rerun and offline replay instructions with the report.

## 6. Root cause and improvement experiments

[The API](../../tickets/api.py) calls the public show resolver before preview and checkout. [The service](../../tickets/services.py) looks up claims once per seat while holding advisory lock `73140211`. Serialized reads, writes and expiry work share that lock. These are code observations. Which one dominates elapsed time remains open.

| Hypothesis | Test and evidence that could contradict it | Candidate action if supported |
| --- | --- | --- |
| Per-seat SQL extends the critical section | Compare 10, 100 and 500 seats at fixed show count, occupancy fraction and offered rate. Trace SQL count and hold time for show, preview and checkout against catalog. Flat times weaken the explanation. | Batch active claims while retaining the lock. Separately test a lightweight public-show check with full transactional booking validation. |
| Global serialization delays unrelated customers | Compare quiet-show probes with and without a busy show. Relate delays to actual lock waits versus time waiting for a web thread. Low lock waits with saturated app CPU point elsewhere. | Shorten critical sections first. Consider narrower locking only after proving equivalent cross-show, limit, configuration and expiry behavior. |
| Authentication or web concurrency limits service | Compare pre-authenticated and login-inclusive journeys. Vary Gunicorn concurrency alone with fixed database resources. Check CPU, connection pressure and tail latency. | Choose measured worker and connection limits. Test bounded admission if excess concurrency increases errors. |
| Cleanup prolongs recovery | Compare a cohort expiring together against staggered deadlines with the same order count. Measure cleanup time, lock hold and queue drain. | Evaluate expiry query plans, indexing or bounded cleanup while preserving immediate effective expiry. |

For each proposed cause require a reproducible symptom, aligned timing, a competing explanation and a controlled intervention. Change one factor per comparison and replay the same seeded schedules on fresh data. Require the predicted mechanism and buyer outcome to improve together. Recheck all safety cases and recovery controls. If evidence is insufficient, label the cause unconfirmed. Rank changes by customer impact, evidence, effort and regression risk. Give each an owner, target metric, acceptance check and rollback condition.

## 7. Final report contract

1. **One-page decision brief.** Give a verdict per scenario, supported load and duration, first failing point, buyers affected, confirmed violations, unknown outcomes, recovery time and the highest-priority action.
2. **Scope and methods.** Include build and topology, fixture and workload tables, assumptions, SRS mapping, controls, exclusions, run order, measurement limits and deviations.
3. **Capacity and experience.** Plot offered versus achieved demand, verified goodput, latency percentiles and unexpected error rate against load. Mark saturation, queue growth and the measured operating range.
4. **Sale and correctness.** Show the buyer funnel from scheduled attempts to winners, conflicts, technical failures and unknowns. Pair the distribution of winners per seat with the SQL balance and a replayable trace for each anomaly.
5. **Recovery.** Align fault events, request errors, latency, throughput, lock waits, backlog and recovery milestones on one timeline per drill. Include the no-fault comparison and durability check.
6. **Diagnosis and action plan.** Show measured before/after effects by seed, evidence for and against each cause, prioritized fixes, residual risk and retest decisions.
7. **Reproduction appendix.** Index every claim by run ID, metric definition and sanitized source evidence. Include failed runs, raw verifier output, scripts, versions, checksums and exact replay steps.

The first implementation milestone is a single isolated purchase with complete timing, database reconciliation and offline replay, plus a deliberately corrupted copy that fails verification. Scale up only after that evidence path works.
