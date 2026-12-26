"""Record and reconcile one small HTTP experiment on a fresh test fixture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from threading import Barrier
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request
import uuid

from scripts.reconcile_tickets import database_snapshot, moment, reconcile


def run_scenario(manifest, password, scenario, directory):
    directory.mkdir(parents=True, exist_ok=False)
    manifest = dict(manifest, scenario=scenario)
    records = []
    manifest_path = directory / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    customers = manifest["customers"][:2]
    show = manifest["shows"][0]
    seats = [s["id"] for s in show["seats"]]
    base = manifest["api_base_url"]
    initial = database_snapshot(manifest)
    if initial["orders"] or any(s.get("status", "available") != "available" for s in show["seats"]):
        raise ValueError("Use a fresh race, limit or cancel fixture without orders")
    if len(customers) != 2 or len(seats) < (3 if scenario.startswith("limit") else 1):
        raise ValueError("Fixture needs two customers and sufficient seats")

    def http(method, path, body=None, token=None):
        # This project's locale middleware reads the preference cookie.
        headers = {"Content-Type": "application/json", "Cookie": "django_language=en"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = Request(base + path, method=method, headers=headers,
                          data=json.dumps(body).encode() if body is not None else None)
        opener = build_opener(ProxyHandler({}))
        try:
            try:
                response = opener.open(request, timeout=20)
            except HTTPError as exc:
                response = exc
            with response:
                raw = response.read().decode()
                try:
                    payload = json.loads(raw)
                except ValueError:
                    payload = {"detail": raw[:500]}
                return response.status, payload
        except (URLError, TimeoutError, OSError) as exc:
            return None, {"detail": type(exc).__name__}

    tokens = {}
    for buyer in customers:
        status, body = http("POST", "/auth/login", {"role": "customer", "email": buyer["email"], "password": password})
        if status != 200 or body["account"]["id"] != buyer["id"]:
            raise ValueError("Login failed or returned wrong account")
        tokens[buyer["id"]] = body["access_token"]

    def operation(buyer, seat_ids, kind="checkout", order_id=None, barrier=None):
        if barrier:
            barrier.wait(timeout=15)
        started = datetime.now(timezone.utc).isoformat()
        if kind == "checkout":
            path = f"/shows/{show['id']}/checkout"
            payload = {**{k: buyer[k] for k in ("name", "email", "phone")}, "seats": seat_ids,
                       "holders": {str(s): buyer["name"] for s in seat_ids}}
        else:
            path = f"/orders/{order_id}/{kind}"
            payload = {"result": "success"} if kind == "pay" else None
        status, body = http("POST", path, payload, tokens[buyer["id"]])
        row = {"run_id": manifest["run_id"], "request_id": uuid.uuid4().hex, "operation": kind,
               "customer_id": buyer["id"], "show_id": show["id"], "seat_ids": seat_ids,
               "started_at": started, "finished_at": datetime.now(timezone.utc).isoformat(),
               "http_status": status, "order_id": body.get("id", order_id), "body": body}
        return row

    def record(row):
        records.append(row)
        with (directory / "requests.jsonl").open("a", encoding="utf-8") as output:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row

    a, b = customers
    pair = []
    if scenario in {"race", "limit-pending", "limit-paid"}:
        if scenario.startswith("limit"):
            first = record(operation(a, seats[:1]))
            if first["http_status"] != 201:
                raise ValueError("Initial checkout failed; see requests.jsonl")
            if scenario == "limit-paid":
                paid = record(operation(a, seats[:1], "pay", first["order_id"]))
                if paid["body"].get("status") != "paid":
                    raise ValueError("Initial payment failed")
            attempts = [(a, [seats[1]]), (a, [seats[2]])]
        else:
            attempts = [(a, seats[:1]), (b, seats[:1])]
        barrier = Barrier(2)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(operation, buyer, selected, barrier=barrier) for buyer, selected in attempts]
            pair = [record(f.result()) for f in futures]
    elif scenario == "cancel":
        first = record(operation(a, seats[:1]))
        if first["http_status"] != 201:
            raise ValueError("Initial checkout failed")
        record(operation(a, seats[:1], "pay", first["order_id"]))
        record(operation(a, seats[:1], "cancel", first["order_id"]))
        status, body = http("GET", f"/shows/{show['id']}", token=tokens[a["id"]])
        available = status == 200 and any(s["id"] == seats[0] and s["status"] == "available" for z in body.get("zones", []) for s in z["seats"])
        second = record(operation(b, seats[:1]))
        if second["http_status"] == 201:
            record(operation(b, seats[:1], "pay", second["order_id"]))
    else:
        raise ValueError("Unknown scenario")
    snapshot = database_snapshot(manifest)
    report = reconcile(manifest, records, snapshot)
    checks = []
    if pair:
        checks.append((sorted(r["http_status"] or 0 for r in pair) == [201, 400], "Expected exactly one success and one business rejection"))
        rejection = next((r for r in pair if r["http_status"] == 400), {})
        reason = rejection.get("body", {}).get("detail", "")
        checks.append((("reserved or sold" in reason) if scenario == "race" else ("at most two" in reason), "Rejection reason must match seat conflict or customer limit"))
        overlapping = max(moment(r["started_at"]) for r in pair) < min(moment(r["finished_at"]) for r in pair)
        if not overlapping:
            report["findings"].append({"level": "INCONCLUSIVE", "reason": "Requests did not overlap; repeat with fresh data"})
        expected_count = 1 if scenario == "race" else 2
        checks.append((report["counts"]["effective_tickets"] == expected_count, "Unexpected final effective ticket count"))
    else:
        checks.append((available, "Seat must be publicly available after cancellation"))
        checks.append((all(r["http_status"] == (201 if r["operation"] == "checkout" else 200) for r in records), "Cancellation flow has unexpected HTTP results"))
        orders = {o["id"]: o for o in snapshot["orders"]}
        old = orders.get(first["order_id"], {})
        new = orders.get(second["order_id"], {})
        checks.append((bool(old.get("refunded_at")) and old.get("refund_amount") == records[1]["body"].get("total"), "Refund history must match paid amount"))
        checks.append((new.get("status") == "paid" and new.get("customer_id") == b["id"] and report["counts"]["effective_tickets"] == 1, "B must be the final paid holder"))
    for passed, reason in checks:
        if not passed:
            report["findings"].append({"level": "FAIL", "reason": reason})
    levels = {item["level"] for item in report["findings"]}
    report["status"] = "FAIL" if "FAIL" in levels else "INCONCLUSIVE" if "INCONCLUSIVE" in levels else "PASS"
    report["scenario"] = scenario
    (directory / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    (directory / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--scenario", choices=["race", "limit-pending", "limit-paid", "cancel"], required=True)
    args = parser.parse_args()
    import django
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "superior.test_environment_settings")
    django.setup()
    from tickets.management.commands.reset_test_data import assert_database_marker, assert_isolated
    assert_isolated()
    assert_database_marker()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    password = json.loads((args.manifest.parent / "credentials.json").read_text(encoding="utf-8"))["password"]
    if os.getenv("SUPERIOR_TEST_DB_HOST") == "db":
        from django.conf import settings
        manifest["api_base_url"] = settings.TEST_INTERNAL_API_BASE_URL
    report = run_scenario(manifest, password, args.scenario, args.manifest.parent / f"reconciliation-{uuid.uuid4().hex}")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
