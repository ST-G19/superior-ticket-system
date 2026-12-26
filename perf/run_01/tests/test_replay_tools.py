import json
from zipfile import ZipFile

import pytest

from perf.run_01.campaign import plans
from perf.run_01.evidence import bundle
from perf.run_01.load_replay import replay
from perf.run_01.load_summary import late_commits
from perf.run_01.tests.test_load_audit import fixture, stamp
from scripts.reconcile_tickets import expected_rejection, LIMIT, SEAT_TAKEN


def test_matrix_is_paired_and_alternates_order():
    rows = list(plans())
    assert len({r['name'] for r in rows}) == len(rows) == 24
    for seed in (26, 42, 73):
        pairs = [p for p in rows if p['seed'] == seed and p['scenario'] == 'normal']
        assert [p['variant'] for p in pairs[:2]] == (
            ['batch', 'baseline'] if seed == 42 else ['baseline', 'batch'])
        assert all(p['seconds'] == 180 and p['warmup'] == 60 for p in pairs)


def test_race_rejections_have_different_meanings():
    row = dict(operation='checkout', journey='races-pair-1', body={'detail': SEAT_TAKEN})
    assert expected_rejection(row, 'races')
    row['journey'] = 'races-limit-paid-1'
    assert not expected_rejection(row, 'races')
    row['body']['detail'] = LIMIT
    assert expected_rejection(row, 'races')


def test_confirmed_late_write_requires_unique_durable_match():
    _, rows, snapshot = fixture()
    snapshot['captured_at'] = stamp(3)
    server = {'one': {'status': 201}}
    rows[0].update(http_status=None, order_id=None)
    assert late_commits(rows, server, snapshot) == 1
    assert late_commits(rows, server, snapshot, {'x'}) == 0
    assert late_commits(rows * 2, server, snapshot) == 0
    rows[0]['started_at'] = stamp(2)
    assert late_commits(rows, server, snapshot) == 0


def test_offline_archive_cannot_include_login_or_mask_tampering(tmp_path):
    from perf.run_01.load_audit import audit
    from scripts.reconcile_tickets import reconcile
    root = tmp_path / 'runs'
    run = root / 'D1'
    run.mkdir(parents=True)
    manifest, _, snapshot = fixture()
    manifest['scenario'] = 'show'
    snapshot.update(captured_at=stamp(4), orders=[], tickets=[], claims=[])
    row = dict(run_id='test', request_id='one', operation='show', body={}, journey='show-0',
               http_status=200, elapsed_ms=99, at=0, lag_ms=0)
    objects = {'plan': dict(scenario='show', targets=1, rate=1, seconds=1),
               'manifest': manifest, 'events': {'wall_seconds': 3}, 'snapshot': snapshot,
               'audit': audit(manifest, [row], snapshot, 'show'), 'ledger': reconcile(manifest, [], snapshot)}
    for name, value in objects.items():
        (run / (name + '.json')).write_text(json.dumps(value))
    (run / 'traffic.jsonl').write_text(json.dumps(row))
    (run / 'server.jsonl').write_text(json.dumps({'request_id': 'one'}))
    (run / 'requests.jsonl').write_text('')
    (run / 'credentials.json').write_text('private')
    dest = tmp_path / 'evidence.zip'
    assert bundle(root, dest, count=1)[0]['ledger'] == 'PASS'
    with ZipFile(dest) as z:
        assert not any('credentials' in name for name in z.namelist())
        assert 'SHA256SUMS' in z.namelist()
    (run / 'ledger.json').write_text('{}')
    with pytest.raises(ValueError, match='ledger differs'):
        replay(run)
    (run / 'manifest.json').write_text(json.dumps(dict(manifest, login='secret')))
    with pytest.raises(ValueError, match='credential'):
        bundle(root, tmp_path / 'invalid.zip')
