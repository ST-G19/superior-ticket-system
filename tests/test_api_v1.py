"""End-to-end contracts for the parallel /api/v1 JSON API."""
import json
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone

from tickets.models import Account, Claim, Concert, Order, Promo, Seat, Show, Zone


pytestmark = pytest.mark.django_db


def request_json(client, method, path, payload=None, token=None):
    headers = {'HTTP_AUTHORIZATION': f'Bearer {token}'} if token else {}
    body = json.dumps(payload) if payload is not None else ''
    return client.generic(method, path, data=body, content_type='application/json', **headers)


def login_token(client, account, password='password1'):
    response = request_json(client, 'POST', '/api/v1/auth/login', {
        'role': account.role, 'email': account.email, 'password': password,
    })
    assert response.status_code == 200, response.content
    return response.json()['access_token']


def register_owner(client, suffix='new'):
    response = request_json(client, 'POST', '/api/v1/auth/register/organizer', {
        'name': f'Owner {suffix}', 'email': f'owner-{suffix}@example.tw',
        'password': 'password1', 'organization_name': f'Studio {suffix}',
        'contact_email': f'public-{suffix}@example.tw',
    })
    assert response.status_code == 201, response.content
    account = Account.objects.get(pk=response.json()['id'])
    return account, login_token(client, account)


def test_swagger_openapi_and_standard_auth_errors(client):
    docs = client.get('/api/v1/docs')
    assert docs.status_code == 200 and b'SwaggerUIBundle' in docs.content
    specification = client.get('/api/v1/openapi.json')
    assert specification.status_code == 200
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            assert key not in result, f'duplicate OpenAPI key: {key}'
            result[key] = value
        return result
    document = json.loads(specification.content, object_pairs_hook=unique_object)
    assert '/api/v1/auth/login' in document['paths']
    assert document['components']['securitySchemes']
    profile_responses = document['paths']['/api/v1/profile']['put']['responses']
    assert {'200', '400', '401', '403', '422'} <= set(profile_responses)
    checkout = document['paths']['/api/v1/shows/{show_id}/checkout']['post']
    assert checkout['x-required-role'] == 'customer'
    assert {'201', '400', '401', '403', '404', '422'} <= set(checkout['responses'])
    managed = document['paths']['/api/v1/manage/shows']['post']
    assert managed['x-required-role'] == 'organizer'
    assert {'201', '400', '401', '403', '404', '422'} <= set(managed['responses'])
    response = client.get('/api/v1/auth/me')
    assert response.status_code == 401 and set(response.json()) == {'detail'}
    response = client.get('/api/v1/auth/me', HTTP_AUTHORIZATION='Bearer invalid')
    assert response.status_code == 401 and set(response.json()) == {'detail'}


def test_customer_and_organizer_registration_login_me_and_role_isolation(client):
    customer_response = request_json(client, 'POST', '/api/v1/auth/register/customer', {
        'name': 'API Customer', 'email': 'api-customer@example.tw',
        'phone': '0911222333', 'password': 'password1',
    })
    assert customer_response.status_code == 201
    customer = Account.objects.get(pk=customer_response.json()['id'])
    customer_token = login_token(client, customer)
    owner, owner_token = register_owner(client)

    assert client.get('/api/v1/auth/me', HTTP_AUTHORIZATION=f'Bearer {customer_token}').json() == {
        'id': customer.pk, 'role': 'customer', 'name': customer.name,
        'email': customer.email, 'phone': customer.phone, 'organizer_id': None,
    }
    assert client.get('/api/v1/auth/me', HTTP_AUTHORIZATION=f'Bearer {owner_token}').json()['role'] == 'organizer'
    assert client.get('/api/v1/profile', HTTP_AUTHORIZATION=f'Bearer {owner_token}').status_code == 403
    assert client.get('/api/v1/manage/profile', HTTP_AUTHORIZATION=f'Bearer {customer_token}').status_code == 403
    failed = request_json(client, 'POST', '/api/v1/auth/login', {
        'role': 'customer', 'email': customer.email, 'password': 'wrong-pass',
    })
    assert failed.status_code == 401 and set(failed.json()) == {'detail'}


def test_public_catalog_filter_detail_show_money_and_taipei_time(client, world):
    response = client.get('/api/v1/concerts?status=available')
    assert response.status_code == 200
    concert = response.json()[0]
    assert concert['id'] == world.concert.pk and concert['status'] == 'available'
    assert concert['organizer']['email'] == world.organizer.email
    assert concert['shows'][0]['starts_at'].endswith('+08:00')
    detail = client.get(f'/api/v1/concerts/{world.concert.pk}')
    assert detail.status_code == 200 and detail.json()['description'] == world.concert.description
    show = client.get(f'/api/v1/shows/{world.show.pk}')
    assert show.status_code == 200
    data = show.json()
    assert data['zones'][0]['price'] == '100.00'
    assert {seat['status'] for seat in data['zones'][0]['seats']} == {'available'}
    assert client.get('/api/v1/concerts?status=invalid').status_code == 422


