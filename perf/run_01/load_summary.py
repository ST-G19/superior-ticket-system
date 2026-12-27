"""Summarize load runs. Durations are client-observed, including censored failures.

Usage: python3 -m perf.run_01.load_summary ROOT
Nearest-rank percentiles use pooled attempts within one run only. Server means
include matched traces only. Missing measurements are blank, not zero.
"""
import argparse
from collections import Counter, defaultdict
import csv
import json
import math
from pathlib import Path
from statistics import fmean

from scripts.reconcile_tickets import expected_rejection, matches_write

READ = ("catalog", "detail", "show", "query", "preview")
WRITE = ("checkout", "pay", "cancel")
FIELDS = ("sql_count", "sql_ms", "lock_ms", "hold_ms", "app_ms")


def percentile(samples, p):
    ordered = sorted(samples)
    if ordered:
        return round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3)


def expected_error(row, scenario):
    return row["http_status"] == 400 and expected_rejection(row, scenario)


def success(row):
    return (row["http_status"] == (201 if row["operation"] == "checkout" else 200)
            and not row["body"].get("invalid_response"))


def complete(rows):
    """Check the client's full normal journey. SQL checks remain separate."""
    rows = sorted(rows, key=lambda r: r["at"])
    if not all(map(success, rows)):
        return False
    actions = [r["operation"] for r in rows]
    browse = ["catalog", "detail", "show"]
    paid = browse + ["preview", "checkout", "pay", "query"]
    if actions == browse:
        return rows[0]["customer_id"] is None
    if actions not in (paid, paid + ["cancel", "query"]):
        return False
    states = ["pending", "paid", "paid", "cancelled", "cancelled"]
    payments = ["unpaid", "paid", "paid", "refunded", "refunded"]
    key = rows[4]["order_id"]
    return bool(key) and all(
        row["body"].get("id") == key and row["body"].get("status") == state
        and row["body"].get("payment_state") == payment
        for row, state, payment in zip(rows[4:], states, payments)
    )


def late_commits(missing, server, snapshot, initial=()):
    """Require a server success after a client timeout and durable SQL evidence.

    These workloads use a distinct buyer for each purchase. The response may
    have been lost even if the transaction itself preceded the timeout.
    """
    orders = {str(o["id"]): o for o in snapshot["orders"]}
    seats = defaultdict(list)
    for ticket in snapshot["tickets"]:
        seats[str(ticket["order_id"])].append(ticket["seat_id"])
    matched = Counter()
    for row in missing:
        op = row["operation"]
        trace = server.get(row["request_id"], {})
        if op not in WRITE or trace.get("status") != (201 if op == "checkout" else 200):
            continue
        candidates = [key for key, order in orders.items()
                      if matches_write(row, order, seats[key], snapshot["captured_at"], initial)]
        if len(candidates) == 1:
            matched[op, candidates[0]] += 1
    return sum(n == 1 for n in matched.values())


