# Superior Ticket · Short-run load and correctness report

**13 December 2026 · Build `c56766c` · Isolated PostgreSQL and HTTP trials**

**Decision — hold the baseline for synchronized sales.** In the five-second burst, only three of 20 winning customers received a reservation confirmation. The other 17 would have seen a timeout while their seats remained held. Test the batched seat lookup in staging and make uncertain checkouts recoverable before relying on this build for a launch.

[Protocol and replay guide](README.md) · [Experiment plan](LOAD_TEST_PLAN.md)

The local copy includes `LOAD_TEST_REPORT.pdf` and the `evidence/` directory with `summary.csv`, `replay.jsonl` and `runs.tar.gz`. Git excludes these generated files.

Across **26 trials and 3,387 HTTP attempts**, the longest experiment took **72.53 seconds**. All scheduled arrivals were dispatched in the open-arrival runs. The largest per-run p99 dispatch lag was 5.632 ms. These are observations from short, controlled experiments.

## 1. What was measured

The [original plan](LOAD_TEST_PLAN.md) specifies a longer study. This pilot limits each experiment to three minutes, including fixture reset, start, offered traffic, drain, snapshots and verification. Each run uses a new manifest, 500 synthetic accounts and three shows with 100 seats each unless the seat count is the independent variable. The matrix and adaptations are in the [short-run protocol](README.md). Setup checks caught a test database port mismatch, a scheduler indentation error and a nested transaction issue before scoring. All three were corrected. A ten-second calibration run helped size the contest so slow requests could finish within the cap. Neither setup nor calibration contributes to the results.

- **Runtime.** Shared Linux host with eight visible CPUs and about 30 GiB of memory. Python 3.12.16, Django 5.2.19, Gunicorn 27.0.1 with 2 workers × 2 threads, PostgreSQL 16.13, psycopg 3.3.9, debug off, five-second worker loop. A separate load container issued real HTTP requests on an internal Docker network. The deployment and its volumes were outside the experiment.
- **Normal demand.** Synthetic 80% browse, 15% buy and 5% buy then cancel. New journeys started independently of response times. Authentication was prepared in advance and real bearer validation remained active. A five-second client socket timeout bounded waits. No automatic retries.
- **Interpretation.** The SRS sets strict business rules but no quantitative capacity target. Provisional screening budgets are read p95 ≤500 ms, write p95 ≤1,000 ms, unexpected errors ≤0.5% and at least 99% of scheduled journeys correct. The sale budget is checkout p95 ≤2,000 ms, all winners confirmed and zero technical failures. An attempted request's elapsed time includes time spent waiting until timeout. The true completion time may be longer.
- **Evidence.** Two independent views of each run are the client log and a read-only repeatable-read SQL snapshot. Server request IDs provide a third view of the path between them. Expected conflicts are counted separately. One unexpected response, timeout or transport failure contributes one error, with all sent HTTP requests as the denominator. Aborted paths do not issue their remaining calls. The tables show completed journeys alongside request errors.

## 2. Normal demand

| Run | Build | Starts/s × window | Journeys complete | Unexpected / sent | Worst read p95 ms | Worst write p95 ms | Active seats |
| --- | --- | --- | --- | --- | --- | --- | --- |
| N7 | baseline | 0.5 × 40 s | 20/20 | 0/78 (0.0%) | 392 | 562 | 3 |
| N1 | baseline | 1.0 × 20 s | 20/20 | 0/78 (0.0%) | 619 | 779 | 3 |
| N4 | batch | 1.0 × 20 s | 20/20 | 0/78 (0.0%) | 33 | 65 | 3 |
| N2 | baseline | 4.0 × 10 s | 27/40 | 13/139 (9.4%) | 5006 | 5006 | 6 |
| N3 | batch | 4.0 × 10 s | 40/40 | 0/156 (0.0%) | 502 | 73 | 6 |
| N5 | batch | 4.0 × 10 s | 40/40 | 0/156 (0.0%) | 81 | 70 | 6 |
| N6 | baseline | 4.0 × 10 s | 40/40 | 0/156 (0.0%) | 4588 | 4076 | 6 |

**Capacity screen.** At 0.5 journeys/s the baseline met all pilot budgets in one 40-second run. At 1/s the seat-map p95 reached 610 ms despite all 20 journeys succeeding. These two observations bracket a target crossing. Additional repetitions are needed to estimate a sustainable limit. A single journey typically issues several HTTP calls. The table uses the slowest route's p95 within each class, including the read-only checkout preview under the read budget.

