"""Regression contracts for the four reviewed API/example issues."""
from datetime import timedelta
from io import StringIO
from unittest.mock import patch
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.management import call_command, CommandError
from tickets import services as s
from tickets.models import Account, Claim, Concert, Order, Promo, Zone
from test_booking import book
from test_web import login

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize('tag', ['strong', 'span', 'div'])
def test_challenge_parser_uses_element_boundary_not_tag_name(tag):
    from examples.http_client import FormHTML
    html = f'<{tag} id="challenge-code">00<em>1234</em></{tag}><p>Unrelated text</p>'
    assert FormHTML(html).challenge == '001234'


def test_create_record_uses_exact_write_response_not_listing_difference():
    from examples.http_client import TicketClient, Page
    client = TicketClient()
    with patch.object(client, 'submit', return_value=Page(302, '/manage/concert/', '',
                      headers={'x-record-id': '42'})) as submit:
        with patch.object(client, 'get', side_effect=AssertionError('Do not compare lists')):
            assert client.create_record('concert', {'name': 'New'}) == 42
    submit.assert_called_once()


@pytest.mark.parametrize('action', [None, '', 'cretae'])
def test_checkout_requires_explicit_valid_action(client, world, action):
    login(client, world.customer)
    data = {**world.contact, 'seats': [world.seats[0].pk],
            f'holder_{world.seats[0].pk}': 'Guest'}
    if action is not None:
        data['action'] = action
    assert client.post(f'/shows/{world.show.pk}/checkout/', data).status_code == 400
    assert not Order.objects.exists() and not Claim.objects.exists()


@pytest.mark.parametrize('kind', ['concert', 'show', 'zone', 'seat', 'promo'])
def test_all_management_removals_need_positive_confirmation(client, world, kind):
    objects = {'concert': world.concert, 'show': world.show,
               'zone': Zone.objects.create(show=world.show, name='Empty', price=0),
               'seat': world.seats[0],
               'promo': s.manage(world.owner, 'promo', {'code': 'REMOVE', 'kind': 'fixed', 'value': 1})}
    obj = objects[kind]
    login(client, world.owner)
    path = f'/manage/{kind}/{obj.pk}/remove/'
    assert 'name="confirmed"' in client.get(path).content.decode()
    for value in [None, 'no']:
        assert client.post(path, {} if value is None else {'confirmed': value}).status_code == 400
        assert obj.__class__.objects.filter(pk=obj.pk).exists()
    assert client.post(path, {'confirmed': 'yes'}).status_code == 302
    if kind == 'promo':
        obj.refresh_from_db()
        assert obj.removed
    else:
        assert not obj.__class__.objects.filter(pk=obj.pk).exists()


def test_checkout_and_order_edit_share_seat_based_holder_keys(client, world):
    order = book(world, world.seats[:1])
    login(client, world.customer)
    path = f'/orders/{order.pk}/edit/'
    key = f'holder_{world.seats[0].pk}'
    assert f'name="{key}"' in client.get(path).content.decode()
    assert client.post(path, {**world.contact, key: 'Changed'}).status_code == 302
    assert order.tickets.get().holder == 'Changed'
    s.pay(world.customer, order.pk)
    assert client.post(path, {**world.contact, key: 'Forbidden'}).status_code == 400
    assert order.tickets.get().holder == 'Changed'


def test_gets_exclude_expired_claims_without_mutating_business_records(client, world):
    order = book(world)
    before = list(Order.objects.values())
    claims = list(Claim.objects.values())
    login(client, world.owner)
    with patch('tickets.services.clock', return_value=order.deadline):
        for path in ['/', f'/concerts/{world.concert.pk}/', f'/shows/{world.show.pk}/',
                     '/manage/', '/manage/orders/', '/manage/reports/']:
            assert client.get(path).status_code == 200
        response = client.get(f'/orders/{order.pk}/')
        assert response['X-Order-Status'] == 'cancelled'
        assert s.show_details(world.show.pk).seat_rows[0][1][0].public_status == 'available'
        report = s.reports(world.owner)
        assert report['ticket_status'][0]['pending'] == 0
        assert report['ticket_status'][0]['cancelled'] == 2
        assert report['performance'][0]['reserved'] == 0
        assert report['performance'][0]['remaining'] == len(world.seats)
        login(client, world.other)
        assert client.get(f'/shows/{world.show.pk}/checkout/?seats={world.seats[0].pk}').status_code == 200
    assert list(Order.objects.values()) == before
    assert list(Claim.objects.values()) == claims


def test_expiry_worker_persists_cleanup_without_a_page_request(world):
    order = book(world)
    with patch('tickets.services.clock', return_value=order.deadline):
        call_command('expire_orders', stdout=StringIO())
    order.refresh_from_db()
    assert order.status == 'cancelled' and order.cancellation_reason == 'expired'
    assert not order.claims.exists()


def test_expiry_worker_loop_is_interruptible_and_rejects_invalid_interval():
    with pytest.raises(CommandError):
        call_command('expire_orders', interval=0, stdout=StringIO())
    with patch('tickets.management.commands.expire_orders.time.sleep', side_effect=KeyboardInterrupt):
        with patch('tickets.services.expire_orders') as reconcile:
            call_command('expire_orders', loop=True, interval=1, stdout=StringIO())
    reconcile.assert_called_once()


def test_create_response_returns_exact_owned_record_identifier(client, world):
    login(client, world.owner)
    response = client.post('/manage/concert/', {'name': 'Machine identifiable'})
    assert response.status_code == 302
    created = Concert.objects.get(name='Machine identifiable')
    assert int(response['X-Record-ID']) == created.pk
    assert created.organizer_id == world.owner.organizer_id


def test_demo_cli_requires_write_opt_in_before_any_network_or_password_prompt():
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run([sys.executable, 'examples/http_client.py', '--base-url',
                             'http://127.0.0.1:1', 'organizer-demo'],
                            cwd=root, text=True, capture_output=True, timeout=5)
    assert result.returncode == 2 and '--allow-write' in result.stderr


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('debug,allowed', [(True, False), (False, True)])
def test_demo_refuses_server_without_development_write_permission(live_server, settings, debug, allowed):
    from examples.http_client import TicketClient, organizer_demo, ExampleError
    settings.DEBUG = debug
    settings.ALLOW_DEMO_WRITES = allowed
    with pytest.raises(ExampleError, match='demo'):
        organizer_demo(TicketClient(live_server.url), password='password1')
    assert not Account.objects.exists() and not Concert.objects.exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize('rejected_operation', ['payment', 'refund'])
def test_demo_detects_business_failure_hidden_by_302(live_server, settings, rejected_operation):
    from examples.http_client import TicketClient, organizer_demo, customer_demo, ExampleError
    settings.ALLOW_DEMO_WRITES = True
    settings.DEBUG = True
    event = organizer_demo(TicketClient(live_server.url), password='password1')
    target = 'tickets.views.s.pay' if rejected_operation == 'payment' else 'tickets.views.s.cancel'
    def reject(actor, order_id, *args, **kwargs):
        if rejected_operation == 'refund':
            return s.get_order(actor, order_id)  # simulate a silent no-op with HTTP 302
        from tickets.rules import RuleError
        raise RuleError('Deliberately rejected')
    with patch(target, side_effect=reject):
        with pytest.raises(ExampleError, match='業務狀態'):
            customer_demo(TicketClient(live_server.url), show_id=event['show_id'],
                          seat_id=event['seat_id'], password='password2')
    order = Order.objects.get()
    assert order.status == ('pending' if rejected_operation == 'payment' else 'paid')
