"""Inside the single-purpose driver container, with no Docker socket."""
import json
from pathlib import Path
import shutil
import sys
import threading
import time
from urllib.request import urlopen

from scripts.reconcile_tickets import reconcile
from perf.run_01.load_snapshot import database_snapshot
from perf.run_01.load_audit import audit

ROOT = Path('/app/artifacts')


def run(folder, source):
    import django
    django.setup()
    from tickets.management.commands.reset_test_data import assert_database_marker, assert_isolated
    from perf.run_01 import load_traffic, load_recovery
    assert_isolated()
    assert_database_marker()
    plan = json.loads((folder/'plan.json').read_text())
    scenario = plan['scenario']
    manifest = json.loads(source.read_text())
    manifest['scenario'] = scenario
    manifest['keyed'] = plan.get('keyed', False)
    manifest['cap'] = plan.get('cap', 0)
    manifest['contest_seats'] = plan['targets']
    if manifest['initial_orders'] or database_snapshot(manifest)['orders']:
        raise RuntimeError('Expected fresh inventory')
    for _ in range(60):
        try:
            with urlopen('http://app:8000/api/v1/concerts', timeout=2) as r:
                if json.load(r)[0]['id'] == manifest['concert_id']:
                    break
        except OSError:
            time.sleep(.15)
    else:
        raise RuntimeError('Lab did not become ready')
    for customer in manifest['customers']:
        for field in ('name', 'email', 'phone'):
            customer.pop(field, None)
    manifest.pop('login', None)
    manifest['api_base_url'] = 'http://app:8000/api/v1'
    (folder/'manifest.json').write_text(json.dumps(manifest))
    manifest['customers'] = json.loads(source.read_text())['customers']
    rows = []
    lock = threading.Lock()
    with (folder/'traffic.jsonl').open('x', buffering=1) as log:
        def emit(row):
            with lock:
                rows.append(row)
                log.write(json.dumps(row) + '\n')
        t0 = time.monotonic() + 1
        (folder/'start').write_text(str(time.time() + 1))
        driver = load_traffic if scenario in ('flash', 'hot', 'normal', 'show') else load_recovery
        if scenario == 'races':
            from perf.run_01 import load_races as driver
        driver.run(manifest, scenario, plan['rate'], plan['seconds'] + plan.get('warmup', 0),
                   plan['seed'], emit, t0)
    # HTTP timeouts can leave queued writes running after the clients exit.
    trace = ROOT/'server.jsonl'
    expected = {r['request_id'] for r in rows if r['operation'] != 'checkpoint' and r.get('request_id') and
                r['body'].get('detail') not in {'ConnectionRefusedError','gaierror'}}
    seen = set()
    # A quiet log does not imply that queued writes finished.
    while time.monotonic() - t0 < plan.get('drain_deadline_s', 135):
        if trace.exists():
            seen = {json.loads(x)['request_id'] for x in trace.read_text().splitlines() if x.endswith('}')}
            if expected <= seen:
                break
        time.sleep(.25)
    if trace.exists():
        shutil.copyfile(trace, folder/'server.jsonl')
    else:
        (folder/'server.jsonl').touch()
    data = database_snapshot(manifest)
    pending = sorted(expected - seen)
    if pending:
        data['unsettled_request_ids'] = pending
    order_rows = [r for r in rows if r['operation'] in ('checkout', 'pay', 'cancel', 'query')]
    (folder/'requests.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in order_rows))
    for key, value in (('snapshot', data), ('ledger', reconcile(manifest, order_rows, data)),
                       ('audit', audit(manifest, rows, data, scenario))):
        (folder/(key+'.json')).write_text(json.dumps(value, indent=2))
    if scenario == 'db' and manifest['keyed']:
        from perf.run_01.retry_probe import probe
        probe(folder, manifest, rows, t0)
    print(folder.name, len(rows), 'records', len(data['claims']), 'claims', value['status'], flush=True)


if __name__ == '__main__':
    run(Path(sys.argv[1]), Path(sys.argv[2]))
