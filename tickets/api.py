"""Versioned JSON API built as a thin adapter over the existing services."""
import hashlib
import secrets
from decimal import Decimal
from typing import Literal
from uuid import UUID

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core import signing
from django.utils import timezone
from django.db import OperationalError, InterfaceError
from ninja import Header, NinjaAPI, Query, Status
from ninja.errors import HttpError, ValidationError as NinjaValidationError
from ninja.security import HttpBearer

from . import services as service
from .models import Account
from .rules import RuleError
from .schemas import (
    AccountOut, AuthOut, CheckoutIn, ConcertIn, ConcertOut,
    CustomerProfileIn, CustomerProfileOut, CustomerRegisterIn, DetailOut,
    LoginIn, ManagedConcertOut, ManagedPromoOut, ManagedSeatOut,
    ManagedShowOut, ManagedZoneOut, MoneySummaryOut, OrderOut, OrderUpdateIn,
    OrganizerProfileIn, OrganizerProfileOut, OrganizerRegisterIn, PaymentIn,
    PreviewIn, PromoIn, ReleaseOut, ReportsOut, SeatIn, ShowIn, ShowOut,
    ZoneIn,
)


TOKEN_SALT = 'superior-ticket.api-v1.access-token'
TOKEN_MAX_AGE = int(getattr(settings, 'API_TOKEN_MAX_AGE', 60 * 60 * 24))
TWOPLACES = Decimal('0.00')


def _credential_fingerprint(account):
    return hashlib.sha256(account.password_hash.encode()).hexdigest()


def _issue_token(account):
    return signing.dumps(
        {'sub': account.pk, 'role': account.role,
         'credential': _credential_fingerprint(account)},
        salt=TOKEN_SALT, compress=True,
    )


class SignedBearer(HttpBearer):
    """A signed, expiring token with no server-side token session."""

    def authenticate(self, request, token):
        try:
            payload = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
            account = Account.objects.select_related('organizer').filter(
                pk=payload.get('sub'), role=payload.get('role')).first()
            if not account or not secrets.compare_digest(
                    payload.get('credential', ''), _credential_fingerprint(account)):
                return None
            return account
        except (signing.BadSignature, signing.SignatureExpired, TypeError, ValueError):
            return None


bearer = SignedBearer()


class ContractNinjaAPI(NinjaAPI):
    """Publish the shared error contract that endpoint code already enforces."""

    _NOT_FOUND_OPERATIONS = {
        'GET /api/v1/concerts/{concert_id}',
        'GET /api/v1/shows/{show_id}',
        'POST /api/v1/shows/{show_id}/checkout/preview',
        'POST /api/v1/shows/{show_id}/checkout',
        'GET /api/v1/orders/{order_id}',
        'PATCH /api/v1/orders/{order_id}',
        'POST /api/v1/orders/{order_id}/pay',
        'POST /api/v1/orders/{order_id}/cancel',
        'POST /api/v1/manage/orders/{order_id}/release',
        'POST /api/v1/manage/orders/{order_id}/cancel',
        'POST /api/v1/manage/shows',
        'POST /api/v1/manage/zones',
        'POST /api/v1/manage/seats',
    }

    @staticmethod
    def _detail_response(description):
        return {
            'description': description,
            'content': {
                'application/json': {
                    'schema': {'$ref': '#/components/schemas/DetailOut'},
                },
            },
        }

    @classmethod
    def _add_error_response(cls, responses, status, description):
        if status not in responses and str(status) not in responses:
            responses[status] = cls._detail_response(description)

    @staticmethod
    def _can_fail_transport_validation(operation):
        if operation.get('requestBody'):
            return True
        for parameter in operation.get('parameters', []):
            schema = parameter.get('schema', {})
            if schema.get('type') in {'integer', 'boolean'} or schema.get('enum'):
                return True
        return False

    def get_openapi_schema(self, *, path_prefix=None, path_params=None):
        schema = super().get_openapi_schema(
            path_prefix=path_prefix, path_params=path_params)
        for path, path_item in schema['paths'].items():
            for method, operation in path_item.items():
                if method.upper() not in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE'}:
                    continue
                responses = operation.setdefault('responses', {})
                self._add_error_response(responses, 503, 'Database temporarily unavailable. Check order status before resubmitting.')
                responses[503]['headers'] = {'Retry-After': {'schema': {'type': 'integer'}}}
                if operation.get('requestBody'):
                    self._add_error_response(
                        responses, 400, 'Malformed JSON or a rejected business rule.')
                if operation.get('security'):
                    self._add_error_response(
                        responses, 401,
                        'Missing, invalid, expired, or superseded Bearer token.')
                tags = set(operation.get('tags', []))
                if 'Customer' in tags:
                    operation['x-required-role'] = 'customer'
                    self._add_error_response(
                        responses, 403, 'The authenticated account is not a customer.')
                elif tags & {'Organizer', 'Organizer resources'}:
                    operation['x-required-role'] = 'organizer'
                    self._add_error_response(
                        responses, 403, 'The authenticated account is not an organizer.')
                operation_key = f'{method.upper()} {path}'
                if (operation_key in self._NOT_FOUND_OPERATIONS
                        or path.startswith('/api/v1/manage/concerts/{record_id}')
                        or path.startswith('/api/v1/manage/shows/{record_id}')
                        or path.startswith('/api/v1/manage/zones/{record_id}')
                        or path.startswith('/api/v1/manage/seats/{record_id}')
                        or path.startswith('/api/v1/manage/promos/{record_id}')):
                    self._add_error_response(
                        responses, 404,
                        'The resource does not exist or is not visible to this account.')
                if self._can_fail_transport_validation(operation):
                    self._add_error_response(
                        responses, 422,
                        'Request body, path, or query validation failed.')
        return schema


