"""Role boundaries, challenge lifecycle, all UI entry points and cancellation confirmation.
FR-C-001–021; FR-M-001–031; FR-S-001; BR-003; RR-01c,09a,13a,14a,16a,17a.
"""
from unittest.mock import patch
import pytest
from django.test import Client
from tickets.models import Account, Order
from tickets import services as s
from test_booking import book
pytestmark=pytest.mark.django_db

@pytest.fixture(autouse=True)
def english_ui(client):
    client.cookies['django_language']='en'


def login(client,actor,password='password1',code=None):
    response=client.get(f'/login/{actor.role}/')
    challenge=client.session['challenge']
    return client.post(f'/login/{actor.role}/',{'email':actor.email.upper(),'password':password,'code':challenge['code'] if code is None else code,'token':challenge['token']})

def test_public_routes_and_contacts(client,world):
    for url in ['/',f'/concerts/{world.concert.pk}/',f'/shows/{world.show.pk}/','/faq/','/register/','/login/customer/','/login/organizer/']:
        assert client.get(url).status_code==200
    detail=client.get(f'/concerts/{world.concert.pk}/').content.decode()
    assert 'mailto:live@example.tw' in detail and 'Live Studio' in detail
    faq=client.get('/faq/').content.decode()
    for word in ['15 minutes','two tickets','refund','real names','promo']: assert word in faq

def test_login_leading_zero_logout_and_old_challenge_replay(client,world):
    with patch('tickets.views.new_code',return_value='001234'):
        client.get('/login/customer/')
        challenge=client.session['challenge']
        assert challenge['code']=='001234'
        data={'email':world.customer.email,'password':'password1','code':'001234','token':challenge['token']}
        assert client.post('/login/customer/',data).status_code==302
    assert client.get('/orders/').status_code==200
    assert client.get('/logout/').status_code==405
    assert client.post('/logout/').status_code==302
    assert client.get('/orders/').status_code==302
    assert client.post('/login/customer/',data).status_code==400

def test_failed_attempt_consumes_code_and_refresh_invalidates(client,world):
    client.get('/login/customer/'); old=dict(client.session['challenge'])
    data={'email':world.customer.email,'password':'wrong','code':old['code'],'token':old['token']}
    assert client.post('/login/customer/',data).status_code==400
    assert client.session['challenge']['token']!=old['token']
    data['password']='password1'
    assert client.post('/login/customer/',data).status_code==400
    assert 'account_id' not in client.session
    client.get('/login/customer/'); challenge=dict(client.session['challenge'])
    client.get('/faq/')
    data.update(code=challenge['code'],token=challenge['token'])
    assert client.post('/login/customer/',data).status_code==400

@pytest.mark.parametrize('code',['','123','999999',' 123456 ','１２３４５６'])
def test_wrong_or_missing_challenge_rejected(client,world,code):
    with patch('tickets.views.new_code',return_value='123456'):
        response=login(client,world.customer,code=code)
    assert response.status_code==400 and 'account_id' not in client.session

def test_challenge_bound_to_session_and_role(world):
    a,b=Client(),Client(); a.get('/login/customer/'); c=a.session['challenge']
    data={'email':world.customer.email,'password':'password1','code':c['code'],'token':c['token']}
    assert b.post('/login/customer/',data).status_code==400
    assert a.post('/login/organizer/',data).status_code==400

def test_role_boundaries_and_every_organizer_page(client,world):
    assert login(client,world.customer).status_code==302
    assert client.get('/manage/').status_code==403
    assert client.get('/manage/profile/').status_code==403
    client.post('/logout/'); assert login(client,world.owner).status_code==302
    for url in ['/manage/','/manage/profile/','/manage/orders/','/manage/reports/']+[f'/manage/{kind}/' for kind in s.MODELS if kind!='organizer']:
        assert client.get(url).status_code==200
    assert client.post(f'/shows/{world.show.pk}/checkout/',{}).status_code==403

def test_automatic_icon_request_does_not_leave_login_page(client):
    client.get('/login/customer/')
    challenge = client.session['challenge']
    client.get('/favicon.ico')
    assert client.session['challenge'] == challenge
    client.get('/faq/')
    assert 'challenge' not in client.session