**Paired intervention.** At 4/s, N2 and N3 used seed 26. The baseline completed 27 of 40 journeys with 13 HTTP timeouts. The batched version completed 40 of 40 without a timeout. With seed 42 and reverse order, N5 and N6 both completed all 40. Overall attempt p95 was 49 ms on the candidate versus 4,115 ms on the baseline. N3 still missed the provisional read budget by 2 ms on a preview. With eight preview samples, nearest-rank p95 is the maximum. The baseline showed severe latency in both pairs. The exact error rate varied across runs.

**Buyer outcome.** In N1 and N4 each build created four tickets, paid for all four, refunded one and retained three valid claims. Each recorded TWD 4,000 gross, TWD 1,000 refunded and TWD 3,000 net. Both four-per-second batch trials recorded eight paid orders, two full refunds and six valid claims.

## 3. Sale under contention

| Run | Build | Buyers | Window s | Confirmed | Conflict | No reply | SQL wins | Checkout p95 ms | Last allocation s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| S3 | baseline | 100 | 60 | 20 | 80 | 0 | 20 | 2397 | 58.214 |
| S1 | baseline | 100 | 5 | 3 | 9 | 88 | 20 | 5009 | 32.554 |
| S2 | batch | 100 | 5 | 20 | 80 | 0 | 20 | 219 | 4.82 |
| S4 | baseline | 100 | 5 | 1 | 15 | 84 | 1 | 5008 | 1.093 |
| S5 | batch | 500 | 10 | 92 | 321 | 87 | 100 | 5007 | 15.167 |
| S6 | batch | 500 | 25 | 100 | 400 | 0 | 100 | 177 | 24.818 |

Only checkout responses appear above. The logs also contain separate seat-map probes of a different show. Last allocation is the time from first checkout dispatch to the final order creation timestamp. It includes work still queued after clients gave up. All sale orders remained pending for reconciliation.

- **Same 100 customers, 20 seats.** In S3 the baseline gave all 100 customers a definitive answer when arrivals were spread across 60 s. Checkout p95 still exceeded two seconds. Compressing arrivals into five seconds in S1 caused 88 checkout timeouts. Of these, 17 produced orders and 71 did not. The server recorded 20 wins and 80 conflicts. Eight of 11 unrelated probes timed out.
- **Same five-second burst, one code change.** S2 returned 20 wins, 80 specific conflicts and no timeouts. Its checkout p95 fell to 219 ms and the last reservation arrived after 4.82 s instead of 32.55 s. All 11 unrelated probes succeeded.
- **One target seat.** In S4, all 100 customers attempted A1. The server produced one win and 99 conflicts. Only the winner and 15 losing buyers received answers. Scarcity explains the conflicts. It does not explain the 84 missing checkout replies.
- **Larger candidate-only challenge.** In S5, all 100 seats were allocated, but eight winners timed out. At 50 attempts/s, mean critical-section time of 30.25 ms per checkout implied about 1.51 seconds of serialized work per second of offered traffic, even before probes. This explains why a queue could grow despite the faster query. With the same 500 buyers spread over 25 s, S6 delivered 100 confirmations and 400 verified conflicts with zero timeouts. Checkout p95 fell from 5,007 to 177 ms. Use 20 attempts/s as the initial setting in a controlled admission test. A production limit requires more evidence. The unoptimized 500-customer test was omitted because pilot service times left insufficient margin for a full queue drain within three minutes.

## 4. Diagnosis

[Show details](../../tickets/services.py) calls the database once per seat to find active occupancy, inside advisory lock `73140211`. [The API](../../tickets/api.py) resolves the public show for both preview and checkout. A purchase journey can therefore repeat the map work three times. Reads of unrelated shows and writes share the same lock. Occupied seats still incur the lookup cost before rejection.

**Intervention.** The [lab-only candidate](load_candidate.py) gets effective claim states for the show in a single query. It retains the same lock, expiry rules, price logic, order creation and claim constraints. Gunicorn restarts between runs with the candidate enabled only for the batch arm. The production implementation was left unchanged.

| Run | Build | Seats/show | Reads | SQL/map | Mean hold ms | Map p95 ms |
| --- | --- | --- | --- | --- | --- | --- |
| D1 | baseline | 10 | 6 | 20 | 42.3 | 496 |
| D2 | baseline | 100 | 6 | 110 | 290.5 | 754 |
| D3 | baseline | 200 | 6 | 210 | 637.1 | 1126 |
| D4 | batch | 200 | 6 | 11 | 16.7 | 474 |

