"""A buyer may have lost the HTTP response while the database committed."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import connections
from django.test import Client

from tickets.models import Claim, Order, Ticket
from tickets.api import _issue_token

pytestmark = pytest.mark.django_db(transaction=True)


def buyer(account):
    return Client(HTTP_AUTHORIZATION='Bearer ' + _issue_token(account))


def checkout(client, world, key, seat=0):
    payload = dict(world.contact, seats=[world.seats[seat].pk], holders=['Ada'])
    return client.post(f'/api/v1/shows/{world.show.pk}/checkout', payload,
                       content_type='application/json', HTTP_IDEMPOTENCY_KEY=str(key))


def test_recover_after_lost_reply_without_disclosing_another_buyers_order(world):
    key = uuid.uuid4()
    path = f'/api/v1/checkouts/{key}'
    customer, other = buyer(world.customer), buyer(world.other)
    assert customer.get(path).status_code == 404
    assert checkout(customer, world, key).status_code == 201  # discard the body
    found = customer.get(path)
    assert found.status_code == 200
    assert found.json()['status'] == 'pending'
    assert other.get(path).status_code == 404
    assert Client().get(path).status_code == 401
    retry = checkout(customer, world, key)
    assert retry.status_code == 200 and retry.json() == found.json()
    assert checkout(customer, world, key, 1).status_code == 409
    assert Order.objects.count() == Claim.objects.count() == 1
    assert checkout(other, world, key, 1).status_code == 201
    assert other.get(path).json()['id'] != found.json()['id']


@pytest.mark.parametrize('discard_first', [False, True])
def test_concurrent_retry_and_paid_cancelled_history(world, discard_first):
    key, gate = uuid.uuid4(), Barrier(2)
    if discard_first:
        assert checkout(buyer(world.customer), world, key).status_code == 201
    def submit():
        try:
            client = buyer(world.customer)
            gate.wait(timeout=10)
            return checkout(client, world, key)
        finally:
            connections.close_all()
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(r.status_code for r in replies) == ([200, 200] if discard_first else [200, 201])
    assert replies[0].json() == replies[1].json()
    assert Order.objects.count() == Ticket.objects.count() == Claim.objects.count() == 1
    client = buyer(world.customer)
    path = '/api/v1/orders/' + replies[0].json()['id']
    def pay():
        return client.post(path + '/pay', {'result': 'success'}, content_type='application/json').json()
    first = pay()
    assert first['paid_at'] and pay()['paid_at'] == first['paid_at']
    assert checkout(client, world, key).json()['status'] == 'paid'
    assert client.post(path + '/cancel').status_code == 200
    assert checkout(client, world, key).json()['payment_state'] == 'refunded'
    assert not Claim.objects.exists() and Order.objects.count() == 1


def test_bad_key_does_not_create_order(world):
    assert checkout(buyer(world.customer), world, 'invalid').status_code in {400, 422}
    assert not Order.objects.exists()