api = ContractNinjaAPI(
    title='Superior Ticket JSON API',
    version='1.0.0',
    description=(
        'Versioned REST API for the Superior Ticket system. Public catalog and '
        'authentication endpoints need no token. For protected endpoints, use '
        '`POST /auth/login`, then enter the returned token in **Authorize**.'
    ),
    auth=bearer,
    docs_url='/docs',
    openapi_url='/openapi.json',
    urls_namespace='api-v1',
)


@api.exception_handler(OperationalError)
@api.exception_handler(InterfaceError)
def unavailable(request, exc):
    # SQL errors such as deadlocks, cancellations and bad credentials are not outages.
    state = getattr(exc.__cause__, 'sqlstate', None)
    if state and not (state.startswith('08') or state in {'57P01', '57P02', '57P03', '53300'}):
        raise exc
    detail = ('Database temporarily unavailable. Check your order before retrying. '
              'For checkout, reuse the original Idempotency-Key.')
    response = api.create_response(request, {'detail': detail}, status=503)
    response['Retry-After'] = '2'
    response['Cache-Control'] = 'no-store'
    return response


@api.exception_handler(RuleError)
def rule_error(request, exc):
    return api.create_response(request, {'detail': str(exc)}, status=400)


@api.exception_handler(NinjaValidationError)
def validation_error(request, exc):
    messages = []
    for item in exc.errors:
        location = '.'.join(str(part) for part in item.get('loc', []) if part not in ['body'])
        message = item.get('msg', 'Invalid value')
        messages.append(f'{location}: {message}' if location else message)
    return api.create_response(request, {'detail': '; '.join(messages)}, status=422)


def _actor(request, role=None):
    actor = request.auth
    if role and actor.role != role:
        raise HttpError(403, 'You are not authorized for this operation.')
    return actor


def _local(value):
    return timezone.localtime(value) if value else None


def _amount(value):
    return Decimal(value or 0).quantize(TWOPLACES)


def _account_data(account):
    return {
        'id': account.pk, 'role': account.role, 'name': account.name,
        'email': account.email, 'phone': account.phone,
        'organizer_id': account.organizer_id,
    }


def _organizer_data(organizer):
    return {
        'id': organizer.pk, 'name': organizer.name, 'email': organizer.email,
        'phone': organizer.phone,
    }


def _concert_data(concert):
    return {
        'id': concert.pk, 'name': concert.name, 'description': concert.description,
        'status': concert.public_status,
        'organizer': _organizer_data(concert.organizer),
        'shows': [
            {'id': show.pk, 'starts_at': _local(show.starts_at),
             'location': show.location, 'status': show.public_status}
            for show in concert.public_shows
        ],
    }


