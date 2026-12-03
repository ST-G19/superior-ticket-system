"""標準函式庫 HTTP 範例。執行 python examples/http_client.py --help。"""
import argparse
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta
from getpass import getpass
from html.parser import HTMLParser
from http.cookiejar import CookieJar
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import build_opener, HTTPCookieProcessor, HTTPRedirectHandler, Request
from uuid import uuid4
from zoneinfo import ZoneInfo


class ExampleError(RuntimeError):
    pass


class FormHTML(HTMLParser):
    """Only parse fields needed by these examples; this is not an API serializer."""
    def __init__(self, html):
        super().__init__()
        self.inputs = {}
        self.links = []
        self.challenge = ''
        self.challenge_tags = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'input' and attrs.get('name'):
            self.inputs[attrs['name']] = attrs.get('value', '')
        if tag == 'a' and attrs.get('href'):
            self.links.append(attrs['href'])
        if tag not in {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}:
            if self.challenge_tags or attrs.get('id') == 'challenge-code':
                self.challenge_tags.append(tag)

    def handle_data(self, data):
        if self.challenge_tags:
            self.challenge += data

    def handle_endtag(self, tag):
        if tag in self.challenge_tags:
            while self.challenge_tags:
                if self.challenge_tags.pop() == tag:
                    break


@dataclass
class Page:
    status: int
    location: str
    html: str
    headers: dict = field(default_factory=dict)

    @property
    def form(self):
        return FormHTML(self.html)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TicketClient:
    """Keeps cookies in memory, supplies CSRF, and exposes original HTTP statuses."""
    def __init__(self, base_url='http://127.0.0.1:8000'):
        parts = urlsplit(base_url)
        if (parts.scheme not in ['http', 'https'] or not parts.hostname
                or parts.username or parts.password or parts.path not in ['', '/']
                or parts.query or parts.fragment):
            raise ValueError('base_url 必須是 http(s)://host[:port]')
        self.base_url = base_url.rstrip('/')
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()), NoRedirect())

    def _request(self, path, data=None):
        if not path.startswith('/') or path.startswith('//') or urlsplit(path).netloc:
            raise ValueError('只接受本站以 / 開始的路徑')
        body = None if data is None else urlencode(data, doseq=True).encode()
        headers = {'Accept': 'text/html', 'Referer': self.base_url + '/'}
        if data is not None:
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        request = Request(self.base_url + path, data=body, headers=headers)
        try:
            response = self.opener.open(request, timeout=15)
        except HTTPError as exc:
            response = exc
        with response:
            return Page(response.code, response.headers.get('Location', ''),
                        response.read().decode('utf-8'),
                        {key.lower(): value for key, value in response.headers.items()})

    def get(self, path):
        return self._request(path)

    @staticmethod
    def expect(page, status):
        if page.status != status:
            raise ExampleError(f'預期 HTTP {status}，收到 {page.status}；'
                               '請檢查欄位、帳密、權限與座位狀態。')
        return page

    def submit(self, path, data, *, page=None, expected=302):
        page = self.expect(page if page is not None else self.get(path), 200)
        csrf = page.form.inputs.get('csrfmiddlewaretoken')
        if not csrf:
            raise ExampleError('頁面沒有 CSRF 表單欄位')
        result = self._request(path, {**data, 'csrfmiddlewaretoken': csrf})
        return self.expect(result, expected)

    def login(self, role, email, password):
        if role not in ['customer', 'organizer']:
            raise ValueError('role 只能是 customer 或 organizer')
        path = f'/login/{role}/'
        page = self.expect(self.get(path), 200)
        form = page.form
        # Do not GET another application page between this GET and POST.
        return self.submit(path, {'email': email, 'password': password,
                                 'code': form.challenge.strip(),
                                 'token': form.inputs['token']}, page=page)

    def set_language(self, language):
        return self.submit('/i18n/setlang/', {'language': language, 'next': '/'},
                           page=self.get('/'))

    def create_record(self, kind, data):
        path = f'/manage/{kind}/'
        response = self.submit(path, data)
        identity = response.headers.get('x-record-id', '')
        if not re.fullmatch(r'[1-9][0-9]*', identity):
            raise ExampleError('建立回應缺少有效的 X-Record-ID')
        return int(identity)

    def ensure_demo_allowed(self):
        page = self.expect(self.get('/'), 200)
        if page.headers.get('x-demo-writes') != 'allowed':
            raise ExampleError('伺服器未允許 demo 寫入；請使用啟用 SUPERIOR_ALLOW_DEMOS 的開發環境。')

    def verify_order(self, path, status, payment_state):
        page = self.expect(self.get(path), 200)
        headers = page.headers
        if (headers.get('x-order-id') != path.split('/')[2]
                or headers.get('x-order-status') != status
                or headers.get('x-payment-state') != payment_state):
            raise ExampleError(f'業務狀態不符：預期 {status}/{payment_state}')
        try:
            total = Decimal(headers['x-order-total'])
            refund = Decimal(headers['x-refund-amount'])
            if not total.is_finite() or not refund.is_finite() or min(total, refund) < 0:
                raise ValueError
        except (KeyError, InvalidOperation, ValueError):
            raise ExampleError('業務狀態回應缺少有效金額')
        return page, total, refund


