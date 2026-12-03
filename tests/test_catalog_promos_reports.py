"""FR-C-006–010,013,018,021; FR-M-027–031; DR-001–004; RR-02a/b,05a/b/c,14a,16a/b,17a,18a/b."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
import pytest
from django.utils import timezone
from tickets import services as s
from tickets.models import Concert, Show, Zone, Seat, Promo
from tickets.rules import RuleError
from test_booking import book
pytestmark=pytest.mark.django_db

def promo(w,**kw):
    return s.manage(w.owner,'promo',{'code':'Summer','enabled':True,'kind':'percent','value':'10',**kw})

def test_catalog_status_aggregation_and_unconfigured_hidden(world):
    w=world; now=timezone.now()
    empty=Concert.objects.create(name='Hidden',organizer=w.organizer)
    Show.objects.create(concert=empty,starts_at=w.show.starts_at,location='No seats')
    assert [(c.name,c.public_status) for c in s.catalog()]==[(w.concert.name,'available')]
    # Fill actual capacity through valid two-ticket orders, not a status flag.
    for i in range(3):
        from tickets.models import Account
        from django.contrib.auth.hashers import make_password
        actor=Account.objects.create(role='customer',name=f'Buyer{i}',email=f'b{i}@x.tw',email_key=f'b{i}@x.tw',phone=f'09876543{i:02}',password_hash=make_password('password1'))
        o=book(w,w.seats[i*2:i*2+2],actor); s.pay(actor,o.pk)
    assert s.catalog()[0].public_status=='sold_out'
    with patch('tickets.services.clock',return_value=w.show.starts_at):
        assert s.catalog()[0].public_status=='ended'

def test_sold_out_does_not_block_own_payment(world):
    Seat.objects.exclude(pk__in=[x.pk for x in world.seats[:2]]).delete()
    order=book(world)
    assert s.catalog()[0].public_status=='sold_out'
    s.pay(world.customer,order.pk)
    assert s.get_order(world.customer,order.pk).status=='paid'

def test_concert_mixed_status_priority(world):
    w=world
    show=s.manage(w.owner,'show',{'concert':w.concert.pk,'starts_at':timezone.now()-timedelta(days=1),'location':'Past'})
    z=s.manage(w.owner,'zone',{'show':show.pk,'name':'A','price':'1'})
    s.manage(w.owner,'seat',{'zone':z.pk,'number':'1'})
    assert s.catalog()[0].public_status=='available'

def test_promo_snapshots_survive_changes_removal_and_payment(world):
    p=promo(world); order=book(world,code=' sUMMER ')
    assert order.subtotal==200 and order.discount==20 and order.total==180 and order.promo_code=='Summer'
    s.manage(world.owner,'promo',{'code':'Summer','enabled':False,'kind':'fixed','value':'200'},p.pk)
    s.remove(world.owner,'promo',p.pk)
    s.manage(world.owner,'zone',{'show':world.show.pk,'name':'A','price':'300'},world.zone.pk)
    s.pay(world.customer,order.pk)
    order.refresh_from_db(); assert order.total==180 and order.tickets.first().unit_price==100
    with pytest.raises(RuleError): promo(world,code='SUMMER')
    with pytest.raises(RuleError): s.manage(world.owner,'promo',{'code':'Summer','enabled':True,'kind':'fixed','value':1},p.pk)

@pytest.mark.parametrize('overrides',[{'enabled':False},{'end_date':'2000-01-01'},{'start_date':'2099-01-01'}])
def test_invalid_promo_blocks_whole_order(world,overrides):
    promo(world,**overrides)
    with pytest.raises(RuleError): book(world,code='summer')
    assert not world.customer.orders.exists()

def test_promo_inclusive_taipei_dates_and_zero_payment(world):
    date=timezone.localdate().isoformat()
    promo(world,start_date=date,end_date=date,kind='percent',value='100')
    order=book(world,code='SUMMER'); assert order.total==0 and order.status=='pending'
    s.pay(world.customer,order.pk); s.cancel(world.customer,order.pk,True)
    order.refresh_from_db(); assert order.refund_amount==0 and order.refunded_at

def test_reports_count_orders_tickets_history_and_removed_promos(world):
    w=world; p=promo(w)
    paid=book(w,code='summer'); s.pay(w.customer,paid.pk)
    cancelled=book(w,w.seats[2:4],w.other); s.cancel(w.other,cancelled.pk,True)
    pending=book(w,w.seats[2:3],w.other)
    s.remove(w.owner,'promo',p.pk)
    r=s.reports(w.owner)
    assert r['sales'][0]['tickets']==2 and r['sales'][0]['orders']==1
    assert r['revenue'][0]['revenue']==180
    assert r['ticket_status'][0]=={'show':str(w.show),'pending':1,'valid':2,'cancelled':2,'total':5}
    row=r['performance'][0]
    assert (row['capacity'],row['sold'],row['reserved'],row['remaining'],row['revenue'],row['sold_percent'])==(6,2,1,3,Decimal('180'),Decimal('33.33'))
    assert r['promos'][0]['uses']==1 and r['promos'][0]['discount']==20 and r['promos'][0]['removed']
    s.cancel(w.customer,paid.pk,True)
    r=s.reports(w.owner)
    assert r['revenue'][0]['revenue']==0 and r['promos'][0]['uses']==0

def test_reports_expire_before_snapshot_and_protect_organizer(world):
    order=book(world)
    for actor in [None,world.customer]:
        with pytest.raises(RuleError): s.reports(actor)
    with patch('tickets.services.clock',return_value=order.deadline): r=s.reports(world.owner)
    assert r['performance'][0]['reserved']==0 and r['ticket_status'][0]['cancelled']==2

def test_reports_zero_rows_and_empty_lists(world):
    r=s.reports(world.owner)
    assert r['sales'][0]['orders']==0 and r['revenue'][0]['revenue']==0
    s.remove(world.owner,'concert',world.concert.pk)
    assert all(rows==[] for rows in s.reports(world.owner).values())
