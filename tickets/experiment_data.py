"""Build the initial states used by the local experiment environment."""
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.hashers import make_password
from django.contrib.sessions.models import Session
from django.utils import timezone

from . import models, rules, services


def seed_experiment(scenario, users, shows, seats, password):
    # PROTECT relationships require deleting occupancy and history first.
    for model in (
        models.Claim, models.Ticket, models.Order, models.Promo, models.Seat,
        models.Zone, models.Show, models.Concert, models.Account, models.Organizer,
        Session,
    ):
        model.objects.all().delete()

    password_hash = make_password(rules.password(password))
    customers = models.Account.objects.bulk_create([
        models.Account(
            role="customer",
            name=f"Test Customer {number}",
            email=rules.email(f"customer{number}@experiment.invalid"),
            email_key=f"customer{number}@experiment.invalid",
            phone=rules.phone(f"090{number:012d}"),
            password_hash=password_hash,
        )
        for number in range(1, users + 1)
    ], batch_size=1000)
    organizer = models.Organizer.objects.create(name="Experiment Organizer")
    concert = models.Concert.objects.create(name=f"Experiment {scenario}", organizer=organizer)
    first_start = timezone.now().replace(hour=11, minute=30, second=0, microsecond=0)
    first_start += timedelta(days=30)
    show_records = []
    initial_orders = []
    for index in range(shows):
        show = models.Show.objects.create(
            concert=concert,
            starts_at=first_start + timedelta(minutes=index),
            location="Experiment Venue",
        )
        zone = models.Zone.objects.create(show=show, name="A", price=Decimal("1000.00"))
        show_seats = models.Seat.objects.bulk_create([
            models.Seat(zone=zone, number=f"A{number}")
            for number in range(1, seats + 1)
        ], batch_size=1000)
        reserved = set()
        if scenario == "limit-held":
            buyer = customers[0]
            selected = [seat.pk for seat in show_seats[:2]]
            order = services.create_order(
                buyer, show.pk, selected, [buyer.name] * len(selected),
                {"name": buyer.name, "email": buyer.email, "phone": buyer.phone},
            )
            order = services.pay(buyer, order.pk)
            reserved.update(selected)
            initial_orders.append({
                "id": str(order.pk), "customer_id": buyer.pk, "show_id": show.pk,
                "seat_ids": selected, "status": order.status,
                "payment_state": order.payment_state,
            })
        show_records.append({
            "id": show.pk, "starts_at": show.starts_at.isoformat(), "status": "available",
            "seats": [
                {"id": seat.pk, "name": seat.number, "status": "sold" if seat.pk in reserved else "available"}
                for seat in show_seats
            ],
        })
    return {
        "concert_id": concert.pk,
        "shows": show_records,
        "initial_orders": initial_orders,
        "customers": [
            {"id": user.pk, "name": user.name, "email": user.email, "phone": user.phone}
            for user in customers
        ],
    }
