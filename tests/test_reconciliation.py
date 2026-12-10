"""Synthetic ledgers establish what the independent checker must detect."""
from copy import deepcopy
import json
import subprocess
import sys
import pytest
from scripts.reconcile_tickets import reconcile


def example():
    manifest = {"run_id": "demo", "shows": [{"id": 1, "starts_at": "2030-01-02T00:00:00+00:00", "seats": [{"id": 1}]}], "customers": [{"id": 1}, {"id": 2}], "initial_orders": []}
    requests = [{"run_id": "demo", "request_id": "a", "operation": "checkout", "customer_id": 1, "show_id": 1, "seat_ids": [1], "started_at": "2030-01-01T00:00:00+00:00", "finished_at": "2030-01-01T00:00:01+00:00", "http_status": 201, "order_id": "one", "body": {"id": "one"}}]
    snapshot = {"run_id": "demo", "captured_at": "2030-01-01T00:00:02+00:00", "shows": manifest["shows"], "orders": [{"id": "one", "customer_id": 1, "show_id": 1, "status": "pending", "deadline": "2030-01-01T00:15:00+00:00"}], "tickets": [{"id": "t1", "order_id": "one", "seat_id": 1}], "claims": [{"ticket_id": "t1", "order_id": "one", "seat_id": 1}]}
    return manifest, requests, snapshot


def test_two_success_promises_must_identify_the_unfulfilled_request():
    manifest, requests, snapshot = example()
    requests.append({**requests[0], "request_id": "b", "customer_id": 2, "order_id": "missing", "body": {"id": "missing"}})
    report = reconcile(manifest, requests, snapshot)
    assert report["status"] == "FAIL"
    assert any(item.get("request_id") == "b" for item in report["findings"])


def test_correct_pending_order_passes():
    assert reconcile(*example())["status"] == "PASS"


def test_distinct_checkouts_cannot_both_claim_to_create_the_same_order():
    manifest, requests, snapshot = example()
    requests.append({**requests[0], "request_id": "different"})
    assert reconcile(manifest, requests, snapshot)["status"] == "FAIL"


def test_response_body_identity_must_match():
    manifest, requests, snapshot = example()
    requests[0]["body"]["customer_id"] = 99
    assert reconcile(manifest, requests, snapshot)["status"] == "FAIL"


def test_cancelled_history_and_resale_pass():
    manifest, requests, snapshot = example()
    snapshot["orders"][0]["status"] = "cancelled"
    snapshot["orders"].append({**snapshot["orders"][0], "id": "two", "customer_id": 2, "status": "paid"})
    snapshot["tickets"].append({"id": "t2", "order_id": "two", "seat_id": 1})
    snapshot["claims"] = [{"ticket_id": "t2", "order_id": "two", "seat_id": 1}]
    requests.append({**requests[0], "request_id": "b", "customer_id": 2, "order_id": "two", "body": {"id": "two"}})
    assert reconcile(manifest, requests, snapshot)["status"] == "PASS"


@pytest.mark.parametrize("damage", ["owner", "missing_claim", "wrong_claim", "untraced", "double_booking", "empty_tickets"])
def test_corrupted_ledgers_fail(damage):
    manifest, requests, snapshot = example()
    if damage == "owner":
        snapshot["orders"][0]["customer_id"] = 2
    elif damage == "missing_claim":
        snapshot["claims"] = []
    elif damage == "wrong_claim":
        snapshot["claims"][0]["seat_id"] = 99
    elif damage == "untraced":
        requests = []
    elif damage == "empty_tickets":
        snapshot["tickets"] = []
    else:
        snapshot["orders"].append({**snapshot["orders"][0], "id": "two", "customer_id": 2})
        snapshot["tickets"].append({"id": "t2", "order_id": "two", "seat_id": 1})
        snapshot["claims"].append({"ticket_id": "t2", "order_id": "two", "seat_id": 1})
    assert reconcile(manifest, requests, snapshot)["status"] == "FAIL"


def test_three_tickets_across_orders_fail():
    manifest, requests, snapshot = example()
    for number in (2, 3):
        manifest["shows"][0]["seats"].append({"id": number})
        snapshot["orders"].append({**snapshot["orders"][0], "id": str(number)})
        snapshot["tickets"].append({"id": f"t{number}", "order_id": str(number), "seat_id": number})
        snapshot["claims"].append({"ticket_id": f"t{number}", "order_id": str(number), "seat_id": number})
        requests.append({**requests[0], "request_id": str(number), "order_id": str(number), "seat_ids": [number], "body": {"id": str(number)}})
    assert any("more than two" in f["reason"] for f in reconcile(manifest, requests, snapshot)["findings"])


def test_expired_pending_claim_is_not_effective():
    manifest, requests, snapshot = example()
    snapshot["orders"][0]["deadline"] = snapshot["captured_at"]
    report = reconcile(manifest, requests, snapshot)
    assert report["status"] == "PASS"
    assert report["counts"]["effective_tickets"] == 0


@pytest.mark.parametrize("damage", ["run", "timeout", "duplicate", "timing", "inventory"])
def test_missing_evidence_is_inconclusive(damage):
    manifest, requests, snapshot = example()
    if damage == "run":
        snapshot["run_id"] = "previous"
    elif damage == "timeout":
        requests[0]["http_status"] = None
    elif damage == "duplicate":
        requests.append(deepcopy(requests[0]))
    elif damage == "inventory":
        snapshot["shows"] = deepcopy(snapshot["shows"])
        snapshot["shows"][0]["seats"].append({"id": 9})
    else:
        requests[0]["finished_at"] = "2030-01-01T00:00:03+00:00"
    assert reconcile(manifest, requests, snapshot)["status"] == "INCONCLUSIVE"


@pytest.mark.parametrize("expected", ["PASS", "FAIL", "INCONCLUSIVE"])
def test_offline_cli_exit_codes(tmp_path, expected):
    manifest, requests, snapshot = example()
    if expected == "FAIL":
        snapshot["orders"][0]["customer_id"] = 2
    elif expected == "INCONCLUSIVE":
        requests[0]["http_status"] = None
    for name, data in (("manifest", manifest), ("snapshot", snapshot)):
        (tmp_path / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "requests.jsonl").write_text(json.dumps(requests[0]) + "\n", encoding="utf-8")
    result = subprocess.run([sys.executable, "-m", "scripts.reconcile_tickets", str(tmp_path / "manifest.json"), str(tmp_path / "requests.jsonl"), "--snapshot", str(tmp_path / "snapshot.json")], capture_output=True, text=True)
    assert result.returncode == {"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[expected], result.stderr
