"""Exercise the forward data migration in isolated, disposable PostgreSQL databases."""
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path
import psycopg
from psycopg import sql
import pytest
from django.conf import settings
ROOT=Path(__file__).resolve().parent.parent

@pytest.mark.parametrize('organizations',[1,2])
def test_legacy_identity_and_order_snapshots_survive_ownership_migration(organizations):
    database='superior_migration_'+uuid.uuid4().hex[:12]
    config=settings.DATABASES['default']
    connect={'dbname':'postgres','user':config['USER'],'password':config['PASSWORD'],'host':config['HOST'],'port':config['PORT']}
    # The subprocess must read PGDATABASE to target the new disposable database.
    env=dict(os.environ,DJANGO_SETTINGS_MODULE='superior.settings',PGDATABASE=database,PGUSER=config['USER'],PGPASSWORD=config['PASSWORD'],PGHOST=config['HOST'],PGPORT=str(config['PORT']))
    with psycopg.connect(**connect,autocommit=True) as maintenance:
        maintenance.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(database)))
        try:
            subprocess.run([sys.executable,'manage.py','migrate','tickets','0001','--noinput'],cwd=ROOT,env=env,check=True,capture_output=True,text=True)
            program=r'''
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE','superior.settings')
import django
django.setup()
from datetime import timedelta
from decimal import Decimal
from django.contrib.auth.hashers import make_password,check_password
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
apps=MigrationExecutor(connection).loader.project_state([('tickets','0001_initial')]).apps
Account,Organizer,Concert,Show,Zone,Seat,Promo,Order,Ticket,Claim=[apps.get_model('tickets',name) for name in ['Account','Organizer','Concert','Show','Zone','Seat','Promo','Order','Ticket','Claim']]
customer=Account.objects.create(role='customer',name='Fan',email='fan@test.tw',email_key='fan@test.tw',phone='0912345678',password_hash=make_password('customer-pass'))
promo=Promo.objects.create(code='Legacy',key='legacy',kind='fixed',value=10,enabled=True)
expected=[]
for n in range(ORGANIZATIONS):
    address=f'owner{n}@test.tw'
    profile=Organizer.objects.create(name=f'Studio{n}',email=address,email_key=address)
    owner=Account.objects.create(role='admin',name='Owner',email=address,email_key=address,password_hash=make_password('owner-pass'))
    concert=Concert.objects.create(name=f'Concert{n}',organizer=profile)
    show=Show.objects.create(concert=concert,starts_at=timezone.now()+timedelta(days=10),location='Venue')
    zone=Zone.objects.create(show=show,name='A',price=100)
    seat=Seat.objects.create(zone=zone,number='01')
    now=timezone.now()
    order=Order.objects.create(customer=customer,show=show,created_at=now,deadline=now+timedelta(minutes=15),name='Fan',email=customer.email,phone=customer.phone,status='paid',paid_at=now,subtotal=100,discount=10,total=90,promo=promo,promo_code='Legacy')
    ticket=Ticket.objects.create(order=order,seat=seat,holder='Real Name',unit_price=100)
    Claim.objects.create(order=order,ticket=ticket,seat=seat)
    expected.append((owner.pk,profile.pk,order.pk,ticket.pk,order.paid_at,owner.password_hash))
call_command('migrate','tickets','0002_organizer_ownership',verbosity=0)
# Upgrade through the current schema before reading with today's ORM models.
call_command('migrate','tickets',verbosity=0)
from tickets.models import Account,Promo,Order,Ticket,Claim
assert not Account.objects.filter(role='admin').exists()
assert Promo.objects.count()==ORGANIZATIONS
for owner_id,profile_id,order_id,ticket_id,paid_at,raw_hash in expected:
    owner=Account.objects.get(pk=owner_id)
    order=Order.objects.get(pk=order_id)
    ticket=Ticket.objects.get(pk=ticket_id)
    assert order.checkout_key is None and order.checkout_fingerprint == ''
    assert owner.role=='organizer' and owner.organizer_id==profile_id
    assert owner.password_hash==raw_hash and check_password('owner-pass',owner.password_hash)
    assert order.show.concert.organizer_id==profile_id and order.promo.organizer_id==profile_id
    assert order.status=='paid' and order.total==90 and order.discount==10 and order.subtotal==100
    assert order.paid_at==paid_at and order.promo_code=='Legacy'
    assert ticket.holder=='Real Name' and ticket.unit_price==100
assert Claim.objects.count()==ORGANIZATIONS
print('migration preserved identities, hashes, order/ticket snapshots and claims')
'''.replace('ORGANIZATIONS',str(organizations))
            result=subprocess.run([sys.executable,'-'],input=program,cwd=ROOT,env=env,check=True,capture_output=True,text=True)
            assert 'migration preserved' in result.stdout
        finally:
            maintenance.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(database)))