def _show_data(show):
    return {
        'id': show.pk, 'concert_id': show.concert_id,
        'concert_name': show.concert.name, 'starts_at': _local(show.starts_at),
        'location': show.location, 'status': show.public_status,
        'organizer': _organizer_data(show.concert.organizer),
        'zones': [
            {
                'id': zone.pk, 'name': zone.name, 'price': _amount(zone.price),
                'seats': [
                    {'id': seat.pk, 'number': seat.number, 'status': seat.public_status}
                    for seat in seats
                ],
            }
            for zone, seats in show.seat_rows
        ],
    }


def _order_data(order):
    tickets = list(order.tickets.select_related('seat__zone').order_by('id'))
    ticket_rows = []
    for ticket in tickets:
        ticket.order = order  # preserve the read-only effective status projection
        ticket_rows.append({
            'id': ticket.pk, 'seat_id': ticket.seat_id,
            'zone_id': ticket.seat.zone_id, 'zone': ticket.seat.zone.name,
            'seat': ticket.seat.number, 'holder': ticket.holder,
            'unit_price': _amount(ticket.unit_price), 'status': ticket.state,
        })
    return {
        'id': order.pk, 'customer_id': order.customer_id, 'show_id': order.show_id,
        'concert_id': order.show.concert_id, 'concert': order.show.concert.name,
        'starts_at': _local(order.show.starts_at), 'location': order.show.location,
        'created_at': _local(order.created_at), 'deadline': _local(order.deadline),
        'name': order.name, 'email': order.email, 'phone': order.phone,
        'status': order.status, 'payment_state': order.payment_state,
        'subtotal': _amount(order.subtotal), 'discount': _amount(order.discount),
        'total': _amount(order.total), 'promo_code': order.promo_code,
        'paid_at': _local(order.paid_at), 'cancelled_at': _local(order.cancelled_at),
        'cancellation_reason': order.cancellation_reason,
        'refunded_at': _local(order.refunded_at),
        'refund_amount': _amount(order.refund_amount) if order.refund_amount is not None else None,
        'tickets': ticket_rows,
    }


def _owned(actor, kind, pk):
    try:
        return service.get_owned(actor, kind, pk)
    except RuleError as exc:
        raise HttpError(404, str(exc))


def _visible_order(actor, order_id):
    try:
        return service.get_order(actor, order_id)
    except RuleError as exc:
        raise HttpError(404, str(exc))


def _public_show(show_id):
    try:
        return service.show_details(show_id)
    except RuleError as exc:
        raise HttpError(404, str(exc))


def _holder_names(holders, seat_ids):
    if isinstance(holders, list):
        return holders
    if set(holders) != set(seat_ids):
        raise RuleError('Provide one real name for every selected seat.')
    return [holders[seat_id] for seat_id in seat_ids]


# Authentication -----------------------------------------------------------

@api.post('/auth/register/customer', response={201: AccountOut, 400: DetailOut},
          auth=None, tags=['Authentication'])
def register_customer(request, payload: CustomerRegisterIn):
    account = service.register(payload.model_dump(), role='customer')
    return Status(201, _account_data(account))


@api.post('/auth/register/organizer', response={201: AccountOut, 400: DetailOut},
          auth=None, tags=['Authentication'])
def register_organizer(request, payload: OrganizerRegisterIn):
    account = service.register(payload.model_dump(), role='organizer')
    return Status(201, _account_data(account))


@api.post('/auth/login', response={200: AuthOut, 401: DetailOut}, auth=None,
          tags=['Authentication'])
def login(request, payload: LoginIn):
    account = Account.objects.select_related('organizer').filter(
        role=payload.role, email_key=payload.email.strip().lower()).first()
    if not account or not check_password(payload.password, account.password_hash):
        raise HttpError(401, 'Invalid email, password, or role.')
    return {
        'access_token': _issue_token(account), 'token_type': 'bearer',
        'expires_in': TOKEN_MAX_AGE, 'account': _account_data(account),
    }


