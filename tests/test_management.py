"""FR-M-005–022; RR-14b,15a/b/c: every management CRUD group."""
from datetime import timedelta
import pytest
from tickets import services as s
from tickets.models import Organizer, Concert, Show, Zone, Seat, Promo
from tickets.rules import RuleError
from test_booking import book
pytestmark=pytest.mark.django_db

def test_owned_crud_and_profile(world):
    w=world
    organizer=s.manage(w.owner,'organizer',{'name':'Studio','email':'studio@example.tw','phone':''},w.organizer.pk)
    concert=s.manage(w.owner,'concert',{'name':'New concert','description':'Hello','organizer':organizer.pk})
    show=s.manage(w.owner,'show',{'concert':concert.pk,'starts_at':w.show.starts_at,'location':'Kaohsiung'})
    zone=s.manage(w.owner,'zone',{'show':show.pk,'name':'VIP','price':'0.00'})
    seat=s.manage(w.owner,'seat',{'zone':zone.pk,'number':'01'})
    promo=s.manage(w.owner,'promo',{'code':'WELCOME','enabled':True,'kind':'percent','value':'10'})
    s.manage(w.owner,'organizer',{'name':'Updated','email':'updated@example.tw'},organizer.pk)
    s.manage(w.owner,'concert',{'name':'Updated','description':'Copy','organizer':organizer.pk},concert.pk)
    s.manage(w.owner,'show',{'concert':concert.pk,'starts_at':show.starts_at+timedelta(days=1),'location':'Taipei'},show.pk)
    s.manage(w.owner,'zone',{'show':show.pk,'name':'B','price':'120.50'},zone.pk)
    s.manage(w.owner,'seat',{'zone':zone.pk,'number':'02'},seat.pk)
    s.manage(w.owner,'promo',{'code':'WELCOME','enabled':False,'kind':'fixed','value':'20'},promo.pk)
    for kind,obj in [('seat',seat),('zone',zone),('show',show),('concert',concert),('promo',promo)]:
        s.remove(w.owner,kind,obj.pk)
    promo.refresh_from_db(); assert promo.removed
    assert not Concert.objects.filter(pk=concert.pk).exists()

@pytest.mark.parametrize('kind,data',[('organizer',{'name':'x'}),('organizer',{'name':'x','phone':'invalid'}),('concert',{'name':'x','organizer':9999}),('show',{'concert':9999,'starts_at':'bad','location':'x'}),('zone',{'show':9999,'name':'x','price':'1'}),('seat',{'zone':9999,'number':'1'}),('promo',{'code':'BAD CODE','kind':'fixed','value':'10'}),('promo',{'code':'P','kind':'percent','value':'101'})])
def test_invalid_management_rejected(world,kind,data):
    with pytest.raises(RuleError): s.manage(world.owner,kind,data)

@pytest.mark.parametrize('kind', ['organizer','concert','show','zone','seat','promo'])
def test_management_requires_organizer(world,kind):
    for actor in [None,world.customer]:
        with pytest.raises(RuleError): s.manage(actor,kind,{})
        with pytest.raises(RuleError): s.remove(actor,kind,1)

def test_configuration_uniqueness(world):
    w=world
    for kind,data in [('organizer',{'name':'other','email':w.organizer.email.upper()}),('show',{'concert':w.concert.pk,'starts_at':w.show.starts_at,'location':'x'}),('zone',{'show':w.show.pk,'name':w.zone.name,'price':'10'}),('seat',{'zone':w.zone.pk,'number':w.seats[0].number})]:
        with pytest.raises(RuleError): s.manage(w.owner,kind,data)

def test_history_protects_targets_but_allows_price_and_contact_changes(world):
    w=world; order=book(w); s.cancel(w.customer,order.pk,True)
    for kind,pk,data in [('concert',w.concert.pk,{'name':'Changed','organizer':w.organizer.pk}),('show',w.show.pk,{'concert':w.concert.pk,'starts_at':w.show.starts_at+timedelta(days=1),'location':w.show.location}),('zone',w.zone.pk,{'name':'Changed','show':w.show.pk,'price':'100'}),('seat',w.seats[0].pk,{'zone':w.zone.pk,'number':'changed'})]:
        with pytest.raises(RuleError): s.manage(w.owner,kind,data,pk)
        with pytest.raises(RuleError): s.remove(w.owner,kind,pk)
    s.manage(w.owner,'zone',{'name':w.zone.name,'show':w.show.pk,'price':'250'},w.zone.pk)
    order.refresh_from_db(); assert order.total==200 and order.tickets.first().unit_price==100
    s.manage(w.owner,'concert',{'name':w.concert.name,'organizer':w.organizer.pk,'description':'New description'},w.concert.pk)
    s.manage(w.owner,'organizer',{'name':'New name','email':'new@example.tw'},w.organizer.pk)

def test_reference_deletions_and_no_history_cascade(world):
    w=world
    with pytest.raises(RuleError): s.remove(w.owner,'organizer',w.organizer.pk)
    with pytest.raises(RuleError): s.remove(w.owner,'zone',w.zone.pk)
    s.remove(w.owner,'concert',w.concert.pk)
    assert not Show.objects.exists() and not Seat.objects.exists()
    with pytest.raises(RuleError): s.remove(w.owner,'organizer',w.organizer.pk)

def test_moving_zone_preserves_show_consistency(world):
    w=world
    other=s.manage(w.owner,'show',{'concert':w.concert.pk,'starts_at':w.show.starts_at+timedelta(days=1),'location':'Elsewhere'})
    s.manage(w.owner,'zone',{'show':other.pk,'name':'A','price':'120'},w.zone.pk)
    assert w.seats[0].__class__.objects.get(pk=w.seats[0].pk).zone.show_id==other.pk
