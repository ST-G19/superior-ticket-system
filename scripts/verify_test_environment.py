"""Capture a single cancellation/rebooking smoke test or check a fresh reset."""
import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import django
from django.conf import settings
from django.db import connection


def database_snapshot(show_id):
    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT id::text, customer_id, status, cancellation_reason, paid_at,
                   cancelled_at, refunded_at, refund_amount
            FROM tickets_order WHERE show_id = %s ORDER BY created_at
        """, [show_id])
        orders = [dict(zip([column.name for column in cursor.description], row)) for row in cursor.fetchall()]
        cursor.execute("""
            SELECT s.id, s.number, c.order_id::text, o.customer_id, o.status
            FROM tickets_seat s JOIN tickets_zone z ON s.zone_id = z.id
            LEFT JOIN tickets_claim c ON c.seat_id = s.id
            LEFT JOIN tickets_order o ON o.id = c.order_id
            WHERE z.show_id = %s ORDER BY s.id
        """, [show_id])
        seats = [dict(zip([column.name for column in cursor.description], row)) for row in cursor.fetchall()]
        cursor.execute("""
            SELECT (SELECT count(*) FROM tickets_order) AS orders,
                   (SELECT count(*) FROM tickets_ticket) AS tickets,
                   (SELECT count(*) FROM tickets_claim) AS claims,
                   (SELECT count(*) FROM tickets_account WHERE role = 'customer') AS customers,
                   (SELECT count(*) FROM tickets_seat) AS seats
        """)
        counts = dict(zip([column.name for column in cursor.description], cursor.fetchone()))
    return {"show_id": show_id, "orders": orders, "seats": seats, "counts": counts}


def require(condition, description):
    if not condition:
        raise RuntimeError(description)


def verify(manifest_path, mode):
    from tickets.management.commands.reset_test_data import assert_database_marker, assert_isolated

    assert_isolated()
    assert_database_marker()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(manifest["parameters"] == {
        "scenario": "cancel", "users": 2, "shows": 1, "seats_per_show": 1,
    }, "This smoke test expects the cancel scenario.")
    require(manifest["api_base_url"] == settings.TEST_API_BASE_URL,
            "Manifest URL differs from dedicated loopback URL.")
    base_url = settings.TEST_INTERNAL_API_BASE_URL
    show = manifest["shows"][0]
    seat = show["seats"][0]
    buyer_a, buyer_b = manifest["customers"]
    password = json.loads((manifest_path.parent / "credentials.json").read_text(encoding="utf-8"))["password"]
    opener = build_opener(ProxyHandler({}))
    evidence = manifest_path.parent / f"verify-{mode}.jsonl"
    with evidence.open("x", encoding="utf-8") as output:
        def record(label, **data):
            output.write(json.dumps({"step": label, **data}, default=str, ensure_ascii=False) + "\n")
            output.flush()

        def api(label, method, path, expected, token=None, body=None):
            headers = {"Accept-Language": "en"}
            if body is not None:
                headers["Content-Type"] = "application/json"
            if token:
                headers["Authorization"] = f"Bearer {token}"
            request = Request(base_url + path, method=method, headers=headers,
                              data=None if body is None else json.dumps(body).encode())
            try:
                response = opener.open(request, timeout=15)
            except HTTPError as exc:
                response = exc
            with response:
                status = response.status
                raw = response.read().decode("utf-8", errors="replace")
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {"raw_body": raw}
            # Login responses include an active Bearer token. Preserve all other fields.
            if path == "/auth/login":
                recorded = {**payload, "access_token": "[redacted]"} if "access_token" in payload else payload
                if "raw_body" in recorded:
                    recorded = {"raw_body": "[withheld for login]"}
            else:
                recorded = payload
            record(label, method=method, path=path, http_status=status, body=recorded)
            require(status == expected, f"{label} returned HTTP {status}, expected {expected}. See {evidence}.")
            return payload

        def login(label, buyer):
            result = api(label, "POST", "/auth/login", 200, body={
                "role": "customer", "email": buyer["email"], "password": password,
            })
            require(result["account"]["id"] == buyer["id"], "Login returned an unexpected account.")
            return result["access_token"]

        def seat_status(label, token, status):
            result = api(label, "GET", f"/shows/{show['id']}", 200, token)
            found = [row for zone in result["zones"] for row in zone["seats"] if row["id"] == seat["id"]]
            require(len(found) == 1 and found[0]["status"] == status, f"Expected A1 to be {status}.")

        def checkout(label, buyer, token):
            result = api(label, "POST", f"/shows/{show['id']}/checkout", 201, token, {
                "seats": [seat["id"]], "holders": {str(seat["id"]): buyer["name"]},
                **{key: buyer[key] for key in ("name", "email", "phone")},
            })
            require(result["status"] == "pending", "Expected a pending order.")
            return result["id"]

        record("run", run_id=manifest["run_id"], git_commit=manifest["git_commit"], mode=mode)
        initial = database_snapshot(show["id"])
        record("postgres-before", **initial)
        require(initial["counts"] == {"orders": 0, "tickets": 0, "claims": 0, "customers": 2, "seats": 1}
                and len(initial["seats"]) == 1 and initial["seats"][0]["id"] == seat["id"],
                "Expected a fresh cancel fixture in PostgreSQL.")
        token_a = login("login-a", buyer_a)
        token_b = login("login-b", buyer_b)
        seat_status("a-sees-available", token_a, "available")
        if mode == "clean":
            require(api("a-orders", "GET", "/orders", 200, token_a) == [], "A has orders after reset.")
            require(api("b-orders", "GET", "/orders", 200, token_b) == [], "B has orders after reset.")
        else:
            order_a = checkout("a-checkout", buyer_a, token_a)
            paid = api("a-pay", "POST", f"/orders/{order_a}/pay", 200, token_a, {"result": "success"})
            require(paid["status"] == "paid", "Expected A's payment to succeed.")
            cancelled = api("a-cancel", "POST", f"/orders/{order_a}/cancel", 200, token_a)
            require(cancelled["status"] == "cancelled" and cancelled["payment_state"] == "refunded",
                    "Expected A to be cancelled and refunded.")
            seat_status("a-sees-release", token_a, "available")
            order_b = checkout("b-checkout", buyer_b, token_b)
            paid = api("b-pay", "POST", f"/orders/{order_b}/pay", 200, token_b, {"result": "success"})
            require(paid["status"] == "paid", "Expected B's payment to succeed.")
            seat_status("b-sees-sold", token_b, "sold")
            final = database_snapshot(show["id"])
            record("postgres-after", **final)
            require([(row["id"], row["customer_id"], row["status"]) for row in final["orders"]] == [
                (order_a, buyer_a["id"], "cancelled"), (order_b, buyer_b["id"], "paid"),
            ] and final["orders"][0]["refunded_at"] is not None, "PostgreSQL order state differs from the API.")
            require(len(final["seats"]) == 1 and final["seats"][0]["order_id"] == order_b
                    and final["counts"]["claims"] == 1, "B must own the only claim.")
        record("verified", result="passed")
    print(f"PASS {mode}: {evidence}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("flow", "clean"))
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "superior.test_environment_settings")
    django.setup()
    verify(args.manifest, args.mode)
