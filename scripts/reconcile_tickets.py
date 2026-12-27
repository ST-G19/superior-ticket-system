"""Compare recorded HTTP promises with an independent PostgreSQL snapshot."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path


def moment(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.utcoffset() is None:
        raise ValueError("Timestamps must include a UTC offset")
    return parsed


SEAT_TAKEN = "A selected seat is reserved or sold. Please choose again."
LIMIT = "Each customer may hold at most two tickets per show."
EXPIRED = {"Cancelled or expired orders cannot be paid.", "Payment deadline has passed."}


def expected_rejection(row, scenario):
    """The lab and scenario runner consistently request English error messages."""
    reason = row.get("body", {}).get("detail")
    if row["operation"] == "pay":
        return scenario == "expiry" and reason in EXPIRED
    if row["operation"] != "checkout":
        return False
    if scenario == "races":
        journey = row.get("journey", "")
        if journey.startswith("races-pair-"):
            return reason == SEAT_TAKEN
        return journey.startswith(("races-limit-paid-", "races-limit-pending-")) and reason == LIMIT
    if scenario in {"race", "flash", "hot"}:
        return reason == SEAT_TAKEN
    if scenario in {"limit", "limit-held", "limit-paid", "limit-pending"}:
        return reason == LIMIT
    # Pre-scenario evidence has no label. Still reject unknown 400s.
    return scenario is None and reason in {SEAT_TAKEN, LIMIT}


def matches_write(row, order, seats, captured_at, initial=()):
    """Match operation history, not just an order that happens to own these seats."""
    op = row["operation"]
    if op not in {"checkout", "pay", "cancel"}:
        return False
    key = str(order["id"])
    if op == "checkout" and row.get("checkout_key") and row["checkout_key"] != order.get("checkout_key"):
        return False
    if op == "checkout" and key in initial:
        return False
    if (op != "checkout" or row.get("order_id") is not None) and str(row.get("order_id")) != key:
        return False
    if (order["customer_id"] != row["customer_id"] or order["show_id"] != row["show_id"]
            or sorted(seats) != sorted(row["seat_ids"])):
        return False
    when = order.get({"checkout": "created_at", "pay": "paid_at", "cancel": "cancelled_at"}[op])
    # Old generic snapshots lack created_at. They can only suggest a candidate.
    if not when:
        return op == "checkout" and "created_at" not in order
    return moment(row["started_at"]) <= moment(when) <= moment(captured_at)


def reconcile(manifest, requests, snapshot):
    findings = []

    def finding(level, reason, row=None):
        findings.append({"level": level, "reason": reason, **(row or {})})

    run_id = manifest["run_id"]
    if snapshot["run_id"] != run_id or any(r["run_id"] != run_id for r in requests):
        return {"run_id": run_id, "status": "INCONCLUSIVE", "findings": [{"level": "INCONCLUSIVE", "reason": "Run IDs differ"}]}
    scenario = manifest.get("scenario")
    if snapshot.get("unsettled_request_ids"):
        finding("INCONCLUSIVE", "Snapshot may precede pending writes",
                {"request_ids": snapshot["unsettled_request_ids"]})
    now = moment(snapshot["captured_at"])
    starts = {s["id"]: moment(s["starts_at"]) for s in snapshot["shows"]}
    expected_seats = {seat["id"]: show["id"] for show in manifest["shows"] for seat in show["seats"]}
    actual_seats = {seat["id"]: show["id"] for show in snapshot["shows"] for seat in show["seats"]}
    if expected_seats != actual_seats:
        finding("INCONCLUSIVE", "Snapshot seat inventory differs from manifest")
    orders = {str(o["id"]): o for o in snapshot["orders"]}
    tickets = {str(t["id"]): t for t in snapshot["tickets"]}
    if len(orders) != len(snapshot["orders"]) or len(tickets) != len(snapshot["tickets"]):
        finding("FAIL", "Duplicate order or ticket identifiers in snapshot")
    order_seats = defaultdict(list)
    for ticket in tickets.values():
        order_id = str(ticket["order_id"])
        order_seats[order_id].append(ticket["seat_id"])
        if order_id not in orders or expected_seats.get(ticket["seat_id"]) != orders[order_id]["show_id"]:
            finding("FAIL", "Ticket has missing order or wrong show", ticket)
    active = set()
    for key, order in orders.items():
        if order["status"] not in {"pending", "paid", "cancelled"}:
            finding("FAIL", "Unknown order status", order)
        if order["status"] == "paid" or (order["status"] == "pending" and moment(order["deadline"]) > now and starts[order["show_id"]] > now):
            active.add(key)
    occupancy = Counter()
    held = Counter()
    for order_id in active:
        order = orders[order_id]
        selected = order_seats[order_id]
        if not 1 <= len(selected) <= 2 or len(set(selected)) != len(selected):
            finding("FAIL", "Active order must contain one or two distinct tickets", order)
        held[(order["customer_id"], order["show_id"])] += len(selected)
        occupancy.update(selected)
    for seat, count in occupancy.items():
        if count > 1:
            finding("FAIL", "Multiple active tickets promise the same seat", {"seat_id": seat, "count": count})
    for (customer, show), count in held.items():
        if count > 2:
            finding("FAIL", "Customer holds more than two tickets", {"customer_id": customer, "show_id": show, "count": count})
    claim_counts = Counter()
    for claim in snapshot["claims"]:
        ticket = tickets.get(str(claim["ticket_id"]))
        if not ticket or str(ticket["order_id"]) != str(claim["order_id"]) or ticket["seat_id"] != claim["seat_id"]:
            finding("FAIL", "Claim does not match its historical ticket", claim)
        claim_counts[str(claim["ticket_id"])] += 1
    for ticket_id, ticket in tickets.items():
        count = claim_counts[ticket_id]
        order = orders.get(str(ticket["order_id"]))
        if str(ticket["order_id"]) in active and count != 1:
            finding("FAIL", "Active ticket lacks exactly one matching claim", ticket)
        if order and order["status"] == "cancelled" and count:
            finding("FAIL", "Cancelled order still has a claim", ticket)
    initial = {str(o["id"]) for o in manifest.get("initial_orders", [])}
    traced = set(initial)
    identifiers = Counter(r["request_id"] for r in requests)
    promised = defaultdict(set)
    for row in requests:
        if row["operation"] == "checkout" and row.get("http_status") == 201:
            promised[str(row.get("order_id"))].add(row["request_id"])
    for row in requests:
        if identifiers[row["request_id"]] != 1:
            finding("INCONCLUSIVE", "Duplicate request identifier", row)
        if moment(row["finished_at"]) < moment(row["started_at"]) or moment(row["finished_at"]) > now:
            finding("INCONCLUSIVE", "Invalid timing or snapshot taken before request finished", row)
        operation = row["operation"]
        if operation not in {"checkout", "cancel", "pay", "query"}:
            finding("INCONCLUSIVE", "Unknown operation", row)
            continue
        status = row.get("http_status")
        if status is None:
            candidates = []
            if operation == "checkout":
                candidates = sorted(key for key, order in orders.items() if key not in promised
                                    and matches_write(row, order, order_seats[key],
                                                      snapshot["captured_at"], initial))
            traced.update(candidates)
            finding("INCONCLUSIVE", "No HTTP response; possible database orders require investigation", {**row, "candidate_order_ids": candidates})
            continue
        if status >= 500 or status in {401, 403, 404, 422}:
            finding("FAIL", "Unexpected HTTP error for prepared experiment", row)
            continue
        if status == 429 and operation == "checkout" and manifest.get("cap"):
            continue
        if status == 400:
            if not row.get("body", {}).get("detail"):
                finding("INCONCLUSIVE", "Business rejection has no recorded reason", row)
            elif not expected_rejection(row, scenario):
                finding("FAIL", "Unexpected rejection for this operation or scenario", row)
            continue
        expected = 201 if operation == "checkout" else 200
        if status != expected:
            finding("FAIL", "Unexpected HTTP status", row)
            continue
        if operation == "query":
            continue
        key = str(row.get("order_id"))
        order = orders.get(key)
        if not order:
            finding("FAIL", "Successful response has no matching order", row)
            continue
        if operation == "checkout":
            traced.add(key)
            if len(promised[key]) > 1:
                finding("FAIL", "Distinct checkouts returned the same created order", row)
        if order["customer_id"] != row["customer_id"] or order["show_id"] != row["show_id"] or sorted(order_seats[key]) != sorted(row["seat_ids"]):
            finding("FAIL", "Successful response does not match customer, show or seats", row)
        body = row.get("body", {})
        for field in ("customer_id", "show_id"):
            if field in body and body[field] != row[field]:
                finding("FAIL", "Response body identity contradicts request", row)
        if "tickets" in body and sorted(t["seat_id"] for t in body["tickets"]) != sorted(row["seat_ids"]):
            finding("FAIL", "Response body seats contradict request", row)
        if str(body.get("id")) != key:
            finding("FAIL", "Response body order identifier differs from recorded identifier", row)
        if operation == "cancel" and (order["status"] != "cancelled" or body.get("status") != "cancelled"):
            finding("FAIL", "Successful cancellation is absent from ledger or response", row)
        if operation == "pay" and body.get("status") == "paid" and not order.get("paid_at"):
            finding("FAIL", "Successful payment lacks payment history", row)
    for key in orders.keys() - traced:
        finding("FAIL", "Database order has no recorded checkout or timeout", {"order_id": key})
    levels = {f["level"] for f in findings}
    status = "FAIL" if "FAIL" in levels else "INCONCLUSIVE" if "INCONCLUSIVE" in levels else "PASS"
    return {"run_id": run_id, "status": status, "findings": findings,
            "counts": {"orders": len(orders), "effective_tickets": sum(occupancy.values()), "available_seats": sum(occupancy[s] == 0 for s in expected_seats)}}


def database_snapshot(manifest):
    """Read one coherent snapshot without calling application business services."""
    from django.db import connection, transaction

    show_ids = [s["id"] for s in manifest["shows"]]
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SELECT CURRENT_TIMESTAMP")
        now = cursor.fetchone()[0].isoformat()

        def rows(sql):
            cursor.execute(sql, [show_ids])
            return [dict(zip([c.name for c in cursor.description], row)) for row in cursor.fetchall()]

        shows = rows("SELECT id, starts_at FROM tickets_show WHERE id = ANY(%s)")
        seats = rows("SELECT s.id, z.show_id FROM tickets_seat s JOIN tickets_zone z ON s.zone_id=z.id WHERE z.show_id = ANY(%s)")
        for show in shows:
            show["starts_at"] = show["starts_at"].isoformat()
            show["seats"] = [{"id": s["id"]} for s in seats if s["show_id"] == show["id"]]
        orders = rows("SELECT id::text, customer_id, show_id, status, created_at, deadline, paid_at, cancelled_at, refunded_at, refund_amount FROM tickets_order WHERE show_id = ANY(%s)")
        for order in orders:
            for field in ("created_at", "deadline", "paid_at", "cancelled_at", "refunded_at"):
                if order[field] is not None:
                    order[field] = order[field].isoformat()
            if order["refund_amount"] is not None:
                order["refund_amount"] = str(order["refund_amount"])
        tickets = rows("SELECT t.id::text, t.order_id::text, t.seat_id FROM tickets_ticket t JOIN tickets_order o ON t.order_id=o.id WHERE o.show_id = ANY(%s)")
        claims = rows("SELECT c.ticket_id::text, c.order_id::text, c.seat_id FROM tickets_claim c JOIN tickets_order o ON c.order_id=o.id WHERE o.show_id = ANY(%s)")
    return {"run_id": manifest["run_id"], "captured_at": now, "shows": shows, "orders": orders, "tickets": tickets, "claims": claims}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("requests", type=Path)
    parser.add_argument("--snapshot", type=Path, help="Replay a saved snapshot without Django or PostgreSQL")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or args.requests.with_suffix(".report.json")
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        requests = [json.loads(line) for line in args.requests.read_text(encoding="utf-8").splitlines() if line.strip()]
        if args.snapshot:
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        else:
            import os
            import django
            from django.db import DatabaseError
            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "superior.test_environment_settings")
            django.setup()
            try:
                snapshot = database_snapshot(manifest)
            except DatabaseError as exc:
                raise ValueError("Database snapshot unavailable; check test database connection") from exc
            args.requests.with_suffix(".snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        if not requests:
            raise ValueError("No request evidence provided")
        report = reconcile(manifest, requests, snapshot)
    except (ValueError, KeyError, TypeError, AttributeError, OSError) as exc:
        report = {"status": "INCONCLUSIVE", "findings": [{"reason": str(exc)}]}
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{report['status']} {output}")
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
