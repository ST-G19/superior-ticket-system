"""Verify same-key resubmission separately, after the timed DB recovery snapshot."""
import json
import time


def verify(traffic, data):
    originals = {r['request_id']: r for r in traffic
                 if r.get('operation') == 'checkout' and r['http_status'] == 503}
    pairs = data['pairs']
    if not originals or len(pairs) != len(originals) or set(originals) != set(pairs):
        raise ValueError('Missing or unexpected unavailable checkouts')
    snapshot = data['snapshot']
    ids = set()
    for rid, attempts in pairs.items():
        original = originals[rid]
        key = original['checkout_key']
        if not key or original['retry_after'] != '2' or snapshot['run_id'] != original['run_id']:
            raise ValueError('Wrong retry contract or run')
        if len(attempts) != 2 or [r['http_status'] for r in attempts] not in ([201,200], [200,200]):
            raise ValueError('Expected one new or replayed order and one replay')
        orders = [o for o in snapshot['orders'] if o.get('checkout_key') == key
                  and o['customer_id'] == original['customer_id']]
        if len(orders) != 1 or orders[0]['show_id'] != original['show_id'] or orders[0]['status'] != 'pending':
            raise ValueError('Expected one pending order for the buyer and key')
        oid = orders[0]['id']
        if oid in ids:
            raise ValueError('Shared retry result')
        ids.add(oid)
        for attempt in attempts:
            if (any(attempt[k] != original[k] for k in ('operation','customer_id','show_id','seat_ids','checkout_key','run_id'))
                    or attempt['order_id'] != oid or attempt['body']['id'] != oid):
                raise ValueError('Checkout intent or returned order changed')
        for field in ('tickets','claims'):
            seats = sorted(t['seat_id'] for t in snapshot[field] if t['order_id'] == oid)
            if seats != sorted(original['seat_ids']):
                raise ValueError('Wrong seat assignment')
    return len(ids)


def probe(folder, manifest, traffic, t0):
    from perf.run_01.load_traffic import request, tokens
    from perf.run_01.load_snapshot import database_snapshot
    failures = [r for r in traffic if r.get('operation') == 'checkout' and r['http_status'] == 503]
    if not failures:
        return
    auth = tokens(manifest)
    pairs = {}
    for row in failures:
        attempts = pairs[row['request_id']] = []
        buyer = next(c for c in manifest['customers'] if c['id'] == row['customer_id'])
        show = next(s for s in manifest['shows'] if s['id'] == row['show_id'])
        # Respect Retry-After even on shorter custom runs.
        time.sleep(max(0, t0 + row['at'] + row['elapsed_ms']/1000 + 2 - time.monotonic()))
        for _ in range(2):
            request(manifest, attempts.append, t0, 'checkout', buyer, auth[buyer['id']], show,
                    row['seat_ids'], journey=row['journey'], retry_key=row['checkout_key'])
    data = dict(pairs=pairs, snapshot=database_snapshot(manifest))
    (folder/'retry.json').write_text(json.dumps(data))
    print('Verified retry pairs:', verify(traffic, data), flush=True)
