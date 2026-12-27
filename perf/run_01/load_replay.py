"""Offline evidence verification and recovery analysis. No database or Django required."""
from collections import Counter
import json
from pathlib import Path
import argparse

from perf.run_01.load_audit import audit
from perf.run_01.load_summary import percentile, summarize
from scripts.reconcile_tickets import matches_write, moment, reconcile


def recovery(traffic, events):
    """Pilot measure. Require three successive verified purchases with successful intervening probes."""
    reads = [r for r in traffic if r.get('journey', '').startswith('probe-')]
    purchases = sorted([r for r in traffic if r.get('checkpoint') == 'purchase'], key=lambda r: r['scheduled'])
    end = events.get('restore_command', 15)
    after = [r for r in purchases if r['scheduled'] >= end]
    read_done = [r['at'] + r['elapsed_ms']/1000 for r in reads if r['at'] >= end and r['http_status'] == 200]
    paid_done = [r['at'] for r in after if r['ok']]
    steady = None
    for a, b, c in zip(after, after[1:], after[2:]):
        window = [r for r in reads if a['scheduled'] <= r['at'] <= c['scheduled']]
        finish = max(r['at'] for r in (a, b, c))
        if all(r['ok'] for r in (a, b, c)) and len(window) >= 8 and all(
                r['http_status'] == 200 and r['elapsed_ms'] <= 500 for r in window):
            steady = max(finish, max(r['at'] + r['elapsed_ms']/1000 for r in window)) - end
            break
    def first(seq):
        return round(min(seq) - end, 3) if seq else None
    return dict(first_read_s=first(read_done), first_verified_purchase_s=first(paid_done),
                short_stable_s=round(steady, 3) if steady is not None else None,
                verified=sum(r['ok'] for r in purchases), scheduled_purchases=len(purchases),
                probe_n=len(reads), probe_p95=percentile([r['elapsed_ms'] for r in reads], 95))


