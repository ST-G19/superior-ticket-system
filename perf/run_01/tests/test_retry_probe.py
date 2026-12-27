from copy import deepcopy

import pytest

from perf.run_01.retry_probe import verify
from perf.run_01.tests.test_load_audit import fixture


def test_post_recovery_retries_require_matching_snapshot():
    _, [row], snapshot = fixture()
    row['checkout_key'] = snapshot['orders'][0]['checkout_key'] = 'purchase'
    failed = dict(row, http_status=503, request_id='first', retry_after='2', order_id=None)
    attempts = [row, dict(row, http_status=200, request_id='second')]
    evidence = dict(snapshot=snapshot, pairs={'first': attempts})
    assert verify([failed], evidence) == 1
    for field in ('claims', 'tickets', 'orders'):
        bad = deepcopy(evidence)
        bad['snapshot'][field] *= 2
        with pytest.raises(ValueError):
            verify([failed], bad)
    attempts[1]['checkout_key'] = 'unrelated'
    with pytest.raises(ValueError):
        verify([failed], evidence)
