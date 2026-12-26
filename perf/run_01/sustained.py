"""Compare a recovery run with a matched healthy control, using only archived data."""
import argparse
import json
import math
from pathlib import Path

from perf.run_01.load_replay import replay
from perf.run_01.load_summary import percentile


def window(rows, start):
    end = start + 30
    purchases = [r for r in rows if r.get('checkpoint') == 'purchase']
    probes = [r for r in rows if r.get('journey', '').startswith('probe-')]
    checks = [r for r in purchases if start <= r['scheduled'] < end]
    reads = [r for r in probes if start <= int(r['journey'][6:])/2 < end]
    # Backlog counts scheduled purchases and probes still waiting at each boundary.
    def waiting(t):
        return (sum(r['scheduled'] < t <= r['at'] for r in purchases)
                + sum(int(r['journey'][6:])/2 < t <= r['at'] + r['elapsed_ms']/1000 for r in probes))

    return dict(start=start, end=end, completed=sum(r['ok'] and start <= r['at'] < end for r in purchases),
                p95_ms=percentile([r['elapsed_ms'] for r in reads], 95),
                backlog_change=waiting(end)-waiting(start),
                healthy=(len(checks) == 15 and len(reads) == 60 and all(r['ok'] for r in checks)
                         and all(r['http_status'] == 200 and not r['body'].get('invalid_response')
                                 for r in reads)))


def compare(control, trial, restored, duration):
    # Slide by one second. Each candidate consists of three disjoint windows.
    best = None
    for start in range(math.ceil(restored), duration - 89):
        windows = []
        for t in range(start, start+90, 30):
            ref, row = window(control, t), window(trial, t)
            ok = (ref['healthy'] and ref['completed'] > 0 and ref['backlog_change'] <= 0
                  and row['healthy'] and row['backlog_change'] <= 0
                  and row['completed'] >= .95 * ref['completed']
                  and row['p95_ms'] <= 1.2 * ref['p95_ms'])
            windows.append(dict(control=ref, observed=row, passed=ok))
        if best is None or sum(w['passed'] for w in windows) > sum(w['passed'] for w in best):
            best = windows
        if all(w['passed'] for w in windows):
            return dict(sustained_s=round(start + 90 - restored, 3), windows=windows)
    return dict(sustained_s=None, observed_s=round(duration-restored, 3), best_attempt=best)


def analyze(control, trial):
    def load(folder):
        replay(folder)
        return (json.loads((folder/'plan.json').read_text()),
                list(map(json.loads, (folder/'traffic.jsonl').read_text().splitlines())))
    ref, baseline = load(control)
    plan, rows = load(trial)
    events = json.loads((trial/'events.json').read_text())
    if (ref['scenario'] != 'control' or plan['scenario'] not in ('app', 'db', 'overload')
            or any(plan.get(k) != ref.get(k) for k in ('variant', 'seats', 'seconds', 'seed', 'runtime'))):
        raise ValueError('Provide a matching control and fault trial')
    restored = 15 if plan['scenario'] == 'overload' else events['restore_command']
    if not 0 < restored < plan['seconds']:
        raise ValueError('Invalid restoration time')
    return compare(baseline, rows, restored, plan['seconds'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('control', type=Path)
    parser.add_argument('trial', type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(args.control, args.trial), indent=2))