def replay(folder):
    def read(filename):
        return json.loads((folder/filename).read_text())
    def lines(filename):
        return list(map(json.loads, (folder/filename).read_text().splitlines()))

    plan, manifest, snapshot = map(read, ['plan.json', 'manifest.json', 'snapshot.json'])
    events = read('events.json')
    scenario = plan['scenario']
    if manifest.get('scenario', scenario) != scenario or snapshot['run_id'] != manifest['run_id']:
        raise ValueError('Scenario or snapshot does not belong to this run')
    if any(manifest.get(k, default) != plan.get(k, default) for k, default in [('cap', 0), ('keyed', False)]):
        raise ValueError('Mismatched admission or checkout mode')
    manifest['scenario'] = scenario
    traffic, requests, trace = map(lines, ['traffic.jsonl', 'requests.jsonl', 'server.jsonl'])
    client = [r for r in traffic if r['operation'] != 'checkpoint']
    checks = [r for r in traffic if r['operation'] == 'checkpoint']
    by_id = {r['request_id']: r for r in client}
    server = {r['request_id']: r for r in trace}
    if not client or len(by_id) != len(client) or len(server) != len(trace) or not server.keys() <= by_id.keys():
        raise ValueError('Missing traffic or inconsistent request IDs')
    warmup = plan.get('warmup', 0)
    if warmup and (scenario != 'normal' or warmup != 60 or plan['seconds'] != 180):
        raise ValueError('Invalid warmup window')
    cap = 360 if warmup else 180
    if not 0 < events['wall_seconds'] <= cap or any(r['run_id'] != manifest['run_id'] for r in traffic):
        raise ValueError('Time cap or evidence association failed')
    if requests != [r for r in client if r['operation'] in ('checkout', 'pay', 'cancel', 'query')]:
        raise ValueError('Incomplete order log')
    if reconcile(manifest, requests, snapshot) != read('ledger.json'):
        raise ValueError('Replayed ledger differs')
    if audit(manifest, traffic, snapshot, scenario) != read('audit.json'):
        raise ValueError('Replayed supplemental checks differ')
    # Check schedule delivery independently of the ledger. A driver dropping
    # half the users can otherwise appear to improve server response time.
    durations = plan['seconds']
    expected_starts = {
        'normal': round(plan['rate'] * (durations + warmup)),
        'show': round(plan['rate'] * durations),
        'hot': 5 * plan['targets'] + durations + 6,
        'flash': 5 * plan['targets'] + durations + 6,
        'overload': 2 * durations + durations // 2 + round(7 * plan['rate']),
        'control': 2 * durations + durations // 2,
        'app': 2 * durations + durations // 2,
        'db': 2 * durations + durations // 2,
    }
    if scenario not in {*expected_starts, 'races', 'expiry', 'worker'}:
        raise ValueError('Unknown scenario')
    if scenario in expected_starts:
        starts = [r['journey'] for r in client if r['lag_ms'] is not None]
        if len(starts) != expected_starts[scenario] or len(set(starts)) != len(starts):
            raise ValueError('Missing or repeated scheduled starts')
    expected_checks = {'races': 12, 'expiry': 10, 'worker': 5}
    if scenario in ('control', 'app', 'db', 'overload'):
        expected_checks[scenario] = durations // 2
    if len(checks) != expected_checks.get(scenario, 0):
        raise ValueError('Missing or repeated checkpoints')
    result = summarize(folder)
    if scenario == 'db' and manifest.get('keyed') and any(
            r['operation'] == 'checkout' and r['http_status'] == 503 for r in requests):
        from perf.run_01.retry_probe import verify
        result['verified_retries'] = verify(traffic, read('retry.json'))
    result.update(wall_s=round(events['wall_seconds'], 2), checks=len(checks),
                  failed_checks=[r['checkpoint'] for r in checks if not r['ok']])
    if scenario in ('app', 'db', 'control', 'overload'):
        result.update(recovery(traffic, events))
    if scenario in ('flash', 'hot'):
        contest = [r for r in client if r['operation'] == 'checkout']
        start = min(moment(r['started_at']) for r in contest)
        created = [moment(o['created_at']) for o in snapshot['orders']]
        result.update(server_checkout_status=Counter(server.get(r['request_id'], {}).get('status') for r in contest),
                      last_allocation_s=round((max(created)-start).total_seconds(), 3) if created else None)
    # Link an uncertain write only by its original buyer, show and complete seat set.
    seats = {}
    for ticket in snapshot['tickets']:
        seats.setdefault(str(ticket['order_id']), []).append(ticket['seat_id'])
    initial = {str(o['id']) for o in manifest.get('initial_orders', [])}
    outcomes = Counter()
    candidates = Counter()
    for row in requests:
        if row['operation'] == 'query' or (row['http_status'] and row['http_status'] < 500):
            continue
        if snapshot.get('unsettled_request_ids'):
            outcomes['ambiguous'] += 1
            continue
        changed = [o['id'] for o in snapshot['orders']
                   if matches_write(row, o, seats.get(str(o['id']), []), snapshot['captured_at'], initial)]
        if len(changed) == 1:
            candidates[row['operation'], changed[0]] += 1
        else:
            outcomes['ambiguous' if changed else 'absent'] += 1
    for count in candidates.values():
        outcomes['recorded' if count == 1 else 'ambiguous'] += count
    result['missing_ack_writes'] = outcomes
    return result


def run_folders(root):
    if not root.is_dir():
        raise ValueError(f'Run directory missing: {root}')
    folders = sorted(p for p in root.iterdir() if p.is_dir())
    if not folders:
        raise ValueError(f'No run directories in {root}')
    for folder in folders:
        if not (folder / 'events.json').is_file():
            raise ValueError(f'Incomplete run: {folder.name} is missing events.json')
    return folders


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    args = parser.parse_args()
    try:
        results = [replay(folder) for folder in run_folders(args.root)]
    except (ValueError, KeyError, OSError, TypeError) as exc:
        parser.error(str(exc))
    for result in results:
        print(json.dumps(result))


if __name__ == '__main__':
    main()