def test_checkout_form_can_recover_order_after_lost_redirect(client, world):
    login(client, world.customer)
    seat = world.seats[0].pk
    path = f'/shows/{world.show.pk}/checkout/'
    page = client.get(path, {'seats': [seat]})
    key = str(page.context['checkout_key'])
    lookup = f'/checkouts/{key}/'
    assert lookup in page.content.decode()
    assert client.get(lookup).status_code == 404
    payload = dict(world.contact, seats=[seat], action='create', checkout_key=key)
    payload[f'holder_{seat}'] = 'Alice'
    created = client.post(path, payload)
    assert created.status_code == 302
    assert client.get(lookup).url == client.post(path, payload).url == created.url
    assert Order.objects.count() == 1
    client.post('/logout/')
    login(client, world.other)
    assert client.get(lookup).status_code == 404


def test_browser_post_flow_and_confirmation(client,world):
    login(client,world.customer)
    response=client.post(f'/shows/{world.show.pk}/checkout/',{'seats':[world.seats[0].pk,world.seats[1].pk], 'action':'create','name':'Contact','email':'c@example.tw','phone':'0912345678',f'holder_{world.seats[0].pk}':'甲',f'holder_{world.seats[1].pk}':'乙'})
    assert response.status_code==302
    order=Order.objects.get()
    assert client.post(f'/orders/{order.pk}/pay/',{'result':'failure'}).status_code==302
    assert client.post(f'/orders/{order.pk}/pay/',{'result':'success'}).status_code==302
    assert client.get(f'/orders/{order.pk}/cancel/').status_code==200
    assert client.post(f'/orders/{order.pk}/cancel/',{}).status_code==400
    order.refresh_from_db(); assert order.status=='paid'
    assert client.post(f'/orders/{order.pk}/cancel/',{'confirmed':'yes'}).status_code==302
    order.refresh_from_db(); assert order.status=='cancelled' and order.refund_amount==200

def test_unauthorized_direct_order_urls(client,world):
    order=book(world); login(client,world.other)
    for suffix in ['', 'edit/', 'cancel/']:
        assert client.get(f'/orders/{order.pk}/{suffix}').status_code==403
    assert client.post(f'/orders/{order.pk}/pay/',{'result':'success'}).status_code==403

def test_registration_profile_password_and_organizer_creation_ui(client,world):
    assert client.post('/register/',{'name':'New','email':'new@example.tw','phone':'0987654321','password':'password1'}).status_code==302
    actor=Account.objects.get(email_key='new@example.tw')
    login(client,actor)
    assert client.post('/profile/',{'name':'Changed','email':'new@example.tw','phone':'0987654321'}).status_code==302
    assert client.post('/password/',{'old':'password1','new':'password2','confirm':'password2'}).status_code==302
    client.post('/logout/'); login(client,world.owner)
    assert client.post('/manage/profile/',{'name':'Updated studio','email':'studio-new@example.tw','phone':''}).status_code==302
    assert world.owner.organizer.__class__.objects.get(pk=world.organizer.pk).name=='Updated studio'

def test_csrf_is_enforced(world):
    client=Client(enforce_csrf_checks=True)
    assert client.post('/register/',{'name':'x'}).status_code==403

def test_organizer_logout_and_password(client,world):
    login(client,world.owner)
    assert client.post('/password/',{'old':'password1','new':'adminnew1','confirm':'adminnew1'}).status_code==302
    assert client.post('/logout/').status_code==302
    assert client.get('/manage/').status_code==302
    assert login(client,world.owner,'password1').status_code==400
    assert login(client,world.owner,'adminnew1').status_code==302

def test_complete_organizer_order_details(client,world):
    from test_catalog_promos_reports import promo
    promo(world)
    order=book(world,code='Summer')
    login(client,world.owner)
    response=client.get(f'/orders/{order.pk}/')
    assert response.status_code==200
    html=response.content.decode()
    for value in [str(order.pk),world.contact['name'],world.contact['email'],world.contact['phone'],world.customer.name,world.show.location,'Guest','Summer','200.00','20.00','180.00','Pending payment','unpaid','Complete payment before']:
        assert value in html
    for ticket in order.tickets.all(): assert str(ticket.pk) in html
    assert world.customer.password_hash not in html
