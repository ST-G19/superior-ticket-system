"""Real HTTP requests and PostgreSQL accounting, on pytest's isolated database."""
import json
import os
from pathlib import Path
import uuid
import pytest
from scripts.run_ticket_scenario import run_scenario

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("scenario", ["race", "limit-pending", "limit-paid", "cancel"])
def test_ticket_scenario(world, live_server, tmp_path, scenario):
    from tickets.models import Seat
    count = 3 if scenario.startswith("limit") else 1
    Seat.objects.filter(pk__in=[s.pk for s in world.seats[count:]]).delete()
    manifest = {
        "run_id": uuid.uuid4().hex, "git_commit": "pytest-working-tree",
        "api_base_url": live_server.url + "/api/v1", "initial_orders": [],
        "shows": [{"id": world.show.pk, "starts_at": world.show.starts_at.isoformat(),
                   "seats": [{"id": s.pk, "name": s.number, "status": "available"} for s in world.seats[:count]]}],
        "customers": [{"id": a.pk, "name": a.name, "email": a.email, "phone": a.phone} for a in (world.customer, world.other)],
    }
    root = Path(os.getenv("TICKET_EVIDENCE_DIR", str(tmp_path)))
    directory = root / f"{scenario}-{manifest['run_id']}"
    report = run_scenario(manifest, "password1", scenario, directory)
    assert report["status"] == "PASS", json.dumps(report, ensure_ascii=False)
    # Saved snapshots replay exactly the generic checker portion offline.
    from scripts.reconcile_tickets import reconcile
    records = [json.loads(line) for line in (directory / "requests.jsonl").read_text(encoding="utf-8").splitlines()]
    snapshot = json.loads((directory / "snapshot.json").read_text(encoding="utf-8"))
    assert reconcile(manifest, records, snapshot)["status"] == "PASS"