@api.get('/auth/me', response=AccountOut, tags=['Authentication'])
def me(request):
    return _account_data(_actor(request))


# Public catalog -----------------------------------------------------------

@api.get('/concerts', response=list[ConcertOut], auth=None, tags=['Public catalog'])
def concerts(request, status: Literal['all', 'available', 'sold_out', 'ended'] = Query('all')):
    rows = service.catalog()
    if status != 'all':
        rows = [concert for concert in rows if concert.public_status == status]
    return [_concert_data(concert) for concert in rows]


@api.get('/concerts/{concert_id}', response={200: ConcertOut, 404: DetailOut},
         auth=None, tags=['Public catalog'])
def concert_detail(request, concert_id: int):
    concert = next((row for row in service.catalog() if row.pk == concert_id), None)
    if not concert:
        raise HttpError(404, 'Concert was not found or is not publicly configured.')
    return _concert_data(concert)


@api.get('/shows/{show_id}', response={200: ShowOut, 404: DetailOut},
         auth=None, tags=['Public catalog'])
def show_detail(request, show_id: int):
    return _show_data(_public_show(show_id))


# Customer ----------------------------------------------------------------

@api.get('/profile', response=CustomerProfileOut, tags=['Customer'])
def customer_profile(request):
    return _account_data(_actor(request, 'customer'))


@api.put('/profile', response={200: CustomerProfileOut, 400: DetailOut}, tags=['Customer'])
def update_customer_profile(request, payload: CustomerProfileIn):
    account = service.update_profile(_actor(request, 'customer'), payload.model_dump())
    return _account_data(account)


@api.post('/shows/{show_id}/checkout/preview',
          response={200: MoneySummaryOut, 400: DetailOut}, tags=['Customer'])
def checkout_preview(request, show_id: int, payload: PreviewIn):
    _public_show(show_id)
    subtotal, discount, total = service.quote(
        _actor(request, 'customer'), show_id, payload.seats, payload.promo_code)
    return {'subtotal': _amount(subtotal), 'discount': _amount(discount),
            'total': _amount(total)}


@api.post('/shows/{show_id}/checkout', response={201: OrderOut, 200: OrderOut, 400: DetailOut, 409: DetailOut, 429: DetailOut},
          tags=['Customer'])
def checkout(request, show_id: int, payload: CheckoutIn,
             checkout_key: UUID | None = Header(None, alias='Idempotency-Key')):
    """Use a fresh UUID per purchase. Identical retries return the existing order (200)."""
    _public_show(show_id)
    try:
        order = service.create_order(
            _actor(request, 'customer'), show_id, payload.seats,
            _holder_names(payload.holders, payload.seats),
            {'name': payload.name, 'email': payload.email, 'phone': payload.phone},
            payload.promo_code, checkout_key=checkout_key,
        )
    except service.CheckoutConflict as exc:
        raise HttpError(409, str(exc)) from exc
    return Status(200 if getattr(order, 'checkout_replayed', False) else 201, _order_data(order))


@api.get('/checkouts/{key}', response={200: OrderOut, 404: DetailOut}, tags=['Customer'])
def checkout_status(request, key: UUID):
    """A 404 is provisional while the first request may still be queued."""
    order = service.checkout_status(_actor(request, 'customer'), key)
    if order is None:
        raise HttpError(404, 'No order found for this checkout key.')
    return _order_data(order)


@api.get('/orders', response=list[OrderOut], tags=['Customer'])
def orders(request, period: Literal['upcoming', 'past'] = Query('upcoming')):
    actor = _actor(request, 'customer')
    return [_order_data(order) for order in service.list_orders(actor, period)]


@api.get('/orders/{order_id}', response={200: OrderOut, 404: DetailOut}, tags=['Customer'])
def order_detail(request, order_id: str):
    return _order_data(_visible_order(_actor(request, 'customer'), order_id))


@api.patch('/orders/{order_id}', response={200: OrderOut, 400: DetailOut, 404: DetailOut},
           tags=['Customer'])
