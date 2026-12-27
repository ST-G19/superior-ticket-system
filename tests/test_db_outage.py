"""A database outage must not leak connection details or create duplicate orders."""
import uuid
from unittest.mock import patch

import pytest
from django.db import InterfaceError, OperationalError

from tickets.models import Order, Claim
from tickets.api import _issue_token

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize("error", [OperationalError, InterfaceError])
def test_public_show_unavailable(client, error):
    with patch('tickets.api.service.show_details', side_effect=error('private db address')):
        response = client.get('/api/v1/shows/1')
    assert response.status_code == 503
    assert response['Retry-After'] == '2'
    assert response['Cache-Control'] == 'no-store'
    assert response.json()['detail'] and b'private db address' not in response.content


def test_outage_before_or_after_checkout_commit(client, world):
    key = str(uuid.uuid4())
    client.defaults.update(HTTP_AUTHORIZATION='Bearer ' + _issue_token(world.customer),
                           HTTP_IDEMPOTENCY_KEY=key)
    def submit():
        return client.post(f'/api/v1/shows/{world.show.pk}/checkout',
                           dict(world.contact, seats=[world.seats[0].pk], holders=['Ada']),
                           content_type='application/json')
    with patch('tickets.api.service.create_order', side_effect=OperationalError()):
        assert submit().status_code == 503
    assert not Order.objects.exists()
    with patch('tickets.api._order_data', side_effect=OperationalError()):
        assert submit().status_code == 503
    order = client.get(f'/api/v1/checkouts/{key}').json()
    again = submit()
    assert again.status_code == 200 and again.json()['id'] == order['id']
    assert Order.objects.count() == Claim.objects.count() == 1


def test_schema_advertises_unavailability(client):
    ops = client.get('/api/v1/openapi.json').json()['paths']
    assert '503' in ops['/api/v1/shows/{show_id}/checkout']['post']['responses']