def organizer_demo(client, *, password):
    """Creates a separate organizer plus one publicly configured event. Keeps data."""
    client.ensure_demo_allowed()
    suffix = uuid4().hex
    email = f'owner-{suffix}@example.tw'
    client.submit('/organizers/register/', {
        'name': '範例主辦人', 'email': email, 'password': password,
        'organization_name': f'範例工作室 {suffix[:8]}', 'contact_email': email,
    })
    client.login('organizer', email, password)
    concert = client.create_record('concert', {
        'name': f'API 範例演唱會 {suffix[:8]}', 'description': 'HTTP 表單呼叫範例',
    })
    starts = datetime.now(ZoneInfo('Asia/Taipei')) + timedelta(days=30)
    show = client.create_record('show', {
        'concert': concert, 'starts_at': starts.strftime('%Y-%m-%dT%H:%M'),
        'location': '台北範例展演空間',
    })
    zone = client.create_record('zone', {'show': show, 'name': 'A 區', 'price': '1000.00'})
    seat = client.create_record('seat', {'zone': zone, 'number': 'A01'})
    client.create_record('promo', {'code': 'EXAMPLE10', 'enabled': 'on',
                                 'kind': 'percent', 'value': '10'})
    client.expect(client.get('/manage/reports/'), 200)
    client.expect(client.get(f'/shows/{show}/'), 200)
    return {'organizer_email': email, 'concert_id': concert, 'show_id': show,
            'zone_id': zone, 'seat_id': seat, 'promo_code': 'EXAMPLE10'}


def customer_demo(client, *, show_id, seat_id, promo_code='', password):
    """Creates a customer, previews, books, pays and cancels/refunds one seat."""
    client.ensure_demo_allowed()
    suffix = uuid4().hex
    # Valid 15-digit phone; each run has an independent customer identity.
    phone = '09' + str(uuid4().int % 10**13).zfill(13)
    email = f'fan-{suffix}@example.tw'
    contact = {'name': '範例顧客', 'email': email, 'phone': phone}
    client.submit('/register/', {**contact, 'password': password})
    client.login('customer', email, password)
    path = f'/shows/{show_id}/checkout/'
    data = {**contact, 'seats': [seat_id], f'holder_{seat_id}': '範例觀眾',
            'promo_code': promo_code}
    checkout = client.get(path + '?' + urlencode({'seats': seat_id}))
    preview = client.submit(path, {**data, 'action': 'preview'}, page=checkout, expected=200)
    created = client.submit(path, {**data, 'action': 'create'}, page=preview)
    if not re.fullmatch(r'/orders/[0-9a-f-]{36}/', created.location):
        raise ExampleError('建立訂單未回傳訂單詳情位置')
    order_path = created.location
    detail, original_total, _ = client.verify_order(order_path, 'pending', 'unpaid')
    client.submit(order_path + 'pay/', {'result': 'failure'}, page=detail)
    detail, _, _ = client.verify_order(order_path, 'pending', 'unpaid')
    client.submit(order_path + 'pay/', {'result': 'success'}, page=detail)
    _, paid_total, _ = client.verify_order(order_path, 'paid', 'paid')
    if paid_total != original_total:
        raise ExampleError('業務狀態不符：付款前後金額改變')
    client.submit(order_path + 'cancel/', {'confirmed': 'yes'})
    _, _, refund = client.verify_order(order_path, 'cancelled', 'refunded')
    if refund != original_total:
        raise ExampleError('業務狀態不符：退款金額與實付不一致')
    return {'customer_email': email, 'order_id': order_path.split('/')[2],
            'detail_path': order_path, 'verified': True,
            'status': 'cancelled', 'refund_amount': str(refund)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('browse', help='只讀公開首頁，輸出原始 HTML')
    organizer = sub.add_parser('organizer-demo', help='建立主辦方與活動；會保留新增資料')
    organizer.add_argument('--allow-write', action='store_true', help='明確允許建立並保留測試資料')
    customer = sub.add_parser('customer-demo', help='註冊、下單、模擬付款、取消退款；保留歷史')
    customer.add_argument('--allow-write', action='store_true', help='明確允許建立並保留測試資料')
    customer.add_argument('--show-id', type=int, required=True)
    customer.add_argument('--seat-id', type=int, required=True)
    customer.add_argument('--promo-code', default='')
    args = parser.parse_args()
    client = TicketClient(args.base_url)
    if args.command == 'browse':
        print(client.expect(client.get('/'), 200).html)
        return
    if not args.allow_write:
        parser.error('demo 會保留帳號與交易歷史；必須明確指定 --allow-write')
    try:
        client.ensure_demo_allowed()
        password = os.environ.get('TICKET_EXAMPLE_PASSWORD') or getpass('新範例帳號密碼（8–64 字）：')
        if args.command == 'organizer-demo':
            result = organizer_demo(client, password=password)
        else:
            result = customer_demo(client, show_id=args.show_id, seat_id=args.seat_id,
                                   promo_code=args.promo_code, password=password)
    except ExampleError as exc:
        parser.exit(1, str(exc) + '\n')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
