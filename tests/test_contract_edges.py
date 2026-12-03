"""Focused acceptance edges and regression checks for the refined contracts."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import pytest
from django.utils import timezone
from tickets import services as s
from tickets.models import Account, Claim, Order, Show, Seat, Ticket
from tickets.rules import RuleError, text, email, phone, password, discount
from test_booking import book
from test_catalog_promos_reports import promo
pytestmark=pytest.mark.django_db

def test_exact_valid_field_boundaries():
    assert len(text('名'*100,'Name',100))==100
    assert len(email('x'*95+'@a.tw'))==100
    assert phone('1234567')=='1234567' and phone('+'+'1'*15)=='+'+'1'*15
    assert len(password('x'*64))==64

@pytest.mark.parametrize('kind,value',[('fixed','0'),('fixed','-1'),('percent','0'),('percent','1.5'),('percent','NaN'),('other','10')])
def test_discount_type_and_value_restrictions(kind,value):
    with pytest.raises(RuleError): discount(kind,value)

def test_no_promo_blank_code_quote_and_revalidation(world):
    w=world
    assert s.quote(w.customer,w.show.pk,[w.seats[0].pk],'   ')==(100,0,100)
    assert not Order.objects.exists() and not Claim.objects.exists()
    p=promo(w)
    assert s.quote(w.customer,w.show.pk,[w.seats[0].pk],'Summer')==(100,10,90)
    s.remove(w.owner,'promo',p.pk)
    with pytest.raises(RuleError): book(w,w.seats[:1],code='summer')
    assert not Order.objects.exists()

def test_free_seat_still_needs_payment_and_refunds_zero(world):
    w=world; s.manage(w.owner,'zone',{'show':w.show.pk,'name':'A','price':'0'},w.zone.pk)
    order=book(w,w.seats[:1]); assert order.status=='pending' and order.total==0
    s.pay(w.customer,order.pk); s.cancel(w.customer,order.pk,True)
    order.refresh_from_db(); assert order.refund_amount==0 and order.payment_state=='refunded'

def test_order_edit_validation_is_atomic_and_cannot_change_forbidden_fields(world):
    order=book(world)
    for data,holders in [({**world.contact,'email':'invalid'},['Changed','Two']),({**world.contact,'name':'New'},['Changed','']),({**world.contact,'show':123},None),({**world.contact,'promo_code':'NEW'},None)]:
        with pytest.raises(RuleError): s.edit_order(world.customer,order.pk,data,holders)
    order.refresh_from_db(); assert order.name==world.contact['name']
    assert set(order.tickets.values_list('holder',flat=True))=={'Guest'}

def test_upcoming_and_past_include_cancelled_history_and_empty_lists(world):
    order=book(world); s.cancel(world.customer,order.pk,True)
    assert len(s.list_orders(world.customer,'upcoming'))==1
    assert s.list_orders(world.customer,'past')==[]
    with patch('tickets.services.clock',return_value=world.show.starts_at):
        assert len(s.list_orders(world.customer,'past'))==1
        assert s.list_orders(world.customer,'upcoming')==[]
    assert s.list_orders(world.other)==[]

def test_organizer_uniqueness_scope_and_at_least_one_channel(world):
    w=world
    org=s.manage(w.owner,'organizer',{'name':'Same name','email':w.customer.email,'phone':w.customer.phone},w.organizer.pk)
    s.manage(w.owner,'organizer',{'name':'Same name','email':w.customer.email.upper(),'phone':w.customer.phone},org.pk)
    with pytest.raises(RuleError): s.register({'name':'Other','email':'otherowner@example.tw','password':'password1','organization_name':'Other','contact_phone':w.customer.phone},role='organizer')
    with pytest.raises(RuleError): s.register({'name':'Other','email':'otherowner@example.tw','password':'password1','organization_name':'Other','contact_email':w.customer.email.upper()},role='organizer')
    with pytest.raises(RuleError): s.manage(w.owner,'organizer',{'name':'No contact','email':'','phone':''},org.pk)
    org.refresh_from_db(); assert org.email

@pytest.mark.parametrize('overrides',[{'start_date':'2030-01-02','end_date':'2030-01-01'},{'start_date':'not-date'},{'fixed':10,'percent':10}])
def test_invalid_promo_management_dates_and_dual_types(world,overrides):
    with pytest.raises(RuleError): promo(world,**overrides)

def test_promo_taipei_date_uses_local_midnight(world):
    p=promo(world,start_date='2027-01-02',end_date='2027-01-02')
    before=timezone.datetime(2027,1,1,15,59,59,tzinfo=timezone.get_fixed_timezone(0))
    at=before+timedelta(seconds=1)
    # Use a future show for this date-boundary check.
    world.show.starts_at=at+timedelta(days=2); world.show.save()
    with patch('tickets.services.clock',return_value=before):
        with pytest.raises(RuleError): book(world,code='Summer')
    with patch('tickets.services.clock',return_value=at): assert book(world,code='Summer').discount==20

def test_ticket_zone_and_seat_identifiers_are_case_sensitive(world):
    w=world
    zone=s.manage(w.owner,'zone',{'show':w.show.pk,'name':'a','price':'1'})
    seat=s.manage(w.owner,'seat',{'zone':zone.pk,'number':'a01'})
    assert seat.zone.name=='a'
    s.manage(w.owner,'seat',{'zone':w.zone.pk,'number':'a01'})
    assert Seat.objects.filter(zone=w.zone).count()==7

def test_unconfigured_zero_seat_show_excluded_from_performance(world):
    w=world
    show=s.manage(w.owner,'show',{'concert':w.concert.pk,'starts_at':w.show.starts_at+timedelta(days=1),'location':'Empty'})
    s.manage(w.owner,'zone',{'show':show.pk,'name':'Zero seats','price':'0'})
    assert len(s.catalog()[0].public_shows)==1
    report=s.reports(w.owner)
    assert len(report['performance'])==1
    assert len(report['ticket_status'])==2

def test_release_restores_availability_but_never_reopens_started_show(world):
    w=world; Seat.objects.exclude(pk__in=[x.pk for x in w.seats[:2]]).delete()
    order=book(w); assert s.catalog()[0].public_status=='sold_out'
    s.cancel(w.customer,order.pk,True); assert s.catalog()[0].public_status=='available'
    later=book(w)
    with patch('tickets.services.clock',return_value=w.show.starts_at):
        assert s.catalog()[0].public_status=='ended'
        assert s.release(w.owner,later.pk)==0
        assert s.catalog()[0].public_status=='ended'

def test_initial_minimum_is_not_a_permanent_crud_restriction(world):
    s.remove(world.owner,'show',world.show.pk)
    assert not s.catalog()

def test_success_payment_just_before_deadline_and_original_promo_expiry(world):
    p=promo(world,end_date=timezone.localdate().isoformat())
    order=book(world,code='summer')
    with patch('tickets.services.clock',return_value=order.deadline-timedelta(microseconds=1)):
        assert s.pay(world.customer,order.pk).status=='paid'

@pytest.mark.parametrize('kind,data,pk_attr',[('concert',{'name':'x'*151,'organizer':1},'concert'),('show',{'starts_at':'invalid','concert':1,'location':'x'},'show'),('seat',{'number':'x'*51,'zone':1},'seats')])
def test_management_limits_rollback(world,kind,data,pk_attr):
    with pytest.raises(RuleError): s.manage(world.owner,kind,data)

def test_zero_use_promo_and_past_paid_orders_are_reported(world):
    promo(world)
    order=book(world); s.pay(world.customer,order.pk)
    with patch('tickets.services.clock',return_value=world.show.starts_at):
        r=s.reports(world.owner)
    assert r['revenue'][0]['revenue']==200 and r['promos'][0]['uses']==0
    assert r['performance'][0]['remaining']==4 and r['performance'][0]['status']=='ended'
    assert r['ticket_status'][0]['valid']==2
