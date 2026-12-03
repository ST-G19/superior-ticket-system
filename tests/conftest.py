# Playwright's synchronous API keeps an event loop idle in the test thread.
# ORM test calls remain sequential; live_server requests use separate threads.
# This override is confined to the pytest process, never application settings.
import os
os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')
from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace
import pytest
from django.contrib.auth.hashers import make_password
from django.utils import timezone
from tickets.models import Account, Organizer, Concert, Show, Zone, Seat

@pytest.fixture(autouse=True)
def fast_hashers(settings):
    settings.PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']

@pytest.fixture
def world(db):
    organizer = Organizer.objects.create(name='Live Studio',email='live@example.tw',email_key='live@example.tw')
    def account(n, role='customer'):
        return Account.objects.create(role=role,name=f'Person {n}',email=f'{n}@example.tw',email_key=f'{n}@example.tw',phone=f'09123456{n:02}' if role=='customer' else None,password_hash=make_password('password1'),organizer=organizer if role=='organizer' else None)
    owner, customer, other = account(1,'organizer'), account(2), account(3)
    concert = Concert.objects.create(name='Night Signal',description='A live experience.',organizer=organizer)
    show = Show.objects.create(concert=concert,starts_at=timezone.now()+timedelta(days=5),location='Taipei Arena')
    zone = Zone.objects.create(show=show,name='A',price=Decimal('100.00'))
    seats = [Seat.objects.create(zone=zone,number=f'A{i:02}') for i in range(1,7)]
    return SimpleNamespace(owner=owner,customer=customer,other=other,organizer=organizer,concert=concert,show=show,zone=zone,seats=seats,contact={'name':'Order Contact','email':'order@example.tw','phone':'0912345678'})
