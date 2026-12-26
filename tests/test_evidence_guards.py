"""Known-bad traces that previously passed or hid a new order."""
import subprocess
import sys

import pytest

from scripts.reconcile_tickets import reconcile
from test_reconciliation import example


@pytest.mark.parametrize('scenario,reason,expected', [
    ('race', 'A selected seat is reserved or sold. Please choose again.', 'PASS'),
    ('race', 'Each customer may hold at most two tickets per show.', 'FAIL'),
    ('limit-paid', 'A selected seat is reserved or sold. Please choose again.', 'FAIL'),
    ('normal', 'Unknown error', 'FAIL'),
    ('flash', '', 'INCONCLUSIVE'),
])
def test_rejection_reason_must_match_scenario(scenario, reason, expected):
    manifest, rows, snapshot = example()
    manifest['scenario'] = scenario
    rows.append(dict(rows[0], request_id='b', customer_id=2, http_status=400,
                     body={'detail': reason}, order_id=None))
    assert reconcile(manifest, rows, snapshot)['status'] == expected


@pytest.mark.parametrize('op', ['query', 'cancel', 'pay'])
def test_unanswered_non_checkout_cannot_explain_untraced_order(op):
    manifest, rows, snapshot = example()
    rows[0].update(operation=op, http_status=None)
    assert reconcile(manifest, rows, snapshot)['status'] == 'FAIL'


@pytest.mark.parametrize('change', ['earlier', 'wrong_id', 'after_snapshot'])
def test_timeout_cannot_explain_unrelated_order(change):
    manifest, rows, snapshot = example()
    rows[0].update(http_status=None, order_id=None, body={'detail': 'TimeoutError'})
    snapshot['orders'][0]['created_at'] = rows[0]['started_at']
    if change == 'earlier':
        snapshot['orders'][0]['created_at'] = '2029-12-31T23:59:59+00:00'
    if change == 'wrong_id':
        rows[0]['order_id'] = 'unexpected'
    if change == 'after_snapshot':
        snapshot['orders'][0]['created_at'] = '2030-01-01T00:00:04+00:00'
    result = reconcile(manifest, rows, snapshot)
    assert result['status'] == 'FAIL'
    assert result['findings'][0]['candidate_order_ids'] == []


def test_pending_writes_cannot_pass():
    manifest, rows, snapshot = example()
    snapshot['unsettled_request_ids'] = ['a']
    assert reconcile(manifest, rows, snapshot)['status'] == 'INCONCLUSIVE'


@pytest.mark.parametrize('kind', ['missing', 'empty', 'partial'])
def test_replay_requires_complete_inputs(tmp_path, kind):
    root = tmp_path / 'runs'
    if kind != 'missing':
        root.mkdir()
    if kind == 'partial':
        (root / 'S1').mkdir()
        (root / 'S1/plan.json').write_text('{}')
    result = subprocess.run([sys.executable, '-m', 'perf.run_01.load_replay', str(root)],
                            text=True, capture_output=True)
    assert result.returncode != 0 and result.stderr
