"""FR-C-011–017,019,020; FR-S-002; BR-001–004; DR-005; RR-03b,04a,06a,07a,08a–c,09a,10a–c,11a,12a,18a/b."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import pytest
from django.utils import timezone
from tickets import services as s
from tickets.models import Order, Ticket, Claim, Show, Zone, Seat
from tickets.rules import RuleError
pytestmark = pytest.mark.django_db

def book(w, seats=None, actor=None, holders=None, code=''):
    selected = seats if seats is not None else w.seats[:2]
    return s.create_order(actor or w.customer,w.show.pk,[x.pk for x in selected],holders or ['Guest']*len(selected),w.contact,code)

def test_atomic_order_reserves_only_on_submit(world):
    w=world
    assert Claim.objects.count()==0
    order=book(w)
    assert order.status=='pending' and order.total==200
    assert order.tickets.count()==2 and order.claims.count()==2
    assert order.deadline==order.created_at+timedelta(minutes=15)
    assert order.name=='Order Contact'
    assert order.customer.name!='Order Contact'

@pytest.mark.parametrize('indices', [[],[0,0],[0,1,2]])
def test_invalid_seat_count_has_no_partial_order(world,indices):
    with pytest.raises(RuleError): book(world,[world.seats[i] for i in indices])
    assert Order.objects.count()==Ticket.objects.count()==Claim.objects.count()==0

def test_unavailable_seat_rejects_entire_order(world):
    book(world,world.seats[:1])
    with pytest.raises(RuleError): book(world,world.seats[:2],world.other)
    assert Order.objects.count()==1 and Claim.objects.count()==1

def test_cross_show_rejected(world):
    show=Show.objects.create(concert=world.concert,starts_at=world.show.starts_at+timedelta(days=1),location='Other')
    zone=Zone.objects.create(show=show,name='B',price=50)
    seat=Seat.objects.create(zone=zone,number='B1')
    with pytest.raises(RuleError): book(world,[world.seats[0],seat])
    assert Order.objects.count()==0

def test_limit_spans_orders_and_is_fixed_to_account(world):
    book(world,world.seats[:1]); book(world,world.seats[1:2])
    s.update_profile(world.customer,{'name':'New','email':'new@example.tw','phone':'0987654321'})
    with pytest.raises(RuleError): book(world,world.seats[2:3])
    assert Claim.objects.count()==2

def test_duplicate_submission_rejected(world):
    first=book(world)
    with pytest.raises(RuleError): book(world)
    assert Order.objects.count()==1 and first.claims.count()==2

@pytest.mark.parametrize('holders', [[''],['x'*101],['Guest','Guest']])
def test_holders_must_match_tickets(world,holders):
    with pytest.raises(RuleError): book(world,world.seats[:1],holders=holders)
    assert Order.objects.count()==0

def test_failure_retry_success_replay_and_lock(world):
    order=book(world)
    deadline=order.deadline
    s.pay(world.customer,order.pk,False)
    order.refresh_from_db(); assert order.status=='pending' and order.deadline==deadline
    s.edit_order(world.customer,order.pk,world.contact,['Changed','Two'])
    s.pay(world.customer,order.pk,True)
    order.refresh_from_db(); paid_at=order.paid_at
    assert order.status=='paid' and order.claims.count()==2
    s.pay(world.customer,order.pk,True)
    order.refresh_from_db(); assert order.paid_at==paid_at and Ticket.objects.count()==2
    with pytest.raises(RuleError): s.edit_order(world.customer,order.pk,world.contact,['Illegal','Two'])
    assert order.tickets.filter(holder='Changed').exists()

def test_deadline_min_and_equal_reject_persists_expiry(world):
    w=world; now=timezone.now()
    w.show.starts_at=now+timedelta(minutes=3); w.show.save()
    with patch('tickets.services.clock',return_value=now): order=book(w)
    assert order.deadline==w.show.starts_at
    with patch('tickets.services.clock',return_value=order.deadline):
        with pytest.raises(RuleError): s.pay(w.customer,order.pk,True)
    order.refresh_from_db()
    assert order.status=='cancelled' and order.cancellation_reason=='expired'
    assert not order.claims.exists()

def test_expiry_releases_limit_and_seats_on_reads(world):
    first=book(world); now=first.deadline
    with patch('tickets.services.clock',return_value=now):
        catalog=s.catalog()
        assert s.get_order(world.customer, first.pk).status=='cancelled'
        first.refresh_from_db(); assert first.status=='pending'
        second=book(world)
    assert second.pk!=first.pk and second.claims.count()==2

def test_paid_order_never_expires(world):
    order=book(world); s.pay(world.customer,order.pk)
    with patch('tickets.services.clock',return_value=order.deadline+timedelta(seconds=1)): s.catalog()
    order.refresh_from_db(); assert order.status=='paid'

def test_missing_reservation_cannot_pay(world):
    order=book(world); order.claims.first().delete()
    with pytest.raises(RuleError): s.pay(world.customer,order.pk)
    order.refresh_from_db(); assert order.status=='pending'

def test_confirmation_refund_and_repeat_cancel(world):
    order=book(world); s.pay(world.customer,order.pk)
    with pytest.raises(RuleError): s.cancel(world.customer,order.pk,False)
    assert Claim.objects.count()==2
    s.cancel(world.customer,order.pk,True)
    order.refresh_from_db(); assert order.refund_amount==Decimal('200.00') and order.refunded_at
    stamp=order.refunded_at
    s.cancel(world.customer,order.pk,True)
    order.refresh_from_db(); assert order.refunded_at==stamp and not order.claims.exists()
    with pytest.raises(RuleError): s.edit_order(world.customer,order.pk,world.contact,['X','Y'])

def test_organizer_cannot_cancel_or_release_paid(world):
    order=book(world); s.pay(world.customer,order.pk)
    for action in [s.cancel,s.release]:
        with pytest.raises(RuleError): action(world.owner,order.pk,True)
    assert Claim.objects.count()==2

def test_organizer_release_pending_and_old_cleanup_cannot_release_resale(world):
    order=book(world)
    with pytest.raises(RuleError): s.release(world.owner,order.pk,False)
    s.release(world.owner,order.pk,True)
    fresh=book(world,actor=world.other)
    assert s.release(world.owner,order.pk)==0
    assert fresh.claims.count()==2

def test_organizer_cleanup_cancelled_residual_is_scoped(world):
    order=book(world); Order.objects.filter(pk=order.pk).update(status='cancelled')
    assert s.release(world.owner,order.pk)==2
    assert Claim.objects.count()==0

def test_customer_time_boundary_for_cancel_edit_and_purchase(world):
    order=book(world); s.pay(world.customer,order.pk)
    with patch('tickets.services.clock',return_value=world.show.starts_at):
        for action in [lambda:s.cancel(world.customer,order.pk,True),lambda:s.edit_order(world.customer,order.pk,world.contact),lambda:book(world,world.seats[2:3],world.other)]:
            with pytest.raises(RuleError): action()

def test_other_customer_and_organizer_cannot_buy_or_operate_as_customer(world):
    order=book(world)
    for action in [lambda:s.get_order(world.other,order.pk),lambda:s.pay(world.other,order.pk),lambda:s.edit_order(world.other,order.pk,world.contact),lambda:s.cancel(world.other,order.pk,True),lambda:book(world,actor=world.owner),lambda:s.create_order(None,world.show.pk,[],[],world.contact)]:
        with pytest.raises(RuleError): action()
    assert s.get_order(world.owner,order.pk).pk==order.pk

def test_contact_edit_does_not_change_account_or_deadline(world):
    order=book(world); before=order.deadline
    new={'name':'New Contact','email':'c@example.tw','phone':'0987654321'}
    s.edit_order(world.customer,order.pk,new,['甲','乙'])
    order.refresh_from_db(); world.customer.refresh_from_db()
    assert order.name=='New Contact' and order.deadline==before and world.customer.name!='New Contact'
    with pytest.raises(RuleError): s.edit_order(world.customer,order.pk,{**new,'total':'0'})