def update_order(request, order_id: str, payload: OrderUpdateIn):
    actor = _actor(request, 'customer')
    order = _visible_order(actor, order_id)
    contact = {
        'name': payload.name if payload.name is not None else order.name,
        'email': payload.email if payload.email is not None else order.email,
        'phone': payload.phone if payload.phone is not None else order.phone,
    }
    holders = None
    if payload.holders is not None:
        tickets = list(order.tickets.order_by('id'))
        if isinstance(payload.holders, list):
            holders = payload.holders
        else:
            current = {ticket.seat_id: ticket.holder for ticket in tickets}
            if not set(payload.holders).issubset(current):
                raise RuleError('Ticket holder seats must belong to this order.')
            current.update(payload.holders)
            holders = [current[ticket.seat_id] for ticket in tickets]
    return _order_data(service.edit_order(actor, order_id, contact, holders))


@api.post('/orders/{order_id}/pay', response={200: OrderOut, 400: DetailOut}, tags=['Customer'])
def pay_order(request, order_id: str, payload: PaymentIn):
    actor = _actor(request, 'customer')
    _visible_order(actor, order_id)
    return _order_data(service.pay(actor, order_id, payload.result == 'success'))


@api.post('/orders/{order_id}/cancel', response={200: OrderOut, 400: DetailOut},
          tags=['Customer'])
def cancel_order(request, order_id: str):
    actor = _actor(request, 'customer')
    _visible_order(actor, order_id)
    return _order_data(service.cancel(actor, order_id, True))


# Organizer profile and orders --------------------------------------------

@api.get('/manage/profile', response=OrganizerProfileOut, tags=['Organizer'])
def organizer_profile(request):
    return _organizer_data(_actor(request, 'organizer').organizer)


@api.put('/manage/profile', response={200: OrganizerProfileOut, 400: DetailOut},
         tags=['Organizer'])
def update_organizer_profile(request, payload: OrganizerProfileIn):
    actor = _actor(request, 'organizer')
    organizer = service.manage(actor, 'organizer', payload.model_dump(), actor.organizer_id)
    return _organizer_data(organizer)


@api.get('/manage/orders', response=list[OrderOut], tags=['Organizer'])
def organizer_orders(request):
    actor = _actor(request, 'organizer')
    return [_order_data(order) for order in service.list_orders(actor)]


@api.post('/manage/orders/{order_id}/release',
          response={200: ReleaseOut, 400: DetailOut, 404: DetailOut}, tags=['Organizer'])
def release_order(request, order_id: str):
    actor = _actor(request, 'organizer')
    _visible_order(actor, order_id)
    count = service.release(actor, order_id, True)
    return {'released_seats': count, 'order': _order_data(_visible_order(actor, order_id))}


@api.post('/manage/orders/{order_id}/cancel',
          response={200: OrderOut, 400: DetailOut, 404: DetailOut}, tags=['Organizer'])
def organizer_cancel_order(request, order_id: str):
    actor = _actor(request, 'organizer')
    _visible_order(actor, order_id)
    return _order_data(service.cancel(actor, order_id, True))


@api.get('/manage/reports', response=ReportsOut, tags=['Organizer'])
def organizer_reports(request):
    data = service.reports(_actor(request, 'organizer'))
    for row in data['revenue']:
        row['revenue'] = _amount(row['revenue'])
    for row in data['performance']:
        row['revenue'] = _amount(row['revenue'])
        row['sold_percent'] = _amount(row['sold_percent'])
    for row in data['promos']:
        row['discount'] = _amount(row['discount'])
    return data


# Organizer-owned resource CRUD -------------------------------------------

def _concert_record(obj):
    return {'id': obj.pk, 'organizer_id': obj.organizer_id,
            'name': obj.name, 'description': obj.description}


def _show_record(obj):
    return {'id': obj.pk, 'concert_id': obj.concert_id,
            'starts_at': _local(obj.starts_at), 'location': obj.location}


def _zone_record(obj):
    return {'id': obj.pk, 'show_id': obj.show_id, 'name': obj.name,
            'price': _amount(obj.price)}


def _seat_record(obj):
    return {'id': obj.pk, 'zone_id': obj.zone_id, 'number': obj.number}


def _promo_record(obj):
    return {'id': obj.pk, 'organizer_id': obj.organizer_id, 'code': obj.code,
            'enabled': obj.enabled, 'start_date': obj.start_date,
            'end_date': obj.end_date, 'kind': obj.kind,
            'value': _amount(obj.value), 'removed': obj.removed}