D1–D4 each include the first measured seat-map request after startup and five subsequent reads. With only six observations, the p95 is the slowest read. At 200 seats the median fell from 616 to 23 ms and the mean hold estimate fell from 637 to 17 ms.

On the 100-seat mixed runs the seat-map query count fell from 110 to 11 and successful checkout from 124 to 25. On S1 and S2, checkout lock acquisition fell from a mean 1,027 ms to 55 ms. The mean hold estimate fell from 338 to 31 ms. These measurements include all matched server traces, including client timeouts. Acquisition time includes database round trips. The hold estimate includes commit overhead.

**A buyer-visible failure reconstructed.** In N2, request `1c1c331908234eef8486d2e3fc86f6a9` started at 14:58:52.471 UTC. Django middleware entry came about 4.15 s later. The server spent 948 ms in advisory-lock calls. The client timed out at 14:58:57.478. PostgreSQL recorded the order creation timestamp at 14:58:57.850, about 372 ms later, and the server recorded HTTP 201. The snapshot contained exactly one matching pending order, `3e48c13a-8a95-4f29-987e-72247f3b9969`. The order timestamp is sampled inside the transaction. It does not give the exact commit instant.

The evidence supports per-seat work inside a shared critical section as a major cause. Waiting before Django entry is consistent with a request backlog. That interval includes connection and dispatch time, so it cannot all be attributed to Gunicorn. The experiment did not vary lock scope, CPU, authentication or worker count. Their independent effects remain unquantified.

## 5. Recovery and durability

| Run | Drill | HTTP errors | Verified purchases | First read s | First purchase s | Short stable s |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | control / baseline | 0/140 | 20/20 | 0.31 | 0.9 | 9.0 |
| R2 | app / baseline | 20/132 | 15/20 | 2.46 | 6.65 | Unobserved |
| R3 | db / baseline | 19/132 | 16/20 | 0.91 | 3.34 | Unobserved |
| R4 | overload / baseline | 122/177 | 4/25 | 35.84 | Unobserved | Unobserved |
| R7 | overload / batch | 0/217 | 25/25 | 0.02 | 0.09 | 4.09 |

Each drill attempted a purchase every two seconds and probed available seats twice a second. Timing starts at the restore command or withdrawal of excess traffic. The control uses +15 s as a reference. The short stability check requires three consecutive verified purchases and at least eight intervening successful probes all within 500 ms. It is stricter than a single successful read and much shorter than the full protocol. A missing milestone is censored at the end of observation.

- **R2, application interruption.** Sixteen paid orders survived. One buyer completed payment but missed the verification read. Four checkouts without responses produced no order. The 15 fully verified purchases therefore undercount paid orders by one.
- **R3, database interruption.** PostgreSQL restarted on the existing volume. There were 19 HTTP 500s, including four failed checkouts. None of the four created orders. The raw ledger checker correctly flags unexpected HTTP responses as FAIL. All 16 acknowledged purchases were present after recovery. Neither interruption demonstrated the short stability target.
- **R4, seven seconds of excess demand.** Just 42 additional reads on another show produced a prolonged backlog. Twenty checkouts and one payment timed out despite taking effect. The first successful post-burst read completed 35.84 s after the burst, during drain. None of the purchase probes starting after the burst verified before the trial ended. R7 replayed the same schedule with batching. All 25 purchases verified and all 217 HTTP attempts succeeded. The first verified purchase completed 0.09 s after withdrawal, and the short stability check was satisfied at 4.09 s. This run avoided the disruption altogether.
- **R5 and R6, worker offline.** Both accelerated expiry runs showed three available seats and cancelled order projections while PostgreSQL still had three pending orders and stale claims. In R5 all three cleared between 1.93 and 2.04 s after the worker restart signal. In R6 the first rejected late payment cleared the backlog while the worker remained offline. All three late payments were rejected, and three new customers successfully purchased those seats.

## 6. Correctness review

**No confirmed oversale, partial basket, excess holding, lost acknowledged order or duplicate refund was found in these trials.** A clean SQL snapshot does not establish what every buyer saw.

