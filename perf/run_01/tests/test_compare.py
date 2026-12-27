from collections import Counter
import json
import time
from uuid import UUID

from perf.run_01.compare import matrix
from perf.run_01 import load_traffic
from perf.run_01.load_audit import audit
from perf.run_01.tests.test_load_audit import fixture


def test_balanced_experiments():
    rows = list(matrix())
    assert len(set(rows)) == len(rows)
    assert Counter(r[0] for r in rows) == dict(sales=36, daily=12, recovery=3, steps=8, limits=3)
    for v in 'ABC':
        assert sum(r[:2] == ('sales',v) for r in rows) == 12


def test_wire_key_and_trace_are_distinct(monkeypatch):
    received = []
    class Connection:
        status = 201
        def __init__(self, *args, **kwargs): pass
        def request(self, method, path, data, headers): received.append(headers)
        def getresponse(self): return self
        def read(self): return json.dumps({'id':'1'}).encode()
        def close(self): pass
    monkeypatch.setattr(load_traffic, 'HTTPConnection', Connection)
    rows = []
    for keyed in (False, True):
        load_traffic.request(dict(run_id='r', keyed=keyed, concert_id=1), rows.append,
                             time.monotonic(), 'checkout', dict(id=1,name='A',email='e',phone='p'),
                             'token', dict(id=1), [1])
    assert 'Idempotency-Key' not in received[0]
    assert received[1]['Idempotency-Key'] == rows[1]['checkout_key']
    assert UUID(rows[1]['checkout_key']) != UUID(rows[1]['request_id'])


def test_checkout_key_must_match_snapshot():
    manifest, rows, snapshot = fixture()
    manifest['keyed'] = True
    rows[0]['checkout_key'] = 'x'
    snapshot['orders'][0]['checkout_key'] = 'y'
    assert audit(manifest, rows, snapshot, 'normal')['status'] == 'FAIL'
    rows[0]['checkout_key'] = 'y'
    assert audit(manifest, rows, snapshot, 'normal')['status'] == 'PASS'
