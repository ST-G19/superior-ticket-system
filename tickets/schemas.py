"""Pydantic contracts for the versioned JSON API.

The schemas intentionally describe transport data only. Validation that affects
ticketing behaviour remains in :mod:`tickets.rules` and :mod:`tickets.services`.
"""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from ninja import Schema


Role = Literal['customer', 'organizer']
PublicStatus = Literal['available', 'sold_out', 'ended']


class DetailOut(Schema):
    detail: str


class CustomerRegisterIn(Schema):
    name: str
    email: str
    phone: str
    password: str


class OrganizerRegisterIn(Schema):
    name: str
    email: str
    password: str
    organization_name: str
    contact_email: str | None = None
    contact_phone: str | None = None


class LoginIn(Schema):
    role: Role
    email: str
    password: str


class AccountOut(Schema):
    id: int
    role: Role
    name: str
    email: str
    phone: str | None = None
    organizer_id: int | None = None


class AuthOut(Schema):
    access_token: str
    token_type: Literal['bearer'] = 'bearer'
    expires_in: int
    account: AccountOut


class CustomerProfileIn(Schema):
    name: str
    email: str
    phone: str


class CustomerProfileOut(AccountOut):
    pass


class OrganizerContactOut(Schema):
    id: int
    name: str
    email: str
    phone: str | None = None


class PublicShowSummaryOut(Schema):
    id: int
    starts_at: datetime
    location: str
    status: PublicStatus


class ConcertOut(Schema):
    id: int
    name: str
    description: str
    status: PublicStatus
    organizer: OrganizerContactOut
    shows: list[PublicShowSummaryOut]


class PublicSeatOut(Schema):
    id: int
    number: str
    status: Literal['available', 'reserved', 'sold']


class PublicZoneOut(Schema):
    id: int
    name: str
    price: Decimal
    seats: list[PublicSeatOut]


class ShowOut(Schema):
    id: int
    concert_id: int
    concert_name: str
    starts_at: datetime
    location: str
    status: PublicStatus
    organizer: OrganizerContactOut
    zones: list[PublicZoneOut]


class PreviewIn(Schema):
    seats: list[int]
    promo_code: str = ''


class MoneySummaryOut(Schema):
    subtotal: Decimal
    discount: Decimal
    total: Decimal


class CheckoutIn(Schema):
    seats: list[int]
    name: str
    email: str
    phone: str
    holders: dict[int, str] | list[str]
    promo_code: str = ''


class TicketOut(Schema):
    id: UUID
    seat_id: int
    zone_id: int
    zone: str
    seat: str
    holder: str
    unit_price: Decimal
    status: str


class OrderOut(Schema):
    id: UUID
    customer_id: int
    show_id: int
    concert_id: int
    concert: str
    starts_at: datetime
    location: str
    created_at: datetime
    deadline: datetime
    name: str
    email: str
    phone: str
    status: Literal['pending', 'paid', 'cancelled']
    payment_state: Literal['unpaid', 'paid', 'refunded']
    subtotal: Decimal
    discount: Decimal
    total: Decimal
    promo_code: str
    paid_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancellation_reason: str
    refunded_at: datetime | None = None
    refund_amount: Decimal | None = None
    tickets: list[TicketOut]


class OrderUpdateIn(Schema):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    holders: dict[int, str] | list[str] | None = None


class PaymentIn(Schema):
    result: Literal['success', 'failure']


class OrganizerProfileIn(Schema):
    name: str
    email: str | None = None
    phone: str | None = None


class OrganizerProfileOut(OrganizerContactOut):
    pass


class ConcertIn(Schema):
    name: str
    description: str = ''


class ManagedConcertOut(Schema):
    id: int
    organizer_id: int
    name: str
    description: str


class ShowIn(Schema):
    concert: int
    starts_at: datetime
    location: str


class ManagedShowOut(Schema):
    id: int
    concert_id: int
    starts_at: datetime
    location: str


class ZoneIn(Schema):
    show: int
    name: str
    price: Decimal


class ManagedZoneOut(Schema):
    id: int
    show_id: int
    name: str
    price: Decimal


class SeatIn(Schema):
    zone: int
    number: str


class ManagedSeatOut(Schema):
    id: int
    zone_id: int
    number: str


class PromoIn(Schema):
    code: str
    enabled: bool = False
    start_date: date | None = None
    end_date: date | None = None
    kind: Literal['fixed', 'percent']
    value: Decimal


class ManagedPromoOut(Schema):
    id: int
    organizer_id: int
    code: str
    enabled: bool
    start_date: date | None = None
    end_date: date | None = None
    kind: Literal['fixed', 'percent']
    value: Decimal
    removed: bool


class ReleaseOut(Schema):
    released_seats: int
    order: OrderOut


class SalesReportRow(Schema):
    concert: str
    show: str
    tickets: int
    orders: int


class RevenueReportRow(Schema):
    concert: str
    revenue: Decimal


class TicketStatusReportRow(Schema):
    show: str
    pending: int
    valid: int
    cancelled: int
    total: int


class PerformanceReportRow(Schema):
    show: str
    capacity: int
    sold: int
    reserved: int
    remaining: int
    revenue: Decimal
    sold_percent: Decimal
    status: PublicStatus


class PromoReportRow(Schema):
    code: str
    enabled: bool
    valid: bool
    removed: bool
    uses: int
    discount: Decimal


class ReportsOut(Schema):
    sales: list[SalesReportRow]
    revenue: list[RevenueReportRow]
    ticket_status: list[TicketStatusReportRow]
    performance: list[PerformanceReportRow]
    promos: list[PromoReportRow]