def test_customer_preview_checkout_edit_pay_cancel_refund(client, world):
    token = login_token(client, world.customer)
    authorization = {'HTTP_AUTHORIZATION': f'Bearer {token}'}
    seats = [seat.pk for seat in world.seats[:2]]
    preview = request_json(client, 'POST', f'/api/v1/shows/{world.show.pk}/checkout/preview',
                           {'seats': seats, 'promo_code': ''}, token)
    assert preview.status_code == 200
    assert preview.json() == {'subtotal': '200.00', 'discount': '0.00', 'total': '200.00'}
    assert not Claim.objects.exists() and not Order.objects.exists()

    created = request_json(client, 'POST', f'/api/v1/shows/{world.show.pk}/checkout', {
        'seats': seats, **world.contact,
        'holders': {str(seats[0]): 'First holder', str(seats[1]): 'Second holder'},
    }, token)
    assert created.status_code == 201, created.content
    order_id = created.json()['id']
    assert created.json()['deadline'].endswith('+08:00')
    assert created.json()['status'] == 'pending' and Claim.objects.count() == 2

    listing = client.get('/api/v1/orders?period=upcoming', **authorization)
    assert [row['id'] for row in listing.json()] == [order_id]
    changed = request_json(client, 'PATCH', f'/api/v1/orders/{order_id}', {
        'name': 'New contact', 'holders': {str(seats[0]): 'Changed holder'},
    }, token)
    assert changed.status_code == 200
    assert changed.json()['name'] == 'New contact'
    assert {ticket['seat_id']: ticket['holder'] for ticket in changed.json()['tickets']} == {
        seats[0]: 'Changed holder', seats[1]: 'Second holder',
    }

    failed = request_json(client, 'POST', f'/api/v1/orders/{order_id}/pay',
                          {'result': 'failure'}, token)
    assert failed.status_code == 200 and failed.json()['status'] == 'pending'
    paid = request_json(client, 'POST', f'/api/v1/orders/{order_id}/pay',
                        {'result': 'success'}, token)
    assert paid.status_code == 200 and paid.json()['payment_state'] == 'paid'
    locked = request_json(client, 'PATCH', f'/api/v1/orders/{order_id}',
                          {'holders': {str(seats[0]): 'Too late'}}, token)
    assert locked.status_code == 400 and set(locked.json()) == {'detail'}

    cancelled = request_json(client, 'POST', f'/api/v1/orders/{order_id}/cancel', {}, token)
    assert cancelled.status_code == 200
    data = cancelled.json()
    assert data['status'] == 'cancelled' and data['payment_state'] == 'refunded'
    assert data['refund_amount'] == data['total'] == '200.00'
    assert not Claim.objects.filter(order_id=order_id).exists()


def test_customer_profile_api_reuses_validation(client, world):
    token = login_token(client, world.customer)
    updated = request_json(client, 'PUT', '/api/v1/profile', {
        'name': 'Updated Customer', 'email': 'updated-customer@example.tw',
        'phone': '0988777666',
    }, token)
    assert updated.status_code == 200 and updated.json()['name'] == 'Updated Customer'
    invalid = request_json(client, 'PUT', '/api/v1/profile', {
        'name': 'Updated Customer', 'email': 'not-email', 'phone': 'bad',
    }, token)
    assert invalid.status_code == 400 and set(invalid.json()) == {'detail'}


