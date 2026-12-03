"""Real browser checks for both languages and switching within purchase flows."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from tickets.models import Order
pytestmark=[pytest.mark.django_db(transaction=True),pytest.mark.browser]


def test_chinese_default_switching_and_remembered_choice(page,live_server,world):
    page.set_viewport_size({'width':390,'height':844})
    page.goto(live_server.url)
    expect(page.locator('html')).to_have_attribute('lang','zh-hant')
    expect(page.get_by_role('heading',name='演出陣容')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_role('button',name='English',exact=True).click()
    expect(page.get_by_role('heading',name='On the lineup')).to_be_visible()
    page.get_by_role('link',name='Ticket guide',exact=True).click()
    expect(page.get_by_role('heading',name='Know before you go.')).to_be_visible()
    page.get_by_role('button',name='繁體中文',exact=True).click()
    expect(page.get_by_role('heading',name='購票常見問題')).to_be_visible()
    assert page.url.endswith('/faq/')
    page.reload()
    expect(page.locator('html')).to_have_attribute('lang','zh-hant')
    page.goto(live_server.url)
    Path('artifacts').mkdir(exist_ok=True)
    page.screenshot(path='artifacts/chinese-mobile.png',full_page=True)


@pytest.mark.parametrize('language',['zh-hant','en'])
def test_bilingual_checkout_payment_and_organizer_reports(page,live_server,world,language):
    base=live_server.url
    if language=='en':
        page.context.add_cookies([{'name':'django_language','value':'en','url':base}])
    zh=language=='zh-hant'
    def word(chinese,english): return chinese if zh else english
    page.goto(base+'/login/customer/')
    page.get_by_label(word('電子郵件：','Email:'),exact=True).fill(world.customer.email)
    page.get_by_label(word('密碼：','Password:'),exact=True).fill('password1')
    page.get_by_label(word('六位數登入驗證碼','Six-digit verification code')).fill(page.locator('#challenge-code').inner_text())
    page.get_by_role('button',name=word('登入','Sign in'),exact=True).click()
    page.goto(base+f'/shows/{world.show.pk}/')
    page.locator('input[name=seats]').nth(0).check()
    page.locator('input[name=seats]').nth(1).check()
    expect(page.locator('#selection-count')).to_have_text(word('已選擇 2 個座位','2 seats selected'))
    # The JS validation must use the active language too.
    page.locator('input[name=seats]').nth(2).click()
    expect(page.locator('#seat-error')).to_have_text(word('每場最多選擇兩個座位。','Choose up to two seats per show.'))
    page.get_by_role('button',name=word('前往結帳','Continue to checkout')).click()
    page.locator('input[name^=holder_]').nth(0).fill('王小明')
    page.locator('input[name^=holder_]').nth(1).fill('Jamie Chen')
    page.get_by_role('button',name=word('建立訂單並保留座位','Create order & reserve seats')).click()
    expect(page.get_by_role('heading',name=word('付款摘要','Payment summary'))).to_be_visible()
    page.get_by_role('button',name=word('模擬付款成功','Simulate successful payment')).click()
    expect(page.get_by_text(word('實名已鎖定','Real name locked'),exact=True)).to_have_count(2)
    order=Order.objects.get(); assert order.status=='paid' and order.total==200
    page.get_by_role('button',name=word('登出','Sign out'),exact=True).click()
    page.goto(base+'/login/organizer/')
    page.get_by_label(word('電子郵件：','Email:'),exact=True).fill(world.owner.email)
    page.get_by_label(word('密碼：','Password:'),exact=True).fill('password1')
    page.get_by_label(word('六位數登入驗證碼','Six-digit verification code')).fill(page.locator('#challenge-code').inner_text())
    page.get_by_role('button',name=word('登入','Sign in'),exact=True).click()
    page.get_by_role('link',name=word('報表','Reports'),exact=True).click()
    for chinese,english in [('票券銷售','Ticket sales'),('營收表現','Revenue performance'),('票券狀態','Ticket status'),('場次表現','Show performance'),('優惠碼使用','Promo code usage')]:
        expect(page.get_by_role('heading',name=word(chinese,english),exact=True)).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    Path('artifacts').mkdir(exist_ok=True)
    page.screenshot(path=f'artifacts/reports-{language}.png',full_page=True)
