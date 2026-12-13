"""Recovery probes. Fault injection is controlled independently on the host."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import random
import time

from perf.run_01.load_traffic import request, tokens


def _wait(when):
    time.sleep(max(0, when - time.monotonic()))


def _matches(body, order_id, customer, show, seat, status):
    return bool(order_id and body.get("id") == order_id and body.get("status") == status
                and body.get("customer_id") == customer["id"] and body.get("show_id") == show["id"]
                and isinstance(body.get("tickets"), list) and len(body["tickets"]) == 1
                and isinstance(body["tickets"][0], dict) and body["tickets"][0].get("seat_id") == seat
                and body.get("payment_state") == ("paid" if status == "paid" else "unpaid"))


def run(manifest, scenario, rate, seconds, seed, emit, t0):
    """Use fixed baseline rates so all interventions have the same control."""
    from django.db import connections

    auth = tokens(manifest)
    connections.close_all()  # No idle driver connections across the DB fault.
    show = manifest["shows"][0]
    customers = list(manifest["customers"])
    random.Random(seed).shuffle(customers)
    seats = [s["id"] for s in show["seats"] if s["status"] == "available"]

    def check(name, ok, **evidence):
        emit(dict(operation="checkpoint", run_id=manifest["run_id"], checkpoint=name,
                  at=time.monotonic() - t0, ok=bool(ok), **evidence))

    def purchase(i, at):
        buyer, seat = customers[i], seats[i]
        name = f"purchase-{i}"
        args = buyer, auth[buyer["id"]], show, [seat]
        created = request(manifest, emit, t0, "checkout", *args, journey=name, scheduled=at)
        key = created.get("id")
        ok = _matches(created, key, buyer, show, seat, "pending")
        if ok:
            paid = request(manifest, emit, t0, "pay", *args, key, name)
            # Even a lost payment response may have committed.
            final = request(manifest, emit, t0, "query", *args, key, name)
            ok = all(_matches(row, key, buyer, show, seat, "paid") for row in (paid, final))
        check("purchase", ok, journey=name, scheduled=at, order_id=key)

    if scenario in {"expiry", "worker"}:
        _wait(t0)
        _expiry(manifest, auth, customers, show, seats, emit, t0, check, scenario)
        return
    if scenario not in {"control", "app", "db", "overload"}:
        raise ValueError(f"Unknown recovery scenario {scenario!r}")
    if min(len(seats), len(customers)) < seconds // 2:
        raise ValueError("Recovery needs a fresh seat and buyer per purchase")

    def read(kind, i, at):
        target = manifest["shows"][1] if kind == "overload" else show
        request(manifest, emit, t0, "show", None, None, target, [],
                journey=f"{kind}-{i}", scheduled=at)

    # Queue by intended start time, never by the completion of prior requests.
    jobs = [(i / 2, read, ("probe", i)) for i in range(int(2 * seconds))]
    jobs += [(1 + 2 * i, purchase, (i,)) for i in range(int(seconds // 2))]
    if scenario == "overload":
        jobs += [(8 + i / rate, read, ("overload", i)) for i in range(round(7 * rate))]
    with ThreadPoolExecutor(max_workers=384) as pool:
        futures = []
        for at, action, args in sorted(jobs, key=lambda job: job[0]):
            _wait(t0 + at)
            futures.append(pool.submit(action, *args, at))
        for future in futures:
            future.result()


def _expiry(manifest, auth, customers, show, seats, emit, t0, check, scenario):
    """Accelerate only the three synthetic reservations, leaving clocks untouched."""
    from django.db import connection, transaction
    from tickets.management.commands.reset_test_data import assert_database_marker, assert_isolated
    from scripts.reconcile_tickets import database_snapshot

    assert_isolated()
    assert_database_marker()
    if len(customers) < 6 or len(seats) < 3:
        raise ValueError("Expiry needs three available seats and six distinct customers")
    ids = []

    def call(i, operation, key=None, resale=False, record=emit):
        buyer = customers[i + (3 if resale else 0)]
        journey = f"expiry-{'resale' if resale else 'hold'}-{i}"
        return request(manifest, record, t0, operation, buyer, auth[buyer["id"]],
                       show, [seats[i]], key, journey)

    for i in range(3):
        body = call(i, "checkout")
        key = body.get("id")
        if not _matches(body, key, customers[i], show, seats[i], "pending"):
            check("expiry_setup", False, buyer=customers[i]["id"])
            return
        ids.append(key)

    with transaction.atomic(), connection.cursor() as cursor:
        assert_database_marker()
        cursor.execute("""
            UPDATE tickets_order
               SET deadline = CURRENT_TIMESTAMP + INTERVAL '4 seconds',
                   created_at = CURRENT_TIMESTAMP + INTERVAL '4 seconds' - INTERVAL '15 minutes'
             WHERE id = ANY(%s::uuid[]) AND show_id = %s AND status = 'pending'
            RETURNING created_at, deadline
        """, [ids, show["id"]])
        changed = cursor.fetchall()
        if len(changed) != 3:
            raise RuntimeError("Expected exactly three new pending orders, rolling back")
    created, deadline = changed[0]
    check("accelerated_holds", True, order_ids=ids, created_at=created.isoformat(),
          deadline=deadline.isoformat())

    def observe(stage, expected_status, expected_seat):
        rows = [call(i, "query", key) for i, key in enumerate(ids)]
        view = request(manifest, emit, t0, "show", None, None, show, [], journey=f"expiry-{stage}")
        visible = {s["id"]: s["status"] for z in view.get("zones", []) for s in z["seats"]}
        statuses = [visible.get(s) for s in seats[:3]]
        valid = all(_matches(row, ids[i], customers[i], show, seats[i], expected_status)
                    for i, row in enumerate(rows))
        snapshot = database_snapshot(manifest)
        orders = [o for o in snapshot["orders"] if o["id"] in ids]
        claims = [c for c in snapshot["claims"] if c["order_id"] in ids]
        unchanged = (len(orders) == 3 and all(o["status"] == "pending" for o in orders)
                     and sorted((c["order_id"], c["seat_id"]) for c in claims) == sorted(zip(ids, seats[:3])))
        check(stage, valid and statuses == [expected_seat] * 3 and unchanged,
              observed_at=snapshot["captured_at"], api_orders=[r.get("status") for r in rows],
              api_seats=statuses, db_orders=orders, db_claims=claims)

    observe("before_deadline", "pending", "reserved")
    time.sleep(max(0, deadline.timestamp() - time.time() + 0.2))
    observe("after_deadline", "cancelled", "available")

    if scenario == "worker":
        _worker_cleanup(ids, check)
        return

    # A rejected mutation also drives cleanup, so observe stale rows before it.
    for i, key in enumerate(ids):
        evidence = []
        call(i, "pay", key, record=evidence.append)
        row, = evidence
        emit(row)
        check("late_payment", row["http_status"] == 400 and row["body"].get("detail") in {
            "Cancelled or expired orders cannot be paid.", "Payment deadline has passed.",
        }, order_id=key, request_id=row["request_id"])
        if i == 0:
            snapshot = database_snapshot(manifest)
            orders = [o for o in snapshot["orders"] if o["id"] in ids]
            claims = [c for c in snapshot["claims"] if c["order_id"] in ids]
            cleaned = len(orders) == 3 and all(o["status"] == "cancelled" and not o["paid_at"] for o in orders)
            check("cleanup_after_first_rejection", cleaned and not claims,
                  observed_at=snapshot["captured_at"], db_orders=orders, db_claims=claims)
    for i in range(3):
        new = call(i, "checkout", resale=True)
        key = new.get("id")
        ok = _matches(new, key, customers[i + 3], show, seats[i], "pending")
        if ok:
            paid = call(i, "pay", key, resale=True)
            final = call(i, "query", key, resale=True)
            ok = all(_matches(row, key, customers[i + 3], show, seats[i], "paid") for row in (paid, final))
        check("resale", ok, order_id=key, previous_order_id=ids[i], seat_id=seats[i])


def _worker_cleanup(ids, check):
    """Time the worker-only recovery from the driver's restart signal."""
    from django.db import connection

    marker = Path("/app/artifacts/restore-worker")
    if marker.exists():
        raise RuntimeError("Stale worker restart marker")
    check("worker_restore_requested", True, order_ids=ids)
    pending = marker.with_suffix(".tmp")
    start = time.monotonic()
    stamp = time.time()
    pending.write_text(str(stamp), encoding="ascii")
    pending.replace(marker)
    last_stale = 0.0
    polls = 0
    while True:
        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT count(*) FILTER (WHERE o.status = 'cancelled'
                           AND o.cancellation_reason = 'expired' AND o.paid_at IS NULL),
                       count(c.id)
                  FROM tickets_order o
                  LEFT JOIN tickets_claim c ON c.order_id = o.id
                 WHERE o.id = ANY(%s::uuid[])
            """, [ids])
            expired, claims = cursor.fetchone()
        polls += 1
        elapsed = time.monotonic() - start
        cleaned = expired == len(ids) and claims == 0
        if cleaned or elapsed >= 30:
            check("worker_cleanup", cleaned, marker_epoch=stamp, polls=polls,
                  latency_s=elapsed if cleaned else None, last_stale_s=last_stale,
                  observed_s=elapsed, expired=expired, remaining_claims=claims)
            return
        last_stale = elapsed
        time.sleep(0.1)
