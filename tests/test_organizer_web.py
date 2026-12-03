"""Tenant isolation at HTTP boundaries, forms, dashboards and public signup."""
import pytest
from django.contrib.auth.hashers import check_password
from tickets.models import Account,Organizer,Order
from test_organizer_ownership import tenants,make_order
from test_web import login
pytestmark=pytest.mark.django_db


def test_public_organizer_signup_and_legacy_admin_entries_removed(client):
    client.cookies['django_language']='en'
    assert client.get('/organizers/register/').status_code==200
    response=client.post('/organizers/register/',{'name':'New owner','email':'owner@example.tw','password':'password1','organization_name':'New studio','contact_email':'contact@example.tw'})
    assert response.status_code==302 and response.url=='/login/organizer/'
    actor=Account.objects.get(email_key='owner@example.tw',role='organizer')
    assert actor.organizer.name=='New studio' and check_password('password1',actor.password_hash)
    assert login(client,actor).status_code==302
    assert client.get('/manage/').status_code==200
    assert client.get('/login/admin/').status_code==404
    assert client.get('/manage/accounts/new/').status_code==404
    assert client.post('/manage/accounts/new/',{}).status_code==404


def test_backend_pages_lists_forms_and_reports_hide_other_organizations(client,tenants):
    w=tenants;login(client,w.a.actor)
    for url in ['/manage/','/manage/profile/','/manage/concert/','/manage/show/','/manage/zone/','/manage/seat/','/manage/promo/','/manage/orders/','/manage/reports/']:
        response=client.get(url)
        assert response.status_code==200,url
        html=response.content.decode()
        assert w.b.concert.name not in html and w.b.organizer.email not in html
    form=client.get('/manage/show/').context['form']
    assert list(form.fields['concert'].queryset.values_list('pk',flat=True))==[w.a.concert.pk]
    assert 'organizer' not in client.get('/manage/concert/').context['form'].fields


@pytest.mark.parametrize('kind',['concert','show','zone','seat','promo'])
def test_foreign_direct_record_urls_and_posts_do_not_disclose_data(client,tenants,kind):
    w=tenants;login(client,w.a.actor);foreign=getattr(w.b,kind)
    for suffix in ['edit','remove']:
        url=f'/manage/{kind}/{foreign.pk}/{suffix}/'
        assert client.get(url).status_code in [403,404]
        assert client.post(url,{}).status_code in [403,404]
    assert foreign.__class__.objects.filter(pk=foreign.pk).exists()


def test_foreign_order_get_cancel_release_are_denied(client,tenants):
    w=tenants;order=make_order(w,w.b);login(client,w.a.actor)
    for url in [f'/orders/{order.pk}/',f'/orders/{order.pk}/cancel/',f'/manage/orders/{order.pk}/release/']:
        assert client.get(url).status_code in [403,404]
        assert client.post(url,{'confirmed':'yes'}).status_code in [403,404]
    order.refresh_from_db();assert order.status=='pending' and order.claims.count()==1
    assert str(order.pk) not in client.get('/manage/orders/').content.decode()


def test_own_profile_is_edit_only_and_ownership_fields_cannot_be_forged(client,tenants):
    w=tenants;login(client,w.a.actor)
    assert client.post('/manage/profile/',{'name':'Renamed Studio','email':'fresh@example.tw','phone':''}).status_code==302
    assert Organizer.objects.get(pk=w.a.organizer.pk).name=='Renamed Studio'
    response=client.post('/manage/concert/',{'name':'Injected','organizer':w.b.organizer.pk})
    assert response.status_code==400
    assert not w.a.organizer.concerts.filter(name='Injected').exists()
    assert client.get('/manage/organizer/').status_code==404
