# Run 01 · Load, correctness and recovery

[Read the pilot report](LOAD_TEST_REPORT.md) or review the [experiment plan](LOAD_TEST_PLAN.md). The PDF and the contents of `evidence/` stay local to this run.

Run the commands below from the repository root. The lab has its own Compose stack, Django settings, Gunicorn entry point, SQL snapshot and explicit test suite. It imports the existing application and reconciliation helpers. The regular server and default pytest suite do not load the experiment.

The `baseline` variant runs the existing booking services with timing instrumentation. The `batch` variant substitutes a single show-level claim query only inside the lab's Gunicorn process. Restarting the normal server never selects this variant.

This pilot applies a three-minute wall-clock limit to each experiment in [the longer design](LOAD_TEST_PLAN.md). Each invocation starts timing before reset. The host stops admission and shuts down the lab at 158 s if the driver is still running. New traffic, response timeouts, queue drain and snapshots all count. A scenario argument in seconds controls the offer window or trial budget. `events.json` contains the measured total. Expiry uses accelerated fixture ages. Long-duration reliability, real customer arrival rates and sustainable capacity remain open questions.

## Design changes

- Use the lab's internal Docker network, no published ports, no ordinary deployment credentials, synthetic customers and the marked disposable test database. Run one coordinator at a time. No operations target the regular Compose project. The network is the measurement boundary. The cached runtime image used here was superior-ticket-test-verify-app:latest (ID 8c532ebeaffd), with PostgreSQL 16 Alpine (ID 667495ca2ac3). Do not reuse existing experiment data.
- The server follows the production Gunicorn worker, thread, timeout and connection-age defaults. It runs instrumented Django code on the test runtime image. The driver mints signed synthetic credentials with the application's helper outside the timed journeys. The server validates every authenticated request. Login cost, the HTML client, TLS, internet latency and real payments are outside this measurement.
- Fresh data per run. Each show has one TWD 1,000 zone. Normal traffic uses exactly 80% browsing, 15% purchase and 5% purchase then cancellation for multiples of 20. Jitter starts within each slot, pause 100–300 ms between steps and never retry. One public catalog readiness request replaces the longer warmup. The five-second socket timeout can be exceeded slightly. Other requests continue to start independently. A started journey can stop early, so request counts vary across identical schedules.
- A group of five different pre-authenticated accounts targets each seat simultaneously. A compressed sale targets 20 of the 100 seats with 100 customers. The remaining seats are intentionally outside the contest. In the hot arm all 100 buyers request A1. In the larger candidate trials 500 buyers target 100 seats over either 10 or 25 seconds. The second schedule is an exploratory follow-up after observing timeouts at 50 attempts/s. Probe a second show once per second including two seconds of lead-in and four seconds of follow-up. The sale schedule is derived from target count and duration. Its rate argument is descriptive.
- The recovery control and interruptions use two seat-map probes per second and one independent checkout, payment and verification every two seconds. Issue the stop command at +8 s and restart at +15 s. Record actual times separately. For overload add six other-show reads per second over the same seven seconds. Keep the probes running after the excess stops. Never reset between fault and observation.
- Recovery milestones use attempts started after the restoration command. Record first successful probe completion and first verified purchase. As a short diagnostic, also record the first three consecutive verified purchases whose intervening read probes all succeed within 500 ms. Require at least eight probes. This exploratory check is sensitive to noise even on a healthy control. It cannot establish the original 90-second stability criterion.
- With the worker offline, create three real reservations. Move their creation and deadline timestamps together in the isolated SQL fixture to place the 15-minute boundary four seconds away. Compare the API projection and physical claims before and after expiry. In one run start only the worker. In the other, observe cleanup by a rejected late payment, then retry the other late payments and resell to new customers.
- For targeted races repeat three rounds with fresh customers and seats. Verify overlapping calls, full seat sets, pending and paid limits, duplicated payments and cancellations, refunds and resale. Capture intermediate seat-map observations. These tests use no background load.
- The only candidate intervention is [batched seat state retrieval](load_candidate.py). The lab entry point swaps the show-details implementation at worker startup and leaves the shared lock, authoritative seat validation, write path and deployed code unchanged.

## Reproduce the campaign

Use a Linux host with Docker Compose, Python 3 and Git. Start from the repository root. Reserve the project name `st26lab` for this campaign and use a fresh output path. The runtime may also use a locally cached build of Dockerfile.test with matching dependencies. The bind mounts supply the current application, scripts and tests.

