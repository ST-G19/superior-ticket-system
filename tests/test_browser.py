"""Browser acceptance of public browsing, checkout/payment/refund, admin and mobile.
FR-C-002,006,009,011–021; FR-M-020,023,027–031; FR-S-001; BR-003/004.
"""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from tickets.models import Order, Promo
pytestmark=[pytest.mark.django_db(transaction=True),pytest.mark.browser]
ARTIFACTS=Path('artifacts')

@pytest.fixture(autouse=True)
def english_browser(context, live_server):
    context.add_cookies([{'name':'django_language','value':'en','url':live_server.url + '/'}])


def sign_in(page,base,role,email):
    page.goto(f'{base}/login/{role}/')
    page.get_by_label('Email:',exact=True).fill(email)
    page.get_by_label('Password:',exact=True).fill('password1')
    page.get_by_label('Six-digit verification code').fill(page.locator('#challenge-code').inner_text())
    page.get_by_role('button',name='Sign in',exact=True).click()

def test_customer_browser_journey(page,live_server,world):
    base=live_server.url
    sign_in(page,base,'customer',world.customer.email)
    page.goto(base)
    page.get_by_role('link',name='View lineup').click()
    page.get_by_role('link',name='Choose seats').click()
    page.locator('input[name=seats]').nth(0).check()
    page.locator('input[name=seats]').nth(1).check()
    expect(page.locator('#selection-count')).to_have_text('2 seats selected')
    assert Order.objects.count()==0
    page.get_by_role('button',name='Continue to checkout').click()
    page.locator('input[name^=holder_]').nth(0).fill('林可欣')
    page.locator('input[name^=holder_]').nth(1).fill('Jordan Lee')
    page.get_by_role('button',name='Create order & reserve seats').click()
    expect(page.get_by_role('heading',name='Payment summary')).to_be_visible()
    order=Order.objects.get(); assert order.status=='pending'
    page.get_by_role('button',name='Simulate failed payment').click()
    expect(page.get_by_text('Simulated payment failed.',exact=False)).to_be_visible()
    page.get_by_role('button',name='Simulate successful payment').click()
    expect(page.get_by_text('Real name locked',exact=True)).to_have_count(2)
    page.get_by_role('link',name='Edit eligible details').click()
    expect(page.locator('input[name^=holder_]')).to_have_count(0)
    page.get_by_label('Name:',exact=True).fill('Contact only')
    page.get_by_role('button',name='Save eligible details').click()
    page.get_by_role('link',name='Cancel order',exact=True).click()
    page.get_by_role('link',name='Keep current state').click()
    order.refresh_from_db(); assert order.status=='paid'
    page.get_by_role('link',name='Cancel order',exact=True).click()
    page.get_by_role('checkbox').check()
    page.get_by_role('button',name='Confirm cancel').click()
    order.refresh_from_db(); assert order.status=='cancelled' and order.refund_amount==200
    ARTIFACTS.mkdir(exist_ok=True)
    page.screenshot(path=str(ARTIFACTS/'customer-order.png'),full_page=True)

def test_organizer_browser_crud_and_reports(page,live_server,world):
    sign_in(page,live_server.url,'organizer',world.owner.email)
    page.get_by_role('link',name='Promo',exact=True).click()
    page.get_by_label('Code:',exact=True).fill('BROWSER10')
    page.get_by_label('Discount value').fill('10')
    page.get_by_role('button',name='Create promo').click()
    expect(page.get_by_role('heading',name='BROWSER10',exact=True)).to_be_visible()
    assert Promo.objects.filter(code='BROWSER10').exists()
    page.get_by_role('link',name='Reports',exact=True).click()
    for title in ['Ticket sales','Revenue performance','Ticket status','Show performance','Promo code usage']:
        expect(page.get_by_role('heading',name=title,exact=True)).to_be_visible()
    ARTIFACTS.mkdir(exist_ok=True)
    page.screenshot(path=str(ARTIFACTS/'admin-reports.png'),full_page=True)

def test_mobile_catalog_and_seats(page,live_server,world):
    page.set_viewport_size({'width':390,'height':844})
    page.goto(live_server.url)
    expect(page.get_by_role('heading',name='On the lineup')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    ARTIFACTS.mkdir(exist_ok=True)
    page.screenshot(path=str(ARTIFACTS/'mobile-home.png'),full_page=True)
    page.get_by_role('link',name='View lineup').click()
    page.get_by_role('link',name='Choose seats').click()
    expect(page.get_by_role('heading',name='Choose your seats')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.screenshot(path=str(ARTIFACTS/'mobile-seats.png'),full_page=True)
