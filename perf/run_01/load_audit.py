"""Offline checks supplementary to reconcile_tickets for the fixed-price load fixtures.

Use the extended, drained SQL snapshot. The generic reconciliation report remains
authoritative for claims, ownership limits, inventory and unmatched checkouts.
"""
from collections import Counter, defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from scripts.reconcile_tickets import expected_rejection, moment


def _money(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Non-finite amount")
    return amount


def _same_time(api, sql):
    # The HTTP serializer truncates fractions to milliseconds, SQL preserves µs.
    if not api or not sql:
        return api is None and sql is None
    delta = moment(sql) - moment(api)
    return timedelta(0) <= delta < timedelta(milliseconds=1)


def _check_history(order, tickets, show_start, fail):
    created = moment(order["created_at"])
    deadline = moment(order["deadline"])
    if created >= show_start or deadline != min(created + timedelta(minutes=15), show_start):
        fail("Invalid creation time or payment deadline")
    paid = order["paid_at"] and moment(order["paid_at"])
    cancelled = order["cancelled_at"] and moment(order["cancelled_at"])
    if paid and not created <= paid < deadline:
        fail("Payment outside reservation interval")
    expected = "cancelled" if cancelled else "paid" if paid else "pending"
    if order["status"] != expected or bool(order["cancellation_reason"]) != bool(cancelled):
        fail("Order state disagrees with payment or cancellation history")
    if cancelled and cancelled < (paid or created):
        fail("Cancellation precedes creation or payment")
    if order["cancellation_reason"] == "expired" and (paid or not cancelled or cancelled < deadline):
        fail("Invalid expiry")
    if paid and cancelled:
        if (not order["refunded_at"] or moment(order["refunded_at"]) != cancelled
                or order["refund_amount"] is None or _money(order["refund_amount"]) != _money(order["total"])):
            fail("Paid cancellation lacks full simultaneous refund")
    elif order["refunded_at"] is not None or order["refund_amount"] is not None:
        fail("Refund without paid cancellation")
    prices = [_money(t["unit_price"]) for t in tickets]
    if (len(prices) not in (1, 2) or any(p != 1000 for p in prices)
            or _money(order["subtotal"]) != sum(prices) or _money(order["discount"]) != 0
            or _money(order["total"]) != sum(prices)):
        fail("Unexpected ticket count, price or total for fixed-price fixture")


def _check_response(row, order, tickets, scenario, fail):
    body = row["body"]
    if (str(body.get("id")) != str(order["id"])
            or any(body.get(k) != order[k] or row[k] != order[k] for k in ("customer_id", "show_id"))
            or sorted(row["seat_ids"]) != sorted(t["seat_id"] for t in tickets)):
        fail("Wrong order, customer, show or seats")
    def ticket_keys(items):
        return sorted((str(t["id"]), t["seat_id"], _money(t["unit_price"])) for t in items)
    if ticket_keys(body["tickets"]) != ticket_keys(tickets):
        fail("Ticket details differ from SQL")
    if any(_money(body[k]) != _money(order[k]) for k in ("subtotal", "discount", "total")):
        fail("Response amounts differ from SQL")
    # Only the expiry drill backdates the three holds after their initial 201s.
    accelerated = (scenario in {"expiry", "worker"} and row["operation"] == "checkout"
                   and row.get("journey", "").startswith("expiry-hold-"))
    if accelerated:
        original = moment(body["created_at"])
        if (moment(body["deadline"]) != original + timedelta(minutes=15)
                or original < moment(row["started_at"]) - timedelta(milliseconds=1)
                or original > moment(row["finished_at"]) or original <= moment(order["created_at"])):
            fail("Invalid original expiry checkout timestamps")
    elif any(not _same_time(body[k], order[k]) for k in ("created_at", "deadline")):
        fail("Reservation timestamps differ from SQL")

    state = body["status"]
    expected = {"checkout": "pending", "pay": "paid", "cancel": "cancelled"}.get(row["operation"])
    if expected and state != expected and not (scenario == "races" and expected == "paid" and state == "pending"):
        fail("Unexpected result state for operation")
    # A read may overlap another transition. Require a state possible at some
    # time during this request, including projected expiry before worker cleanup.
    start, end = moment(row["started_at"]), moment(row["finished_at"])
    paid = order["paid_at"] and moment(order["paid_at"])
    closed = order["cancelled_at"] and moment(order["cancelled_at"])
    if not paid:
        closed = min(closed or moment(order["deadline"]), moment(order["deadline"]))
    possible = (
        (state == "pending" and (not paid or start < paid) and (not closed or start < closed))
        or (state == "paid" and paid and paid <= end and (not closed or start < closed))
        or (state == "cancelled" and closed and closed <= end)
    )
    if not possible or end < moment(order["created_at"]):
        fail("Response state inconsistent with request interval")
    was_paid = state != "pending" and bool(paid)
    refunded = state == "cancelled" and was_paid
    if body["payment_state"] != ("refunded" if refunded else "paid" if was_paid else "unpaid"):
        fail("Wrong payment state")
    if not _same_time(body["paid_at"], order["paid_at"] if was_paid else None):
        fail("Wrong payment timestamp")
    if not _same_time(body["refunded_at"], order["refunded_at"] if refunded else None):
        fail("Wrong refund timestamp")
    if (body["refund_amount"] is not None) != refunded or (refunded and _money(body["refund_amount"]) != _money(order["total"])):
        fail("Wrong refund amount")
    if state == "cancelled":
        reason = order["cancellation_reason"] or "expired"
        times = [order["cancelled_at"]]
        if reason == "expired":
            times.append(order["deadline"])
        if body["cancellation_reason"] != reason or not body["cancelled_at"] or not any(
                _same_time(body["cancelled_at"], t) for t in times):
            fail("Wrong cancellation history")
    elif body.get("cancelled_at") or body.get("cancellation_reason"):
        fail("Live response carries cancellation history")


def _sale(manifest, checkouts, snapshot, scenario, counts, finding):
    show = manifest["shows"][0]
    hot = scenario == "hot"
    size = manifest.get("contest_seats", 100)
    if not isinstance(size, int) or not 1 <= size <= len(show["seats"]):
        raise ValueError("Invalid contest size")
    participants = size * 5
    targets = {s["id"] for s in show["seats"][:size] if not hot or s["name"] == "A1"}
    attempts, wins, uncertain = Counter(), Counter(), Counter()
    buyers = set()
    for row in checkouts:
        buyers.add(row["customer_id"])
        if row["show_id"] != show["id"] or len(row["seat_ids"]) != 1:
            finding("INCONCLUSIVE", "Invalid sale assignment", request_id=row["request_id"])
            continue
        seat = row["seat_ids"][0]
        attempts[seat] += 1
        if row["http_status"] == 201:
            wins[seat] += 1
        elif row["http_status"] != 400:
            uncertain[seat] += 1
    if (len(buyers) != participants or len(targets) != (1 if hot else size)
            or attempts != Counter({seat: participants if hot else 5 for seat in targets})):
        finding("INCONCLUSIVE", "Incomplete sale or wrong buyer/seat allocation")
    created = {str(o["id"]): moment(o["created_at"]) for o in snapshot["orders"]}
    allocated = {t["seat_id"]: created[str(t["order_id"])] for t in snapshot["tickets"]}
    for row in checkouts:
        if row["http_status"] == 400 and len(row["seat_ids"]) == 1:
            seat = row["seat_ids"][0]
            if seat not in allocated or allocated[seat] > moment(row["finished_at"]):
                finding("FAIL", "Conflict before seat allocation", request_id=row["request_id"])
    durable = Counter(t["seat_id"] for t in snapshot["tickets"])
    counts.update(targets=len(targets), acknowledged_wins=sum(wins.values()),
                  durable_wins=sum(durable.values()), unallocated=len(targets - durable.keys()))
    if durable.keys() - targets or any(o["status"] != "pending" for o in snapshot["orders"]):
        finding("FAIL", "Sale produced unrelated or non-pending orders")
    for seat in targets:
        if wins[seat] > 1 or durable[seat] > 1 or wins[seat] > durable[seat]:
            finding("FAIL", "Multiple winners or lost acknowledged reservation", seat_id=seat)
        elif wins[seat] == 0 and not uncertain[seat] and attempts[seat]:
            finding("FAIL", "No winner despite completed contest", seat_id=seat)


def _expiry(rows, orders, checkpoints, scenario, finding):
    cohorts = defaultdict(dict)
    late = set()
    for row in rows:
        if row["operation"] == "pay" and row["http_status"] == 400:
            late.add(str(row["order_id"]))
        if row["operation"] != "checkout" or row["http_status"] != 201:
            continue
        key = str(row["order_id"])
        group = "hold" if row.get("journey", "").startswith("expiry-hold-") else "resale"
        cohorts[group][tuple(row["seat_ids"])] = key
    holds, resales = cohorts["hold"], cohorts["resale"]
    if len(holds) != 3 or (scenario == "expiry" and (holds.keys() != resales.keys() or late != set(holds.values()))):
        finding("INCONCLUSIVE", "Missing expiry cohort, late payment or resale")
        return
    for check in checkpoints:
        if check.get("checkpoint") == "accelerated_holds":
            if set(check["order_ids"]) != set(holds.values()) or any(
                    moment(orders[key][field]) != moment(check[field])
                    for key in holds.values() for field in ("created_at", "deadline")):
                finding("FAIL", "Accelerated timestamps differ from recorded intervention")
    for seat, key in holds.items():
        old = orders[key]
        if old["status"] != "cancelled" or old["cancellation_reason"] != "expired":
            finding("FAIL", "Expired order was not cleaned up", order_id=key)
        if scenario == "worker":
            continue
        new = orders[resales[seat]]
        if (new["status"] != "paid" or new["customer_id"] == old["customer_id"]
                or moment(new["created_at"]) < moment(old["deadline"])):
            finding("FAIL", "Invalid post-expiry resale", order_id=key)


def audit(manifest, rows, snapshot, scenario):
    """Return bounded examples and exact totals, without accessing a running service."""
    counts = Counter()
    examples = defaultdict(list)
    gross = refunded = Decimal("0.00")

    def finding(level, reason, **ids):
        counts[level.lower()] += 1
        if len(examples[level]) < 10:
            examples[level].append(dict(level=level, reason=reason, **ids))

    try:
        if snapshot.get("unsettled_request_ids"):
            finding("INCONCLUSIVE", "Snapshot may precede pending writes")
        rows = list(rows)
        checkpoints = [r for r in rows if r.get("operation") == "checkpoint"]
        rows = [r for r in rows if r.get("operation") in {"checkout", "pay", "cancel", "query"}]
        counts["attempts"] = len(rows)
        if snapshot["run_id"] != manifest["run_id"] or any(r["run_id"] != manifest["run_id"] for r in rows):
            raise ValueError("Run mismatch")
        if len({r["request_id"] for r in rows}) != len(rows):
            finding("INCONCLUSIVE", "Duplicate request IDs")
        if not rows and scenario != "show":
            finding("INCONCLUSIVE", "No order attempts")
        starts = {s["id"]: moment(s["starts_at"]) for s in snapshot["shows"]}
        orders = {str(o["id"]): o for o in snapshot["orders"]}
        tickets = defaultdict(list)
        for ticket in snapshot["tickets"]:
            tickets[str(ticket["order_id"])].append(ticket)
        counts.update(orders=len(orders), tickets=len(snapshot["tickets"]), claims=len(snapshot["claims"]))
        for key, order in orders.items():
            _check_history(order, tickets[key], starts[order["show_id"]],
                           lambda reason: finding("FAIL", reason, order_id=key))
            counts[order["status"]] += 1
            if order["paid_at"]:
                gross += _money(order["total"])
            if order["refund_amount"] is not None:
                refunded += _money(order["refund_amount"])
                counts["refunds"] += 1

        for row in rows:
            status, op = row["http_status"], row["operation"]
            order = orders.get(str(row["order_id"]))
            rid = row["request_id"]
            if op == 'checkout' and manifest.get('keyed'):
                key = row.get('checkout_key')
                if not key or (status == 201 and (not order or order.get('checkout_key') != key)):
                    finding("FAIL", "Missing or inconsistent checkout key", request_id=rid)
            if status == 429 and op == 'checkout' and manifest.get('cap'):
                counts["admission_rejections"] += 1
                continue
            if status is None or status >= 500:
                counts["missing_success_response"] += 1
                if op != "query":
                    counts["uncertain_writes"] += 1
                finding("INCONCLUSIVE", "Transport failure or server error", request_id=rid)
            elif status == 400:
                detail = row["body"].get("detail", "")
                if (scenario in {"flash", "hot"} and op == "checkout" and
                        detail == "A selected seat is reserved or sold. Please choose again."):
                    counts["seat_conflicts"] += 1
                elif (scenario == "expiry" and op == "pay" and detail in {
                          "Cancelled or expired orders cannot be paid.", "Payment deadline has passed.",
                      } and order
                      and order["cancellation_reason"] == "expired" and not order["paid_at"]
                      and moment(order["deadline"]) <= moment(row["finished_at"])):
                    counts["expired_payments_rejected"] += 1
                elif scenario == "races" and expected_rejection(row, scenario):
                    counts["race_rejections_for_review"] += 1
                else:
                    finding("FAIL", "Unexpected business rejection", request_id=rid)
            elif status != (201 if op == "checkout" else 200) or not order:
                finding("FAIL", "Unexpected status or missing order", request_id=rid)
            else:
                _check_response(row, order, tickets[str(order["id"])], scenario,
                                lambda reason: finding("FAIL", reason, request_id=rid))
        if scenario in {"expiry", "worker"}:
            _expiry(rows, orders, checkpoints, scenario, finding)
        if scenario in {"flash", "hot"}:
            _sale(manifest, [r for r in rows if r["operation"] == "checkout"], snapshot, scenario, counts, finding)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, InvalidOperation) as error:
        finding("INCONCLUSIVE", "Incomplete or malformed evidence: " + type(error).__name__)

    return {
        "status": "FAIL" if counts["fail"] else "INCONCLUSIVE" if counts["inconclusive"] else "PASS",
        "findings": examples["FAIL"] + examples["INCONCLUSIVE"],
        "counts": dict(counts),
        "money": {"gross_paid": str(gross), "refunded": str(refunded), "net_paid": str(gross - refunded)},
    }
