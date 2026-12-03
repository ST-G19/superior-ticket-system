"""Approved role change: self-service organizers and strict organization ownership."""
from datetime import timedelta
from types import SimpleNamespace
import pytest
from django.contrib.auth.hashers import check_password
from django.utils import timezone
from tickets import services as s
from tickets.models import Account,Organizer,Concert,Show,Zone,Seat,Promo,Order,Claim
from tickets.rules import RuleError
pytestmark=pytest.mark.django_db

@pytest.fixture
def tenants(db):
    owners=[]
    for n in [1,2]:
        actor=s.register({'name':f'Owner{n}','email':f'owner{n}@example.tw','password':'password1','organization_name':f'Studio{n}','contact_email':f'studio{n}@example.tw'},role='organizer')
        concert=s.manage(actor,'concert',{'name':f'Private lineup {n}'})
        show=s.manage(actor,'show',{'concert':concert.pk,'starts_at':timezone.now()+timedelta(days=n+5),'location':f'Venue{n}'})
        zone=s.manage(actor,'zone',{'show':show.pk,'name':'VIP','price':'100'})
        seat=s.manage(actor,'seat',{'zone':zone.pk,'number':'01'})
        promo=s.manage(actor,'promo',{'code':'LOCAL10','enabled':True,'kind':'percent','value':'10'})
        owners.append(SimpleNamespace(actor=actor,organizer=actor.organizer,concert=concert,show=show,zone=zone,seat=seat,promo=promo))
    customer=s.register({'name':'Fan','email':'fan@example.tw','phone':'0912345678','password':'password1'})
    return SimpleNamespace(a=owners[0],b=owners[1],customer=customer,contact={'name':'Fan','email':'fan@example.tw','phone':'0912345678'})

def test_public_organizer_registration_is_atomic_and_scoped():
    data={'name':'Owner','email':'owner@example.tw','password':'password1','organization_name':'Studio','contact_phone':'0912345678'}
    owner=s.register(data,role='organizer')
    assert owner.role=='organizer' and owner.organizer.name=='Studio'
    assert owner.organizer.phone=='0912345678' and check_password('password1',owner.password_hash)
    before=(Account.objects.count(),Organizer.objects.count())
    with pytest.raises(RuleError): s.register({**data,'email':'another@example.tw','contact_phone':'bad'},role='organizer')
    assert before==(Account.objects.count(),Organizer.objects.count())
    with pytest.raises(RuleError): s.register(data,role='admin')

@pytest.mark.parametrize('kind',['organizer','concert','show','zone','seat','promo'])
def test_cross_organizer_read_update_remove_denied(tenants,kind):
    w=tenants; obj=getattr(w.b,kind)
    with pytest.raises(RuleError): s.get_owned(w.a.actor,kind,obj.pk)
    with pytest.raises(RuleError): s.manage(w.a.actor,kind,{},obj.pk)
    with pytest.raises(RuleError): s.remove(w.a.actor,kind,obj.pk)
    assert list(s.records(w.a.actor,kind).values_list('pk',flat=True))==[getattr(w.a,kind).pk]

@pytest.mark.parametrize('kind,parent_field,parent_kind,extra',[
    ('concert','organizer','organizer',{'name':'Foreign'}),
    ('show','concert','concert',{'starts_at':'2030-01-01T19:00','location':'Elsewhere'}),
    ('zone','show','show',{'name':'Foreign','price':'100'}),
    ('seat','zone','zone',{'number':'Foreign'}),
    ('promo','organizer','organizer',{'code':'FOREIGN','enabled':True,'kind':'fixed','value':'1'}),
])
def test_foreign_parent_injection_rejected_on_create_and_reparent(tenants,kind,parent_field,parent_kind,extra):
    w=tenants; data={**extra,parent_field:getattr(w.b,parent_kind).pk}
    with pytest.raises(RuleError): s.manage(w.a.actor,kind,data)
    with pytest.raises(RuleError): s.manage(w.a.actor,kind,data,getattr(w.a,kind).pk)


def make_order(w,tenant):
    return s.create_order(w.customer,tenant.show.pk,[tenant.seat.pk],['Fan'],w.contact,'LOCAL10')

def test_orders_and_reports_are_scoped_to_owned_concerts(tenants):
    w=tenants; a=make_order(w,w.a); b=make_order(w,w.b)
    s.pay(w.customer,a.pk); s.pay(w.customer,b.pk)
    assert [o.pk for o in s.list_orders(w.a.actor)]==[a.pk]
    for action in [lambda:s.get_order(w.a.actor,b.pk),lambda:s.cancel(w.a.actor,b.pk,True),lambda:s.release(w.a.actor,b.pk,True)]:
        with pytest.raises(RuleError): action()
    report=s.reports(w.a.actor)
    assert len(report['revenue'])==1 and report['revenue'][0]['concert']==w.a.concert.name
    assert report['revenue'][0]['revenue']==90 and report['promos'][0]['uses']==1
    assert len(report['promos'])==len(report['performance'])==1
    with pytest.raises(RuleError): s.cancel(w.a.actor,a.pk,True)
    with pytest.raises(RuleError): s.pay(w.a.actor,a.pk)


def test_organizer_can_cancel_only_own_unpaid_order(tenants):
    w=tenants; a=make_order(w,w.a); b=make_order(w,w.b)
    with pytest.raises(RuleError): s.release(w.a.actor,b.pk,True)
    s.cancel(w.a.actor,a.pk,True)
    a.refresh_from_db(); b.refresh_from_db()
    assert a.status=='cancelled' and b.status=='pending' and b.claims.count()==1


def test_promo_identity_and_eligibility_are_per_organizer(tenants):
    w=tenants
    assert w.a.promo.key==w.b.promo.key and w.a.promo.pk!=w.b.promo.pk
    s.manage(w.a.actor,'promo',{'code':'ONLY_A','enabled':True,'kind':'fixed','value':'50'})
    with pytest.raises(RuleError): s.create_order(w.customer,w.b.show.pk,[w.b.seat.pk],['Fan'],w.contact,'ONLY_A')
    assert not Order.objects.exists()
    order=make_order(w,w.a); assert order.total==90
    s.remove(w.a.actor,'promo',w.a.promo.pk)
    assert make_order(w,w.b).total==90
    with pytest.raises(RuleError): s.manage(w.a.actor,'promo',{'code':'local10','enabled':True,'kind':'fixed','value':1})


def test_organizer_profile_is_self_service_and_cannot_be_created_or_deleted_in_backend(tenants):
    w=tenants
    s.manage(w.a.actor,'organizer',{'name':'Updated studio','email':'newstudio@example.tw'},w.a.organizer.pk)
    with pytest.raises(RuleError): s.manage(w.a.actor,'organizer',{'name':'Extra','email':'extra@example.tw'})
    with pytest.raises(RuleError): s.remove(w.a.actor,'organizer',w.a.organizer.pk)
    assert Organizer.objects.get(pk=w.a.organizer.pk).name=='Updated studio'


def test_actor_objects_cannot_forge_another_organization(tenants):
    w=tenants; w.a.actor.organizer_id=w.b.organizer.pk
    assert [x.pk for x in s.records(w.a.actor,'concert')]==[w.a.concert.pk]
    with pytest.raises(RuleError): s.get_order(w.a.actor,make_order(w,w.b).pk)
