"""Bounded HTTP contention trials with fresh accounts and seats per case.

Each checkpoint covers one trial. A positive overlap records concurrent client
requests, not necessarily concurrent execution within PostgreSQL.
"""
from concurrent.futures import ThreadPoolExecutor, wait
import random
from threading import Barrier, BrokenBarrierError
import time

from perf.run_01.load_traffic import request, tokens


CASES = ("pair", "limit-pending", "limit-paid", "replay")
OCCUPIED = "A selected seat is reserved or sold. Please choose again."
LIMIT = "Each customer may hold at most two tickets per show."


class TrialError(Exception):
    """Keep the failed trial visible and continue on disjoint keys."""


def run(manifest, scenario, rate, seconds, seed, emit, t0):
    """Run three rounds by default. Stop admitting requests at the time limit."""
    if scenario != "races":
        raise ValueError("Expected races scenario")
    rounds = manifest.get("race_rounds", 3)
    rng = random.Random(seed)
    buyers = list(manifest["customers"])
    rng.shuffle(buyers)
    shows = manifest["shows"]
    inventory = [[s["id"] for s in show["seats"] if s["status"] == "available"] for show in shows]
    for seats in inventory:
        rng.shuffle(seats)
    if not shows or rounds < 1 or len(buyers) < rounds * 6 or any(
        len(seats) < 10 * len(range(i, rounds, len(shows))) for i, seats in enumerate(inventory)
    ):
        raise ValueError("Each round needs six buyers and ten available seats on its assigned show")
    auth = tokens(manifest)
    deadline = t0 + seconds
    time.sleep(max(0, t0 - time.monotonic()))

    def trial(case, index, show, seats, a, b):
        journey = f"races-{case}-{index}"
        pairs, maps = [], []
        reasons = []

        def call(op, buyer, selection, order_id=None, gate=None):
            if gate:
                gate.wait(timeout=5)
            if time.monotonic() >= deadline:
                raise TrialError("Time budget exhausted before dispatch")
            records = []
            body = request(manifest, records.append, t0, op, buyer, auth.get(buyer["id"]) if buyer else None,
                           show, selection, order_id, journey)
            row, = records
            emit(row)
            return row, body

        def race(left, right):
            gate = Barrier(2)
            jobs = [pool.submit(call, *args, gate=gate) for args in (left, right)]
            wait(jobs)
            results = [job.result() for job in jobs]
            rows = [row for row, _ in results]
            overlap = min(r["at"] + r["elapsed_ms"] / 1000 for r in rows) - max(r["at"] for r in rows)
            pairs.append(dict(operation=left[0], request_ids=[r["request_id"] for r in rows],
                              statuses=[r["http_status"] for r in rows],
                              details=[r["body"].get("detail") for r in rows],
                              overlap_ms=round(max(0, overlap) * 1000, 6)))
            if overlap <= 0:
                reasons.append(f"No client overlap for {left[0]}")
            return results

        def expect(result, state):
            row, body = result
            if (not body.get("id") or body["id"] != row["order_id"]
                    or body.get("status") != state or body.get("customer_id") != row["customer_id"]
                    or body.get("show_id") != show["id"]
                    or sorted(t["seat_id"] for t in body["tickets"]) != sorted(row["seat_ids"])):
                raise TrialError(f"Invalid {row['operation']} result, expected {state}")
            return body

        def check_map(expected):
            _, view = call("show", None, [])
            actual = {s["id"]: s["status"] for z in view.get("zones", []) for s in z["seats"]}
            observed = [actual.get(s) for s in seats]
            maps.append(dict(expected=expected, observed=observed))
            if observed != expected:
                raise TrialError("Public seat map disagrees with expected occupancy")

        def contest():
            if case == "pair":
                left, right = ("checkout", a, seats[:2]), ("checkout", b, seats[1:])
                reason = OCCUPIED
            else:
                held = expect(call("checkout", a, seats[:1]), "pending")
                if case == "limit-paid":
                    expect(call("pay", a, seats[:1], held["id"]), "paid")
                left, right = ("checkout", a, seats[1:2]), ("checkout", a, seats[2:])
                reason = LIMIT
            results = race(left, right)
            winners = [r for r in results if r[0]["http_status"] == 201]
            rejected = [r for r, _ in results if r["http_status"] == 400 and r["body"].get("detail") == reason]
            if len(winners) != 1 or len(rejected) != 1:
                raise TrialError("Expected one winner and one rejection: " + reason)
            expect(winners[0], "pending")
            expected = ["reserved" if s in winners[0][0]["seat_ids"] else "available" for s in seats]
            if case != "pair":
                expected[0] = "sold" if case == "limit-paid" else "reserved"
            check_map(expected)

        def replay():
            first = expect(call("checkout", a, seats), "pending")
            key = first["id"]
            pay = ("pay", a, seats, key)
            paid = [expect(result, "paid") for result in race(pay, pay)]
            if not paid[0].get("paid_at") or paid[1]["paid_at"] != paid[0]["paid_at"]:
                raise TrialError("Repeated payment changed payment timestamp")
            check_map(["sold"])
            cancel = ("cancel", a, seats, key)
            cancelled = [expect(result, "cancelled") for result in race(cancel, cancel)]
            if not cancelled[0].get("refunded_at") or any(
                r.get("payment_state") != "refunded" or r["refund_amount"] != first["total"]
                or r["refunded_at"] != cancelled[0]["refunded_at"]
                or r["paid_at"] != paid[0]["paid_at"] for r in cancelled
            ):
                raise TrialError("Repeated cancellation changed refund or payment history")
            check_map(["available"])
            second = expect(call("checkout", b, seats), "pending")
            if second["id"] == key:
                raise TrialError("Resale reused cancelled order")
            expect(call("pay", b, seats, second["id"]), "paid")
            expect(call("query", b, seats, second["id"]), "paid")
            old = expect(call("query", a, seats, key), "cancelled")
            if old["refunded_at"] != cancelled[0]["refunded_at"]:
                raise TrialError("Refund history changed after resale")
            check_map(["sold"])

        try:
            if case == "replay":
                replay()
            else:
                contest()
        except BrokenBarrierError:
            reasons.append("Race dispatch barrier timed out")
        except TrialError as error:
            reasons.append(str(error))
        except (KeyError, TypeError, AttributeError) as error:
            reasons.append(f"Malformed response ({type(error).__name__})")
        emit(dict(operation="checkpoint", run_id=manifest["run_id"], checkpoint=case, journey=journey,
                  at=time.monotonic() - t0, ok=not reasons, reasons=reasons, pairs=pairs, maps=maps,
                  trial=index, show_id=show["id"], seat_ids=seats))

    with ThreadPoolExecutor(max_workers=2) as pool:
        for index in range(rounds):
            ordinal = index % len(shows)
            for case in CASES:
                seats = [inventory[ordinal].pop() for _ in range(1 if case == "replay" else 3)]
                other = buyers.pop() if case in {"pair", "replay"} else None
                trial(case, index, shows[ordinal], seats, buyers.pop(), other)