@api.get('/manage/concerts', response=list[ManagedConcertOut], tags=['Organizer resources'])
def list_concerts(request):
    return [_concert_record(obj) for obj in service.records(
        _actor(request, 'organizer'), 'concert').order_by('pk')]


@api.post('/manage/concerts', response={201: ManagedConcertOut, 400: DetailOut},
          tags=['Organizer resources'])
def create_concert(request, payload: ConcertIn):
    return Status(201, _concert_record(service.manage(
        _actor(request, 'organizer'), 'concert', payload.model_dump())))


@api.get('/manage/concerts/{record_id}', response={200: ManagedConcertOut, 404: DetailOut},
         tags=['Organizer resources'])
def get_concert(request, record_id: int):
    return _concert_record(_owned(_actor(request, 'organizer'), 'concert', record_id))


@api.put('/manage/concerts/{record_id}', response={200: ManagedConcertOut, 400: DetailOut, 404: DetailOut},
         tags=['Organizer resources'])
def update_concert(request, record_id: int, payload: ConcertIn):
    actor = _actor(request, 'organizer'); _owned(actor, 'concert', record_id)
    return _concert_record(service.manage(actor, 'concert', payload.model_dump(), record_id))


@api.delete('/manage/concerts/{record_id}', response={204: None, 400: DetailOut, 404: DetailOut},
            tags=['Organizer resources'])
def delete_concert(request, record_id: int):
    actor = _actor(request, 'organizer'); _owned(actor, 'concert', record_id)
    service.remove(actor, 'concert', record_id)
    return Status(204, None)


@api.get('/manage/shows', response=list[ManagedShowOut], tags=['Organizer resources'])
def list_shows(request):
    return [_show_record(obj) for obj in service.records(
        _actor(request, 'organizer'), 'show').select_related('concert').order_by('pk')]


@api.post('/manage/shows', response={201: ManagedShowOut, 400: DetailOut},
          tags=['Organizer resources'])
def create_show(request, payload: ShowIn):
    actor = _actor(request, 'organizer')
    _owned(actor, 'concert', payload.concert)
    return Status(201, _show_record(service.manage(
        actor, 'show', payload.model_dump())))


@api.get('/manage/shows/{record_id}', response={200: ManagedShowOut, 404: DetailOut},
         tags=['Organizer resources'])
def get_show(request, record_id: int):
    return _show_record(_owned(_actor(request, 'organizer'), 'show', record_id))


@api.put('/manage/shows/{record_id}', response={200: ManagedShowOut, 400: DetailOut, 404: DetailOut},
         tags=['Organizer resources'])
def update_show(request, record_id: int, payload: ShowIn):
    actor = _actor(request, 'organizer'); _owned(actor, 'show', record_id)
    _owned(actor, 'concert', payload.concert)
    return _show_record(service.manage(actor, 'show', payload.model_dump(), record_id))


@api.delete('/manage/shows/{record_id}', response={204: None, 400: DetailOut, 404: DetailOut},
            tags=['Organizer resources'])
def delete_show(request, record_id: int):
    actor = _actor(request, 'organizer'); _owned(actor, 'show', record_id)
    service.remove(actor, 'show', record_id)
    return Status(204, None)


@api.get('/manage/zones', response=list[ManagedZoneOut], tags=['Organizer resources'])
def list_zones(request):
    return [_zone_record(obj) for obj in service.records(
        _actor(request, 'organizer'), 'zone').select_related('show').order_by('pk')]


@api.post('/manage/zones', response={201: ManagedZoneOut, 400: DetailOut},
          tags=['Organizer resources'])
def create_zone(request, payload: ZoneIn):
    actor = _actor(request, 'organizer')
    _owned(actor, 'show', payload.show)
    return Status(201, _zone_record(service.manage(
        actor, 'zone', payload.model_dump())))


@api.get('/manage/zones/{record_id}', response={200: ManagedZoneOut, 404: DetailOut},
         tags=['Organizer resources'])
def get_zone(request, record_id: int):
    return _zone_record(_owned(_actor(request, 'organizer'), 'zone', record_id))


