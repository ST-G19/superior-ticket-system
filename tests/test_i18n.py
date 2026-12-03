"""Bilingual UI contract: Chinese default, explicit persistent language choice."""
import pytest
from django.test import Client
from django.utils import translation
from tickets import services as s
from tickets.models import Claim, Order
from test_booking import book
from test_web import login
pytestmark=pytest.mark.django_db


def switch(client,language,next='/'):
    return client.post('/i18n/setlang/',{'language':language,'next':next})


def test_first_visit_defaults_to_traditional_chinese_even_with_english_browser(client,world):
    response=client.get('/',HTTP_ACCEPT_LANGUAGE='en-US,en;q=0.9')
    assert response.status_code==200
    assert response['Content-Language']=='zh-hant'
    html=response.content.decode()
    assert '<html lang="zh-hant">' in html
    for label in ['探索演唱會','購票指南','登入','繁體中文','English','演出陣容']: assert label in html


def test_switch_returns_to_current_page_and_persists_across_navigation(client,world):
    next=f'/shows/{world.show.pk}/checkout/?seats={world.seats[0].pk}&seats={world.seats[1].pk}'
    response=switch(client,'en',next)
    assert response.status_code==302 and response.url==next
    assert response.cookies['django_language'].value=='en'
    assert 'Cookie' in client.get('/').get('Vary','')
    for url,label in [('/','On the lineup'),('/faq/','Know before you go.'),('/login/customer/','Customer sign in')]:
        page=client.get(url)
        assert page['Content-Language']=='en' and label in page.content.decode()
    switch(client,'zh-hant','/faq/')
    assert '購票常見問題' in client.get('/faq/').content.decode()


def test_language_choice_survives_sign_in_and_logout(client,world):
    switch(client,'en')
    assert login(client,world.customer).status_code==302
    assert client.get('/orders/')['Content-Language']=='en'
    client.post('/logout/')
    assert client.get('/')['Content-Language']=='en'
    assert client.cookies['django_language'].value=='en'


@pytest.mark.parametrize('cookie',['unsupported','../en','en-us'])
def test_unsupported_cookie_uses_chinese_default(client,world,cookie):
    client.cookies['django_language']=cookie
    response=client.get('/')
    assert response['Content-Language']=='zh-hant'


def test_language_switch_does_not_allow_external_redirect_or_unsupported_language(client,world):
    response=switch(client,'en','https://example.org/phishing')
    assert response.status_code==302 and response.url=='/'
    response=switch(client,'invalid','/')
    assert 'django_language' not in response.cookies
    assert client.get('/')['Content-Language']=='en'
    assert client.get('/i18n/setlang/').status_code==405


def test_switch_requires_csrf_and_never_mutates_orders(world):
    client=Client(enforce_csrf_checks=True)
    assert client.post('/i18n/setlang/',{'language':'en','next':'/'}).status_code==403
    assert Order.objects.count()==0 and Claim.objects.count()==0


def test_chinese_forms_domain_errors_and_success_messages(client,world):
    page=client.get('/register/').content.decode()
    for label in ['姓名','電子郵件','電話','密碼','建立帳號']: assert label in page
    invalid=client.post('/register/',{'name':'User','email':'user@domain','phone':'0912345678','password':'password1'})
    assert invalid.status_code==400
    assert '電子郵件' in invalid.content.decode() and '網域' in invalid.content.decode()
    required=client.post('/register/',{'name':'','email':'','phone':'','password':''})
    assert '此欄位為必填' in required.content.decode()
    login(client,world.customer)
    order=book(world)
    assert client.post(f'/orders/{order.pk}/pay/',{'result':'success'}).status_code==302
    page=client.get(f'/orders/{order.pk}/').content.decode()
    for label in ['付款成功','已付款','實名已鎖定','付款摘要']: assert label in page
    assert 'Pending payment' not in page and 'Real name locked' not in page


def test_chinese_organizer_navigation_forms_reports_and_statuses(client,world):
    order=book(world); s.pay(world.customer,order.pk)
    login(client,world.owner)
    for url,labels in [('/manage/',['管理總覽','主辦方','優惠碼','訂單','報表']),('/manage/promo/',['優惠碼管理','折扣類型','折扣值']),('/manage/reports/',['票券銷售','營收表現','票券狀態','場次表現','優惠碼使用','售出比例'])]:
        page=client.get(url)
        assert page.status_code==200
        for label in labels: assert label in page.content.decode()
    detail=client.get(f'/orders/{order.pk}/').content.decode()
    assert '已付款' in detail and '未付款' not in detail
    switch(client,'en')
    assert 'Promo code usage' in client.get('/manage/reports/').content.decode()


def test_language_changes_preserve_business_values_and_user_content(client,world):
    order=book(world)
    before=(order.total,order.deadline,list(order.tickets.values_list('holder',flat=True)),order.claims.count())
    login(client,world.customer)
    for lang in ['en','zh-hant','en']:
        switch(client,lang,f'/orders/{order.pk}/')
        page=client.get(f'/orders/{order.pk}/')
        assert world.concert.name in page.content.decode()
    order.refresh_from_db()
    assert before==(order.total,order.deadline,list(order.tickets.values_list('holder',flat=True)),order.claims.count())

@pytest.mark.parametrize('field,label',[('email','電子郵件'),('phone','電話')])
def test_chinese_duplicate_validation_uses_user_labels_not_database_names(client,world,field,label):
    data={'name':'New fan','email':'fresh@example.tw','phone':'0987654321','password':'password1'}
    data[field]=getattr(world.customer,field)
    response=client.post('/register/',data)
    assert response.status_code==400
    html=response.content.decode()
    assert label in html and '已被使用' in html
    for internal in ['email_key','Email key','customer_phone','unique_together']: assert internal not in html