def test_organizer_resource_crud_profile_and_reports(client):
    owner, token = register_owner(client, 'crud')
    profile = request_json(client, 'PUT', '/api/v1/manage/profile', {
        'name': 'CRUD Studio', 'email': 'crud-public@example.tw', 'phone': None,
    }, token)
    assert profile.status_code == 200 and profile.json()['name'] == 'CRUD Studio'

    concert = request_json(client, 'POST', '/api/v1/manage/concerts', {
        'name': 'API Concert', 'description': 'Created by API',
    }, token)
    assert concert.status_code == 201
    concert_id = concert.json()['id']
    concert = request_json(client, 'PUT', f'/api/v1/manage/concerts/{concert_id}', {
        'name': 'API Concert 2', 'description': 'Updated',
    }, token)
    assert concert.status_code == 200 and concert.json()['description'] == 'Updated'

    starts_at = (timezone.localtime() + timedelta(days=20)).isoformat()
    show = request_json(client, 'POST', '/api/v1/manage/shows', {
        'concert': concert_id, 'starts_at': starts_at, 'location': 'API Hall',
    }, token)
    assert show.status_code == 201
    show_id = show.json()['id']
    zone = request_json(client, 'POST', '/api/v1/manage/zones', {
        'show': show_id, 'name': 'VIP', 'price': '300.50',
    }, token)
    assert zone.status_code == 201 and zone.json()['price'] == '300.50'
    zone_id = zone.json()['id']
    seat = request_json(client, 'POST', '/api/v1/manage/seats', {
        'zone': zone_id, 'number': 'V01',
    }, token)
    assert seat.status_code == 201
    seat_id = seat.json()['id']
    promo = request_json(client, 'POST', '/api/v1/manage/promos', {
        'code': 'API10', 'enabled': True, 'kind': 'percent', 'value': '10',
    }, token)
    assert promo.status_code == 201
    promo_id = promo.json()['id']

    assert [row['id'] for row in client.get(
        '/api/v1/manage/concerts', HTTP_AUTHORIZATION=f'Bearer {token}').json()] == [concert_id]
    assert client.get('/api/v1/manage/shows', HTTP_AUTHORIZATION=f'Bearer {token}').json()[0]['id'] == show_id
    assert client.get('/api/v1/manage/zones', HTTP_AUTHORIZATION=f'Bearer {token}').json()[0]['id'] == zone_id
    assert client.get('/api/v1/manage/seats', HTTP_AUTHORIZATION=f'Bearer {token}').json()[0]['id'] == seat_id
    assert client.get('/api/v1/manage/promos', HTTP_AUTHORIZATION=f'Bearer {token}').json()[0]['id'] == promo_id

    reports = client.get('/api/v1/manage/reports', HTTP_AUTHORIZATION=f'Bearer {token}')
    assert reports.status_code == 200
    assert set(reports.json()) == {'sales', 'revenue', 'ticket_status', 'performance', 'promos'}

    assert request_json(client, 'DELETE', f'/api/v1/manage/promos/{promo_id}', token=token).status_code == 204
    assert Promo.objects.get(pk=promo_id).removed
    assert request_json(client, 'DELETE', f'/api/v1/manage/seats/{seat_id}', token=token).status_code == 204
    assert request_json(client, 'DELETE', f'/api/v1/manage/zones/{zone_id}', token=token).status_code == 204
    assert request_json(client, 'DELETE', f'/api/v1/manage/shows/{show_id}', token=token).status_code == 204
    assert request_json(client, 'DELETE', f'/api/v1/manage/concerts/{concert_id}', token=token).status_code == 204
    assert not Concert.objects.filter(organizer=owner.organizer).exists()


def test_organizer_order_release_cancel_and_cross_owner_isolation(client, world):
    customer_token = login_token(client, world.customer)
    owner_token = login_token(client, world.owner)
    foreign_owner, foreign_token = register_owner(client, 'foreign')
    created = request_json(client, 'POST', f'/api/v1/shows/{world.show.pk}/checkout', {
        'seats': [world.seats[0].pk], **world.contact,
        'holders': {str(world.seats[0].pk): 'Guest'},
    }, customer_token)
    order_id = created.json()['id']

    assert client.get('/api/v1/manage/orders', HTTP_AUTHORIZATION=f'Bearer {foreign_token}').json() == []
    assert client.get(f'/api/v1/manage/concerts/{world.concert.pk}',
                      HTTP_AUTHORIZATION=f'Bearer {foreign_token}').status_code == 404
    assert request_json(client, 'POST', f'/api/v1/manage/orders/{order_id}/release', {},
                        foreign_token).status_code == 404
    released = request_json(client, 'POST', f'/api/v1/manage/orders/{order_id}/release', {}, owner_token)
    assert released.status_code == 200 and released.json()['released_seats'] == 1
    assert released.json()['order']['status'] == 'cancelled'

    second = request_json(client, 'POST', f'/api/v1/shows/{world.show.pk}/checkout', {
        'seats': [world.seats[1].pk], **world.contact,
        'holders': {str(world.seats[1].pk): 'Guest 2'},
    }, customer_token)
    cancelled = request_json(client, 'POST',
                             f"/api/v1/manage/orders/{second.json()['id']}/cancel", {}, owner_token)
    assert cancelled.status_code == 200 and cancelled.json()['status'] == 'cancelled'


def test_api_gets_project_expiry_without_database_writes(client, world):
    token = login_token(client, world.customer)
    order = request_json(client, 'POST', f'/api/v1/shows/{world.show.pk}/checkout', {
        'seats': [world.seats[0].pk], **world.contact,
        'holders': {str(world.seats[0].pk): 'Guest'},
    }, token)
    order_id = order.json()['id']
    deadline = Order.objects.get(pk=order_id).deadline
    before_order = list(Order.objects.values())
    before_claims = list(Claim.objects.values())
    with patch('tickets.services.clock', return_value=deadline):
        assert client.get('/api/v1/concerts').status_code == 200
        assert client.get(f'/api/v1/shows/{world.show.pk}').status_code == 200
        detail = client.get(f'/api/v1/orders/{order_id}',
                            HTTP_AUTHORIZATION=f'Bearer {token}')
        assert detail.json()['status'] == 'cancelled'
    assert list(Order.objects.values()) == before_order
    assert list(Claim.objects.values()) == before_claims


def test_api_get_does_not_mutate_unrelated_html_login_session(client, world):
    assert client.get('/login/customer/').status_code == 200
    challenge = client.session['challenge'].copy()
    assert client.get('/api/v1/concerts').status_code == 200
    assert client.session['challenge'] == challenge
