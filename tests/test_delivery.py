"""DR-001/002/003/004; RR-01b,02b: reproducible initial delivery."""
from io import StringIO
import pytest
from django.core.management import call_command
from django.contrib.auth.hashers import check_password
from tickets.models import Account, Concert, Order
from tickets import services as s
pytestmark=pytest.mark.django_db

def test_seed_has_real_dynamic_states_and_is_idempotent():
    call_command('seed_demo',stdout=StringIO())
    catalog=s.catalog()
    assert len(catalog)>=3
    assert {c.public_status for c in catalog}=={'available','sold_out','ended'}
    assert all(len(c.public_shows)>=2 for c in catalog)
    assert all(len({show.starts_at.date() for show in c.public_shows})>=2 for c in catalog)
    admin=Account.objects.get(role='organizer',email_key='organizer@superior.local')
    assert check_password('OrganizerLive2026!',admin.password_hash)
    assert Account.objects.filter(role='customer',email_key='fan@superior.local').exists()
    assert Order.objects.filter(status='paid').exists()
    counts=(Account.objects.count(),Concert.objects.count(),Order.objects.count())
    call_command('seed_demo',stdout=StringIO())
    assert counts==(Account.objects.count(),Concert.objects.count(),Order.objects.count())