| Check | Evidence and scope |
| --- | --- |
| C1 baseline and C2 candidate | 12 passing scenario checkpoints per build, with 15 overlapping client request pairs per build. Each run had 21 historical orders, 24 historical tickets, 21 active claims and exactly nine verified rejections. |
| Seats and limits | In each round [A,B] versus [B,C] had one complete winner. A buyer starting with one pending or paid ticket obtained only one additional seat. Intermediate public maps matched the outcome. |
| Repeated payment and cancellation | Timestamps remained unchanged on repeated calls. Each build recorded TWD 9,000 gross, TWD 3,000 refunded and TWD 6,000 net, with successful resale and preserved history. |
| Checker controls | On copies of N1, removing a claim failed the ledger check. A wrong refund and unexplained 400 failed the supplementary check. Removing a response made both checks inconclusive. See `evidence/controls.txt` locally. |

The raw reconciler returned 19 PASS, six INCONCLUSIVE and one FAIL. The seven exceptions are retained below. The last two columns describe writes lacking a successful client response, classified by matching buyer, show, full seat set and action history. The two columns exclude failed reads. An absent effect after drain cannot be equated with a rejection communicated to the customer.

| Run | Raw ledger | Extra checks | HTTP attempts | Server matches | Missing write reply, effect present | Missing write reply, effect absent |
| --- | --- | --- | --- | --- | --- | --- |
| N2 | INCONCLUSIVE | INCONCLUSIVE | 139 | 139 | 1 | 0 |
| R2 | INCONCLUSIVE | INCONCLUSIVE | 132 | 112 | 0 | 4 |
| R3 | FAIL | INCONCLUSIVE | 132 | 132 | 0 | 4 |
| R4 | INCONCLUSIVE | INCONCLUSIVE | 177 | 177 | 21 | 0 |
| S1 | INCONCLUSIVE | INCONCLUSIVE | 111 | 111 | 17 | 71 |
| S4 | INCONCLUSIVE | INCONCLUSIVE | 111 | 111 | 0 | 84 |
| S5 | INCONCLUSIVE | INCONCLUSIVE | 516 | 516 | 8 | 79 |

All 68 focused regression tests passed. The 10 warnings concern the missing static-files directory in the test runtime. These HTTP measurements cover JSON endpoints only. The local evidence directory includes test output in `pytest.txt` and checksums in `SHA256SUMS`. Replaying the logs reproduces each raw verdict. A successful replay can reproduce a failed experiment.

## 7. Improvement plan and release gates

| Priority | Owner and action | Acceptance and rollback |
| --- | --- | --- |
| P0 | Application lead · integrate the batched claim query behind a reversible setting. Retain transactional seat validation. | Reproduce constant SQL count for fixed zone count. Rerun normal, contention, expiration and recovery arms. Revert immediately on a seat-state mismatch, lost write, refund error or worse tail latency. |
| P0 | API and client leads · persist an idempotency key with customer, request fingerprint and order result under a uniqueness constraint. Add an authenticated status lookup and a pending-confirmation screen. | Drop responses around commit, retry the same key concurrently and verify one order and the original response. Reject a different payload under the same key. Disable automated retry until this is verified. |
| P1 | Operations lead · bound admission when queues approach the client deadline. Surface explicit backpressure and monitor schedule lag, queue age, advisory-lock time and unacknowledged reservations. | At the burst rate, bound time in queue, retain useful purchase throughput and preserve unrelated reads. Keep throttled customers visible in the denominator. Revert if goodput falls without reducing buyer impact. |
| P1 | Reliability lead · repeat app, database and worker drills with the candidate and service readiness checks that include a real purchase probe. | Require three sustained 30 s recovery windows from the original design and zero lost acknowledged changes. Retain the previous release configuration for rollback. |
| P2 | Database lead · investigate narrower locking only if the batched build still saturates. | Require a consistent lock ordering and repeat cross-show, configuration, competing basket, limit and expiry races. Preserve the current lock until equivalence is demonstrated. |

## 8. Confidence and limits

The runs are descriptive. They identify observed failures and test a specific change. They do not establish a maximum sustainable rate, long-run memory behavior, availability, or universal safety. Small route samples make p95 and p99 sensitive to single observations. There was no independent generator stress calibration, production traffic trace, dedicated CPU reservation, host resource time series or instrumentation-overhead control. Client scheduling lag and per-request SQL spans support diagnosis within this lab. The two builds followed the same seeded schedules, but different early exits change downstream request counts.

The campaign omits full login cost, browser rendering, real payments, internet effects, actual 15-minute waits, a 40-minute soak and the original five-seed confirmation matrix. Failures in the raw verifier are preserved. Missing acknowledgments remain service failures even when database reconciliation resolves the eventual order state. Before committing to a capacity figure, repeat the measured boundary with realistic traffic, independent hosts, adequate inventory and longer steady periods.
