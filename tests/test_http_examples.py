"""Run the documented HTTP client against Django with real CSRF and cookies."""
import pytest
from tickets.models import Account, Claim, Order

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.mark.parametrize('language', ['zh-hant', 'en'])
def test_documented_end_to_end_examples(live_server, language, settings):
    from examples.http_client import TicketClient, organizer_demo, customer_demo

    settings.DEBUG = True
    settings.ALLOW_DEMO_WRITES = True
    owner = TicketClient(live_server.url)
    owner.set_language(language)
    event = organizer_demo(owner, password='examplepass1')
    actor = Account.objects.get(role='organizer')
    assert actor.organizer.concerts.get().pk == event['concert_id']

    customer = TicketClient(live_server.url)
    customer.set_language(language)
    result = customer_demo(customer, show_id=event['show_id'],
                           seat_id=event['seat_id'], promo_code=event['promo_code'],
                           password='examplepass2')
    order = Order.objects.get(pk=result['order_id'])
    assert order.status == 'cancelled'
    assert order.total == 900 and order.refund_amount == 900
    assert order.paid_at and order.refunded_at
    assert result['verified'] and result['refund_amount'] == '900.00'
    assert order.tickets.get().holder == '範例觀眾'
    assert not Claim.objects.filter(order=order).exists()
    assert customer.get('/manage/').status == 403
    assert owner.get('/manage/reports/').status == 200


def test_example_client_preserves_redirects_and_rejects_bad_login(live_server, world):
    from examples.http_client import TicketClient, ExampleError

    client = TicketClient(live_server.url)
    response = client.get('/orders/')
    assert response.status == 302 and response.location.startswith('/login/customer/')
    with pytest.raises(ExampleError):
        client.login('customer', world.customer.email, 'incorrect')
    client.login('customer', world.customer.email, 'password1')
    assert client.get('/orders/').status == 200
    assert client.get('/manage/').status == 403
    with pytest.raises(ValueError):
        client.get('https://example.com/')