@api.put('/manage/zones/{record_id}', response={200: ManagedZoneOut, 400: DetailOut, 404: DetailOut},
         tags=['Organizer resources'])
def update_zone(request, record_id: int, payload: ZoneIn):
    actor = _actor(request, 'organizer'); _owned(actor, 'zone', record_id)
    _owned(actor, 'show', payload.show)
    return _zone_record(service.manage(actor, 'zone', payload.model_dump(), record_id))


@api.delete('/manage/zones/{record_id}', response={204: None, 400: DetailOut, 404: DetailOut},
            tags=['Organizer resources'])
def delete_zone(request, record_id: int):
    actor = _actor(request, 'organizer'); _owned(actor, 'zone', record_id)
    service.remove(actor, 'zone', record_id)
    return Status(204, None)


@api.get('/manage/seats', response=list[ManagedSeatOut], tags=['Organizer resources'])
def list_seats(request):
    return [_seat_record(obj) for obj in service.records(
        _actor(request, 'organizer'), 'seat').select_related('zone').order_by('pk')]


@api.post('/manage/seats', response={201: ManagedSeatOut, 400: DetailOut},
          tags=['Organizer resources'])
def create_seat(request, payload: SeatIn):
    actor = _actor(request, 'organizer')
    _owned(actor, 'zone', payload.zone)
    return Status(201, _seat_record(service.manage(
        actor, 'seat', payload.model_dump())))


@api.get('/manage/seats/{record_id}', response={200: ManagedSeatOut, 404: DetailOut},
         tags=['Organizer resources'])
def get_seat(request, record_id: int):
    return _seat_record(_owned(_actor(request, 'organizer'), 'seat', record_id))


@api.put('/manage/seats/{record_id}', response={200: ManagedSeatOut, 400: DetailOut, 404: DetailOut},
         tags=['Organizer resources'])
def update_seat(request, record_id: int, payload: SeatIn):
    actor = _actor(request, 'organizer'); _owned(actor, 'seat', record_id)
    _owned(actor, 'zone', payload.zone)
    return _seat_record(service.manage(actor, 'seat', payload.model_dump(), record_id))


@api.delete('/manage/seats/{record_id}', response={204: None, 400: DetailOut, 404: DetailOut},
            tags=['Organizer resources'])
def delete_seat(request, record_id: int):
    actor = _actor(request, 'organizer'); _owned(actor, 'seat', record_id)
    service.remove(actor, 'seat', record_id)
    return Status(204, None)


@api.get('/manage/promos', response=list[ManagedPromoOut], tags=['Organizer resources'])
def list_promos(request, include_removed: bool = Query(False)):
    rows = service.records(_actor(request, 'organizer'), 'promo').order_by('pk')
    if not include_removed:
        rows = rows.filter(removed=False)
    return [_promo_record(obj) for obj in rows]


@api.post('/manage/promos', response={201: ManagedPromoOut, 400: DetailOut},
          tags=['Organizer resources'])
def create_promo(request, payload: PromoIn):
    return Status(201, _promo_record(service.manage(
        _actor(request, 'organizer'), 'promo', payload.model_dump())))


@api.get('/manage/promos/{record_id}', response={200: ManagedPromoOut, 404: DetailOut},
         tags=['Organizer resources'])
def get_promo(request, record_id: int):
    return _promo_record(_owned(_actor(request, 'organizer'), 'promo', record_id))


@api.put('/manage/promos/{record_id}', response={200: ManagedPromoOut, 400: DetailOut, 404: DetailOut},
         tags=['Organizer resources'])
def update_promo(request, record_id: int, payload: PromoIn):
    actor = _actor(request, 'organizer'); _owned(actor, 'promo', record_id)
    return _promo_record(service.manage(actor, 'promo', payload.model_dump(), record_id))


@api.delete('/manage/promos/{record_id}', response={204: None, 400: DetailOut, 404: DetailOut},
            tags=['Organizer resources'])
def delete_promo(request, record_id: int):
    actor = _actor(request, 'organizer'); _owned(actor, 'promo', record_id)
    service.remove(actor, 'promo', record_id)
    return Status(204, None)
