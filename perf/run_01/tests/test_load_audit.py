"""Offline acceptance cases for the load evidence checker."""
from copy import deepcopy
from unittest import TestCase

from perf.run_01.load_audit import audit


def stamp(seconds):
    return f"2030-01-01T00:{seconds // 60:02}:{seconds % 60:02}+00:00"


def fixture():
    show = {"id": 1, "starts_at": stamp(1800), "seats": [{"id": n, "name": f"A{n}"} for n in range(1, 101)]}
    manifest = {"run_id": "test", "shows": [show]}
    order = {
        "id": "x", "customer_id": 1, "show_id": 1, "created_at": stamp(1), "deadline": stamp(901),
        "paid_at": None, "cancelled_at": None, "cancellation_reason": "", "status": "pending",
        "subtotal": "1000.00", "discount": "0.00", "total": "1000.00", "refund_amount": None, "refunded_at": None,
    }
    ticket = {"id": "t", "order_id": "x", "seat_id": 1, "unit_price": "1000.00"}
    row = {
        "run_id": "test", "request_id": "one", "operation": "checkout", "http_status": 201,
        "order_id": "x", "show_id": 1, "customer_id": 1, "seat_ids": [1],
        "started_at": stamp(0), "finished_at": stamp(2),
        "body": {**order, "payment_state": "unpaid", "tickets": [ticket.copy()]},
    }
    snapshot = {**manifest, "orders": [order], "tickets": [ticket], "claims": [{"ticket_id": "t", "seat_id": 1, "order_id": "x"}]}
    return manifest, [row], snapshot


