from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from django.http import HttpResponse
from tickets.admission import CheckoutAdmission


def test_busy_checkout_preserves_reads_and_returns_capacity(rf, settings):
    settings.CHECKOUT_IN_FLIGHT = 1
    entered, release = Event(), Event()
    checkout = '/api/v1/shows/4/checkout'

    def handle(request):
        if request.path == checkout:
            entered.set()
            assert release.wait(5)
        return HttpResponse('ok')

    app = CheckoutAdmission(handle)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(app, rf.post(checkout))
        try:
            assert entered.wait(5)
            busy = app(rf.post(checkout))
            assert busy.status_code == 429 and busy['Retry-After'] == '1'
            assert app(rf.get('/api/v1/checkouts/a')).status_code == 200
            assert app(rf.post('/shows/4/checkout/', {'action': 'preview'})).status_code == 200
        finally:
            release.set()
        assert first.result().status_code == 200
    assert app(rf.post(checkout)).status_code == 200


def test_checkout_exception_does_not_leak_slot(rf, settings):
    settings.CHECKOUT_IN_FLIGHT = 1
    def fail(request):
        raise RuntimeError('simulated failure')
    app = CheckoutAdmission(fail)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            app(rf.post('/api/v1/shows/4/checkout'))
