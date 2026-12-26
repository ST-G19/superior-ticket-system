from perf.run_01.sustained import compare


def healthy():
    return ([dict(journey=f'probe-{i}', at=i/2, elapsed_ms=50, http_status=200, body={}) for i in range(220)]
            + [dict(scheduled=t, checkpoint='purchase', at=t+.3, ok=True) for t in range(1, 110, 2)])


def test_full_windows_include_startup_delay():
    control, rows = healthy(), healthy()
    rows[32]['http_status'] = 503
    assert compare(control, rows, 15.2, 110)['sustained_s'] == 91.8
    assert compare(control, rows, 15.2, 40)['sustained_s'] is None


def test_failed_checkout_slow_probes_and_growing_queue():
    control, rows = healthy(), healthy()
    rows[-20]['ok'] = False
    assert compare(control, rows, 15, 110)['sustained_s'] is None
    rows = healthy()
    for row in rows[:220]:
        row['elapsed_ms'] = 61
    assert compare(control, rows, 15, 110)['sustained_s'] is None
    rows = healthy()
    rows[-20]['at'] = 125
    assert compare(control, rows, 15, 110)['sustained_s'] is None