def summarize(folder):
    def read(filename):
        path = folder / filename
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def records(filename):
        path = folder / filename
        if path.exists():
            with path.open(encoding="utf-8") as source:
                for line in source:
                    if line.strip():
                        yield json.loads(line)

    plan = read("plan.json")
    scenario = plan["scenario"]
    snapshot = read("snapshot.json")
    rows = [r for r in records("traffic.jsonl") if r["operation"] != "checkpoint"]
    warmup = plan.get("warmup", 0)
    if warmup:
        # Include the entire journey by scheduled start, even when a step crosses the boundary.
        cutoff = round(warmup * plan["rate"])
        rows = [r for r in rows if int(r["journey"].removeprefix("normal-")) >= cutoff]
    server = {r["request_id"]: r for r in records("server.jsonl") if r.get("request_id")}
    statuses = Counter(r["http_status"] for r in rows)
    timeouts = [r for r in rows if r["http_status"] is None and
                r["body"].get("detail") in {"TimeoutError", "timeout", "socket.timeout"}]
    expected = sum(expected_error(r, scenario) for r in rows)
    busy = sum(r['http_status'] == 429 and r['operation'] == 'checkout' for r in rows)
    unexpected = len(rows) - expected - sum(map(success, rows)) - (busy if plan.get('cap') else 0)
    out = {"run": folder.name, **{k: plan.get(k) for k in ("scenario", "rate", "seconds", "seed", "seats", "variant")}}
    out.update(
        http_429=busy, cap=plan.get('cap', 0), revision=plan.get('revision'), keyed=plan.get('keyed', False),
        warmup_s=warmup, n=len(rows), http_200=statuses[200], http_201=statuses[201], http_400=statuses[400],
        http_5xx=sum(v for s, v in statuses.items() if s and 500 <= s < 600),
        other_http=sum(v for s, v in statuses.items() if s and s not in (200, 201, 400, 429) and not 500 <= s < 600),
        timeouts=len(timeouts), unavailable=statuses[None] - len(timeouts),
        expected_400=expected, unexpected=unexpected,
        unexpected_pct=round(100 * unexpected / len(rows), 3) if rows else None,
    )
    latencies = [r["elapsed_ms"] for r in rows]
    for p in (50, 95, 99):
        out[f"p{p}_ms"] = percentile(latencies, p)
    lags = [r["lag_ms"] for r in rows if r.get("lag_ms") is not None]
    out.update(dispatch_n=len(lags), dispatch_p99_ms=percentile(lags, 99))
    journeys = defaultdict(list)
    by_route = defaultdict(list)
    for row in rows:
        journeys[row["journey"]].append(row)
        by_route[row["operation"]].append(row)
    if scenario == "normal":
        out.update(scheduled=round(plan["rate"] * plan["seconds"]), started=len(journeys),
                   completed=sum(complete(group) for group in journeys.values()))
        finish = max((r["at"] + r["elapsed_ms"] / 1000 for r in rows), default=0)
        out["completed_per_second"] = round(out["completed"] / max(plan["seconds"], finish - warmup), 4)
    else:
        out.update(scheduled=None, started=None, completed=None, completed_per_second=None)
    for category, routes in (("read", READ), ("write", WRITE)):
        for op in routes:
            out[f"{op}_p95_ms"] = percentile([r["elapsed_ms"] for r in by_route[op]], 95)
        worst = max(((out[f"{op}_p95_ms"], op) for op in routes if by_route[op]), default=(None, None))
        out[f"worst_{category}_p95_ms"], out[f"worst_{category}_route"] = worst
    out["server_matched"] = sum(r["request_id"] in server for r in rows)
    out["late_201"] = sum(server.get(r["request_id"], {}).get("status") == 201 for r in timeouts)
    initial = {str(o["id"]) for o in read("manifest.json").get("initial_orders", [])}
    out["late_commits"] = (None if not snapshot or snapshot.get("unsettled_request_ids")
                           else late_commits(timeouts, server, snapshot, initial))
    for op in ("checkout", "show"):
        traces = [server[r["request_id"]] for r in by_route[op] if r["request_id"] in server]
        out[f"{op}_n"] = len(by_route[op])
        out[f"{op}_matched"] = len(traces)
        for field in FIELDS:
            values = [r[field] for r in traces if r.get(field) is not None]
            out[f"{op}_avg_{field}"] = round(fmean(values), 3) if values else None
    out.update(claims=len(snapshot["claims"]) if "claims" in snapshot else None,
               audit=read("audit.json").get("status", "MISSING"),
               ledger=read("ledger.json").get("status", "MISSING"))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    root = parser.parse_args().root
    plans = sorted(root.glob("*/plan.json"))
    if not plans:
        parser.error(f"No run plans under {root}")
    results = [summarize(plan.parent) for plan in plans]
    with (root / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=results[0].keys())
        writer.writeheader()
        for r in results:
            writer.writerow(r)
            print("{run} {scenario} n={n} unexpected={unexpected} timeout={timeouts} "
                  "p95={p95_ms}ms lag99={dispatch_p99_ms}ms late={late_commits} "
                  "claims={claims} audit={audit} ledger={ledger}".format(**r))


if __name__ == "__main__":
    main()
