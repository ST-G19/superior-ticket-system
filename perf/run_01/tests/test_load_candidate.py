"""Compare both runtime modes using the same PostgreSQL fixtures."""
from decimal import Decimal

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from django.test import override_settings
from tickets import services
from tickets.models import Seat, Zone


def shape(view):
    return view.public_status, [
        (zone.pk, [(seat.pk, seat.public_status) for seat in seats])
        for zone, seats in view.seat_rows
    ]


@pytest.mark.django_db
def test_batch_matches_occupancy_order_expiry_and_sale(world, monkeypatch):
    now = timezone.now()
    monkeypatch.setattr(services, 'clock', lambda: now)
    zone = Zone.objects.create(show=world.show, name='B', price=Decimal('500'))
    extra = Seat.objects.create(zone=zone, number='B01')
    order = services.create_order(world.customer, world.show.pk,
                                  [world.seats[0].pk], ['First'], world.contact)
    paid = services.create_order(world.other, world.show.pk, [extra.pk], ['Second'], world.contact)
    services.pay(world.other, paid.pk)

    def check():
        with override_settings(BATCH_SEAT_LOOKUP=False):
            original = services.show_details(world.show.pk)
        with override_settings(BATCH_SEAT_LOOKUP=True):
            candidate = services.show_details(world.show.pk)
        assert shape(original) == shape(candidate)
        return candidate

    assert check().seat_rows[0][1][0].public_status == 'reserved'
    now = order.deadline
    assert check().seat_rows[0][1][0].public_status == 'available'
    assert order.claims.count() == 1
    services.cancel(world.other, paid.pk, confirmed=True)
    check()
    now = world.show.starts_at
    assert check().public_status == 'ended'


@pytest.mark.django_db
def test_batch_has_constant_sql_count_for_fixed_zones(world, settings):
    settings.BATCH_SEAT_LOOKUP = True
    def queries():
        with CaptureQueriesContext(connection) as captured:
            services.show_details(world.show.pk)
        return len(captured)

    count = queries()
    Seat.objects.bulk_create([Seat(zone=world.zone, number=f'B{i}') for i in range(100)])
    assert queries() == count
