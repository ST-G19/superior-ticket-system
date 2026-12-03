"""FR-S-002; BR-001; RR-06a,07a,10a/c,11a: real PostgreSQL connections."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from django.db import connections
from tickets import services as s
from tickets.models import Account, Claim, Order
from tickets.rules import RuleError
pytestmark=pytest.mark.django_db(transaction=True)

def race(w,attempts):
    barrier=Barrier(len(attempts))
    def worker(attempt):
        actor_id,seats=attempt
        try:
            actor=Account.objects.get(pk=actor_id)
            barrier.wait(timeout=10)
            try:
                order=s.create_order(actor,w.show.pk,[w.seats[i].pk for i in seats],['Guest']*len(seats),w.contact)
                return str(order.pk)
            except RuleError: return None
        finally: connections.close_all()
    with ThreadPoolExecutor(max_workers=len(attempts)) as pool: return list(pool.map(worker,attempts))

def test_two_customers_compete_for_same_seat(world):
    results=race(world,[(world.customer.pk,[0]),(world.other.pk,[0])])
    assert sum(x is not None for x in results)==1
    assert Order.objects.count()==Claim.objects.count()==1

def test_concurrent_same_customer_cannot_exceed_two(world):
    results=race(world,[(world.customer.pk,[0]),(world.customer.pk,[1]),(world.customer.pk,[2])])
    assert sum(x is not None for x in results)==2
    assert Claim.objects.count()==2

def test_concurrent_multi_seat_order_never_partially_reserves(world):
    results=race(world,[(world.customer.pk,[0,1]),(world.other.pk,[1,2])])
    assert sum(x is not None for x in results)==1
    assert Claim.objects.count()==2 and Order.objects.count()==1
