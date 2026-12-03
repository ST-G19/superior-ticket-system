"""An organizer can self-register, publish a show and stay isolated in both UIs."""
from pathlib import Path
import pytest
from playwright.sync_api import expect
from tickets.models import Account,Concert,Show
from test_organizer_ownership import tenants
pytestmark=[pytest.mark.browser,pytest.mark.django_db(transaction=True)]

@pytest.mark.parametrize('language',['zh-hant','en'])
def test_self_service_organizer_publishes_only_owned_data(page,live_server,tenants,language):
    base=live_server.url;zh=language=='zh-hant'
    def word(chinese,english):return chinese if zh else english
    if not zh:page.context.add_cookies([{'name':'django_language','value':'en','url':base}])
    page.goto(base+'/organizers/register/')
    page.get_by_label(word('姓名：','Name:'),exact=True).fill('New Owner')
    page.get_by_label(word('電子郵件：','Email:'),exact=True).fill('new-owner@example.tw')
    page.get_by_label(word('密碼：','Password:'),exact=True).fill('password1')
    page.get_by_label(word('主辦方名稱：','Organizer name:'),exact=True).fill('New Studio')
    page.get_by_label(word('公開聯絡電子郵件：','Public contact email:'),exact=True).fill('new-studio@example.tw')
    page.get_by_role('button',name=word('註冊主辦方','Register organizer'),exact=True).click()
    expect(page).to_have_url(base+'/login/organizer/')
    page.get_by_label(word('電子郵件：','Email:'),exact=True).fill('new-owner@example.tw')
    page.get_by_label(word('密碼：','Password:'),exact=True).fill('password1')
    page.get_by_label(word('六位數登入驗證碼','Six-digit verification code')).fill(page.locator('#challenge-code').inner_text())
    page.get_by_role('button',name=word('登入','Sign in'),exact=True).click()
    owner=Account.objects.get(role='organizer',email_key='new-owner@example.tw')
    page.get_by_role('link',name=word('演唱會','Concert'),exact=True).click()
    expect(page.locator('[name=organizer]')).to_have_count(0)
    page.get_by_label(word('演唱會名稱：','Concert name:'),exact=True).fill('Fresh Concert')
    page.get_by_role('button',name=word('建立 演唱會','Create concert'),exact=True).click()
    concert=Concert.objects.get(name='Fresh Concert')
    assert concert.organizer_id==owner.organizer_id
    page.get_by_role('link',name=word('場次','Show'),exact=True).click()
    options=page.locator('select[name=concert]').inner_text()
    assert 'Fresh Concert' in options and tenants.a.concert.name not in options
    page.get_by_label(word('演唱會：','Concert:'),exact=True).select_option(str(concert.pk))
    page.get_by_label(word('開演時間 · 台北時間','Show start · Asia/Taipei')).fill('2030-12-31T19:30')
    page.get_by_label(word('地點：','Location:'),exact=True).fill('New Venue')
    page.get_by_role('button',name=word('建立 場次','Create show'),exact=True).click()
    show=Show.objects.get(concert=concert)
    page.get_by_role('link',name=word('票區','Zone'),exact=True).click()
    page.get_by_label(word('場次：','Show:'),exact=True).select_option(str(show.pk))
    page.get_by_label(word('票區名稱：','Zone name:'),exact=True).fill('VIP')
    page.get_by_label(word('票價 · 新臺幣','Price · TWD')).fill('100')
    page.get_by_role('button',name=word('建立 票區','Create zone'),exact=True).click()
    page.get_by_role('link',name=word('座位','Seat'),exact=True).click()
    page.get_by_label(word('票區：','Zone:'),exact=True).select_option(index=1)
    page.get_by_label(word('座位編號：','Seat number:'),exact=True).fill('01')
    page.get_by_role('button',name=word('建立 座位','Create seat'),exact=True).click()
    page.get_by_role('link',name=word('報表','Reports'),exact=True).click()
    body=page.locator('body').inner_text()
    assert 'Fresh Concert' in body and tenants.a.concert.name not in body and tenants.b.concert.name not in body
    assert '管理者' not in body and 'Administrator' not in body
    Path('artifacts').mkdir(exist_ok=True)
    page.screenshot(path=f'artifacts/organizer-owned-reports-{language}.png',full_page=True)
    response=page.goto(base+f'/manage/concert/{tenants.b.concert.pk}/edit/')
    assert response.status in [403,404]
    assert tenants.b.concert.name not in page.locator('body').inner_text()
    page.goto(base)
    expect(page.get_by_role('heading',name='Fresh Concert',exact=True)).to_be_visible()


@pytest.mark.parametrize('language', ['zh-hant', 'en'])
def test_remove_requires_visible_confirmation(page, live_server, world, language):
    from tickets import services
    draft = services.manage(world.owner, 'concert', {'name': 'Removable draft'})
    base = live_server.url
    page.context.add_cookies([{'name': 'django_language', 'value': language, 'url': base}])
    page.goto(base + '/login/organizer/')
    page.locator('[name=email]').fill(world.owner.email)
    page.locator('[name=password]').fill('password1')
    page.locator('[name=code]').fill(page.locator('#challenge-code').inner_text())
    page.locator('#login-form button[type=submit]').click()
    path = base + f'/manage/concert/{draft.pk}/remove/'
    page.goto(path)
    checkbox = page.locator('input[name=confirmed]')
    expect(checkbox).to_be_visible()
    expect(checkbox).not_to_be_checked()
    form = page.locator('form').filter(has=checkbox)
    form.get_by_role('button').click()
    expect(page).to_have_url(path)
    assert Concert.objects.filter(pk=draft.pk).exists()
    checkbox.check()
    form.get_by_role('button').click()
    expect(page).to_have_url(base + '/manage/concert/')
    assert not Concert.objects.filter(pk=draft.pk).exists()
