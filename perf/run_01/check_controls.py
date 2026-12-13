"""Offline negative controls built from an unmodified pilot snapshot."""
from copy import deepcopy
import json
from pathlib import Path
import sys

from perf.run_01.load_audit import audit
from scripts.reconcile_tickets import reconcile


def main(root):
    folder = root / "N1"
    manifest = json.loads((folder / "manifest.json").read_text())
    records = [json.loads(line) for line in (folder / "requests.jsonl").read_text().splitlines()]
    snapshot = json.loads((folder / "snapshot.json").read_text())

    def check(name, rows, snap, expected):
        raw = reconcile(manifest, rows, snap)
        extra = audit(manifest, rows, snap, "normal")
        observed = raw["status"], extra["status"]
        if observed != expected:
            raise ValueError(f"{name} gave {observed} instead of {expected}")
        print(name, *observed, sep=" | ")

    check("N1 unchanged", records, snapshot, ("PASS", "PASS"))
    broken = deepcopy(snapshot)
    broken["claims"].pop()
    check("Delete active claim", records, broken, ("FAIL", "PASS"))
    broken = deepcopy(snapshot)
    next(o for o in broken["orders"] if o["refunded_at"])["refund_amount"] = "1.00"
    check("Replace full refund with TWD 1", records, broken, ("PASS", "FAIL"))
    broken = deepcopy(records)
    broken[0]["http_status"] = None
    check("Remove checkout acknowledgement", broken, snapshot, ("INCONCLUSIVE", "INCONCLUSIVE"))
    broken = deepcopy(records)
    broken[-1].update(http_status=400, body={"detail": "Unknown error"})
    check("Replace valid query with generic 400", broken, snapshot, ("PASS", "FAIL"))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