class LoadAuditTests(TestCase):
    def test_fixed_price_and_deadline(self):
        manifest, rows, snapshot = fixture()
        self.assertEqual(audit(manifest, rows, snapshot, "normal")["status"], "PASS")
        for changes in ({"total": "1"}, {"deadline": stamp(902)}, {"status": "paid", "paid_at": stamp(901)}):
            damaged = deepcopy(snapshot)
            damaged["orders"][0].update(changes)
            self.assertEqual(audit(manifest, rows, damaged, "normal")["status"], "FAIL")

    def test_paid_then_cancelled(self):
        manifest, rows, snapshot = fixture()
        order = snapshot["orders"][0]
        for op, when, state, payment in (("pay", 3, "paid", "paid"), ("query", 4, "paid", "paid"),
                                         ("cancel", 6, "cancelled", "refunded")):
            order.update(status=state, paid_at=stamp(3))
            if op == "cancel":
                order.update(cancelled_at=stamp(6), cancellation_reason="customer",
                             refunded_at=stamp(6), refund_amount="1000.00")
                snapshot["claims"] = []
            rows.append({**rows[0], "request_id": op, "operation": op, "http_status": 200,
                         "started_at": stamp(when), "finished_at": stamp(when + 1),
                         "body": {**rows[0]["body"], **order, "payment_state": payment}})
        result = audit(manifest, rows, snapshot, "normal")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["money"], {"gross_paid": "1000.00", "refunded": "1000.00", "net_paid": "0.00"})
        rows[2]["body"]["paid_at"] = stamp(4)
        self.assertEqual(audit(manifest, rows, snapshot, "normal")["status"], "FAIL")
        rows[2]["body"]["paid_at"] = stamp(3)
        order["refund_amount"] = "1"
        self.assertEqual(audit(manifest, rows, snapshot, "normal")["status"], "FAIL")

    def test_fault_and_rejection(self):
        manifest, rows, snapshot = fixture()
        for status in (None, 503, 400):
            rows[0].update(http_status=status, order_id=None, body={"detail": "Some reason"})
            result = audit(manifest, rows, snapshot, "db")
            self.assertEqual(result["status"], "INCONCLUSIVE" if status != 400 else "FAIL")
        rows[0].update(http_status=None)
        rows.extend([rows[0]] * 100)
        self.assertEqual(len(audit(manifest, rows, snapshot, "db")["findings"]), 10)

    def test_get_projection_before_cleanup_and_late_payment(self):
        manifest, initial, snapshot = fixture()
        sample = initial[0]
        rows = []
        snapshot.update(orders=[], tickets=[], claims=[])
        for i in range(1, 4):
            ticket = {**sample["body"]["tickets"][0], "id": str(i), "order_id": str(i), "seat_id": i}
            hold = {**sample["body"], "id": str(i), "customer_id": i, "tickets": [ticket]}
            base = {**sample, "order_id": str(i), "customer_id": i, "seat_ids": [i], "journey": f"expiry-hold-{i}"}
            checkout = {**hold, "created_at": stamp(897), "deadline": stamp(1797)}
            rows.append({**base, "request_id": f"hold-{i}", "started_at": stamp(896),
                         "finished_at": stamp(898), "body": checkout})
            expired = {**hold, "status": "cancelled", "cancellation_reason": "expired", "cancelled_at": stamp(901)}
            rows.append({**base, "request_id": f"read-{i}", "operation": "query", "http_status": 200,
                         "started_at": stamp(902), "finished_at": stamp(903), "body": expired})
            rows.append({**base, "request_id": f"late-{i}", "operation": "pay", "http_status": 400,
                         "started_at": stamp(904), "finished_at": stamp(905),
                         "body": {"detail": "Cancelled or expired orders cannot be paid."}})
            next_id = str(i + 3)
            new_ticket = {**ticket, "id": next_id, "order_id": next_id}
            new_order = {**hold, "id": next_id, "customer_id": i + 3, "tickets": [new_ticket],
                         "created_at": stamp(907), "deadline": stamp(1800)}
            resale = {**base, "order_id": next_id, "customer_id": i + 3, "journey": f"expiry-resale-{i}"}
            rows.append({**resale, "request_id": f"resale-{i}", "started_at": stamp(906),
                         "finished_at": stamp(908), "body": new_order})
            paid = {**new_order, "status": "paid", "paid_at": stamp(909), "payment_state": "paid"}
            rows.append({**resale, "request_id": f"pay-{i}", "operation": "pay", "http_status": 200,
                         "started_at": stamp(908), "finished_at": stamp(910), "body": paid})
            snapshot["orders"].extend([{**expired, "cancelled_at": stamp(904)}, paid])
            snapshot["tickets"].extend([ticket, new_ticket])
            snapshot["claims"].append({"seat_id": i, "ticket_id": next_id, "order_id": next_id})
        rows.append(dict(operation="checkpoint", checkpoint="accelerated_holds", order_ids=["1", "2", "3"],
                         deadline=stamp(901), created_at=stamp(1)))
        result = audit(manifest, rows, snapshot, "expiry")
        self.assertEqual(result["status"], "PASS", result)
        worker_rows = [r for r in rows if r.get("operation") == "checkpoint"
                       or (r["journey"].startswith("expiry-hold-") and r["operation"] != "pay")]
        worker_snapshot = {**snapshot, "orders": snapshot["orders"][::2], "tickets": snapshot["tickets"][::2],
                           "claims": []}
        self.assertEqual(audit(manifest, worker_rows, worker_snapshot, "worker")["status"], "PASS")
        rows[0]["body"]["deadline"] = stamp(1796)
        self.assertEqual(audit(manifest, rows, snapshot, "expiry")["status"], "FAIL")

    def test_hot_contest(self):
        manifest, rows, snapshot = fixture()
        rows.extend({**rows[0], "request_id": str(i), "customer_id": i, "http_status": 400,
                     "order_id": None, "body": {"detail": "A selected seat is reserved or sold. Please choose again."}}
                    for i in range(2, 501))
        result = audit(manifest, rows, snapshot, "hot")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["counts"]["seat_conflicts"], 499)
        self.assertEqual(audit(manifest, rows[:-1], snapshot, "hot")["status"], "INCONCLUSIVE")
        rows[1]["body"]["detail"] = "Wrong reason."
        self.assertEqual(audit(manifest, rows, snapshot, "hot")["status"], "FAIL")
        rows[1]["body"]["detail"] = "A selected seat is reserved or sold. Please choose again."
        snapshot["tickets"].append({**snapshot["tickets"][0], "id": "extra"})
        self.assertEqual(audit(manifest, rows, snapshot, "hot")["status"], "FAIL")

    def test_flash_sale_five_buyers_per_seat(self):
        manifest, initial, snapshot = fixture()
        rows = []
        order = snapshot["orders"].pop()
        ticket = snapshot["tickets"].pop()
        snapshot["claims"] = []
        for seat in range(1, 101):
            key = str(seat)
            sale = {**order, "id": key, "customer_id": seat}
            sold = {**ticket, "id": key, "order_id": key, "seat_id": seat}
            snapshot["orders"].append(sale)
            snapshot["tickets"].append(sold)
            snapshot["claims"].append({"ticket_id": key, "order_id": key, "seat_id": seat})
            rows.append({**initial[0], "request_id": key, "order_id": key, "seat_ids": [seat],
                         "customer_id": seat, "body": {**sale, "tickets": [sold], "payment_state": "unpaid"}})
            for i in range(1, 5):
                buyer = seat + 100 * i
                rows.append({**initial[0], "request_id": str(buyer), "order_id": None, "seat_ids": [seat],
                             "customer_id": buyer, "http_status": 400,
                             "body": {"detail": "A selected seat is reserved or sold. Please choose again."}})
        result = audit(manifest, rows, snapshot, "flash")
        self.assertEqual(result["status"], "PASS", result)
        self.assertEqual(result["counts"]["durable_wins"], 100)
        self.assertEqual(result["counts"]["seat_conflicts"], 400)
        small = {**snapshot, **{k: snapshot[k][:10] for k in ("orders", "tickets", "claims")}}
        limited = audit({**manifest, "contest_seats": 10}, rows[:50], small, "flash")
        self.assertEqual(limited["status"], "PASS", limited)
        rows[1]["finished_at"] = stamp(0)
        self.assertEqual(audit(manifest, rows, snapshot, "flash")["status"], "FAIL")