```bash
set -eu
export LOAD_UID="$(id -u):$(id -g)"
export LOAD_OUT="$(mktemp -d)"
export LOAD_REVISION="$(git rev-parse HEAD)"
export LOAD_IMAGE=st26lab-runtime:local
docker build -t "$LOAD_IMAGE" -f Dockerfile.test .
labcompose() { docker compose --env-file /dev/null -p st26lab -f perf/run_01/compose.load.yaml "$@"; }
labcompose up -d --wait db driver
labcompose exec -T driver python manage.py reset_test_data --check-only --load-stopped
labcompose exec -T driver python manage.py migrate --noinput
echo baseline > "$LOAD_OUT/variant"
labcompose create app worker
python3 -m perf.run_01.load_lab N1 normal 20 1 baseline
python3 -m perf.run_01.load_lab N2 normal 10 4 baseline
python3 -m perf.run_01.load_lab N3 normal 10 4 batch
python3 -m perf.run_01.load_lab N4 normal 20 1 batch
python3 -m perf.run_01.load_lab S1 flash 5 20 baseline
python3 -m perf.run_01.load_lab S2 flash 5 20 batch
python3 -m perf.run_01.load_lab R1 control 40 2 baseline
python3 -m perf.run_01.load_lab R2 app 40 2 baseline
python3 -m perf.run_01.load_lab R3 db 40 2 baseline
python3 -m perf.run_01.load_lab R4 overload 50 6 baseline
python3 -m perf.run_01.load_lab R5 worker 20 1 baseline
python3 -m perf.run_01.load_lab R6 expiry 20 1 baseline
python3 -m perf.run_01.load_lab C1 races 75 1 baseline
python3 -m perf.run_01.load_lab C2 races 75 1 batch
python3 -m perf.run_01.load_lab S3 flash 60 1.66667 baseline
python3 -m perf.run_01.load_lab S4 hot 5 20 baseline
python3 -m perf.run_01.load_lab S5 flash 10 50 batch --targets 100
python3 -m perf.run_01.load_lab N5 normal 10 4 batch --seed 42
python3 -m perf.run_01.load_lab N6 normal 10 4 baseline --seed 42
python3 -m perf.run_01.load_lab N7 normal 40 0.5 baseline
python3 -m perf.run_01.load_lab D1 show 6 1 baseline --seats 10
python3 -m perf.run_01.load_lab D2 show 6 1 baseline --seats 100
python3 -m perf.run_01.load_lab D3 show 6 1 baseline --seats 200
python3 -m perf.run_01.load_lab D4 show 6 1 batch --seats 200
python3 -m perf.run_01.load_lab R7 overload 50 6 batch
labcompose exec -T driver timeout 150s python -m pytest --ds=superior.test_environment_settings --liveserver=127.0.0.1:0 -p no:cacheprovider -q perf/run_01/tests/test_load_audit.py perf/run_01/tests/test_load_candidate.py tests/test_reconciliation.py tests/test_ticket_scenarios.py tests/test_concurrency.py tests/test_api_v1.py tests/test_booking.py
python3 -m perf.run_01.load_lab S6 flash 25 20 batch --targets 100
python3 -m perf.run_01.load_summary "$LOAD_OUT/runs"
python3 -m perf.run_01.load_replay "$LOAD_OUT/runs" > "$LOAD_OUT/replay.jsonl"
labcompose down
```

Use a fresh run name when repeating a scenario. The host runner refuses to overwrite an existing run directory. If interrupted during a fault, verify the lab services before any further trial. The database volume persists after shutdown. Only the sanitized `runs` subtree is suitable for sharing. Keep `experiments` private because reset creates synthetic credentials there.

## Offline checks

Run the audit tests without Docker or a database from the repository root.

```bash
python3 -m unittest discover -s perf/run_01/tests -p test_load_audit.py
```

Generated reports and evidence are excluded from this package. After a campaign, use the run directory to replay the verdicts and the negative controls for the N1 fixture.

```bash
python3 -m perf.run_01.load_replay "$LOAD_OUT/runs"
python3 -m perf.run_01.check_controls "$LOAD_OUT/runs"
python3 -m perf.run_01.load_summary "$LOAD_OUT/runs"
```

The replay checks run IDs, uniqueness, duration, order log completeness and the two saved verdicts. A successful replay reproduces the findings, including failures and inconclusive outcomes. The generic ledger checker treats 5xx as failures and missing HTTP responses as inconclusive. The supplementary checker verifies price, refund, deadline, ticket, customer and seat evidence. Fault checkpoints and controller events provide independent operational outcomes. Client observations are preserved even when a server trace and SQL identify the result.

Each `server.jsonl` row records Django middleware entry, application duration, successful SQL statement count and time, cumulative advisory-lock call time and time to the on-commit callback. Lock acquisition includes database round-trip overhead. Time to the callback approximates the critical section. SQL time overlaps with acquisition time. Do not add the components. In-flight statements ending in a database exception can be missing from the successful statement count. Nearest-rank client percentiles include elapsed waits until timeout and fast connection failures. Inspect the failure counts alongside each percentile.
