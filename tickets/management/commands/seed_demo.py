"""Create actual paid occupancy; never seed a static public status."""
import os
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.contrib.auth.hashers import make_password
from django.db import transaction
from django.utils import timezone
from tickets import services as s
from tickets.models import Account, Concert

class Command(BaseCommand):
    help='Create idempotent local demonstration accounts and three dynamically classified concerts.'
    @transaction.atomic
    def handle(self,*args,**options):
        with s.connection.cursor() as cursor: cursor.execute('SELECT pg_advisory_xact_lock(%s)',[s.TRANSACTION_LOCK])
        owner=Account.objects.filter(role='organizer',email_key__in=['organizer@superior.local','admin@superior.local']).order_by('pk').first()
        if owner is None:
            owner=s.register({'name':'Superior Organizer','email':'organizer@superior.local','password':os.environ.get('DEMO_ORGANIZER_PASSWORD','OrganizerLive2026!'),'organization_name':'Superior Live Productions','contact_email':'hello@superior.live','contact_phone':'+886223456789'},role='organizer')
        fan,_=Account.objects.get_or_create(role='customer',email_key='fan@superior.local',defaults={'name':'Alex Lin','email':'fan@superior.local','phone':'0911000000','password_hash':make_password(os.environ.get('DEMO_CUSTOMER_PASSWORD','LiveMusic2026!'))})
        if Concert.objects.exists():
            self.stdout.write('Existing concerts retained. Demonstration accounts are available; no data was reset.')
            return
        organizer=owner.organizer
        midnight=timezone.localtime().replace(hour=19,minute=30,second=0,microsecond=0)
        lineup=[('Midnight Frequency',14,'Taipei Music Center','An electric night of synths, soaring vocals and the songs you know by heart. Find your frequency in the heart of Taipei.'),('Echo City',28,'Kaohsiung Music Center','A city in chorus. A generation of anthems. The sold-out live experience that brings us all together.'),('After Hours',-28,'Legacy Taipei','Intimate sounds, wide-open hearts. A night that lives on long after the final encore.')]
        buyers=[fan]
        for i in range(1,8):
            buyers.append(s.register({'name':f'Demo Fan {i}','email':f'fan{i}@superior.local','phone':f'09110000{i:02}','password':os.environ.get('DEMO_CUSTOMER_PASSWORD','LiveMusic2026!')}))
        for index,(name,offset,venue,description) in enumerate(lineup):
            concert=s.manage(owner,'concert',{'name':name,'description':description,'organizer':organizer.pk})
            for day in range(2):
                show=s.manage(owner,'show',{'concert':concert.pk,'starts_at':midnight+timedelta(days=offset+day),'location':venue})
                seats=[]
                for label,price in [('A / Floor','2400.00'),('B / Balcony','1800.00')]:
                    zone=s.manage(owner,'zone',{'show':show.pk,'name':label,'price':price})
                    for number in range(1,9): seats.append(s.manage(owner,'seat',{'zone':zone.pk,'number':f'{number:02}'}))
                if index==1:
                    for n,buyer in enumerate(buyers):
                        selected=seats[n*2:n*2+2]
                        order=s.create_order(buyer,show.pk,[x.pk for x in selected],[buyer.name,'Jamie Chen'],{'name':buyer.name,'email':buyer.email,'phone':buyer.phone})
                        s.pay(buyer,order.pk)
                elif index==0 and day==0:
                    order=s.create_order(fan,show.pk,[seats[0].pk],['Alex Lin'],{'name':fan.name,'email':fan.email,'phone':fan.phone})
                    s.pay(fan,order.pk)
        s.manage(owner,'promo',{'code':'LIVE10','enabled':True,'kind':'percent','value':'10'})
        s.manage(owner,'promo',{'code':'FIRST200','enabled':True,'kind':'fixed','value':'200'})
        self.stdout.write(self.style.SUCCESS('Demo created: available, sold_out and ended; two dates per concert; real paid seat occupancy.'))
        self.stdout.write(f'Organizer: {owner.email}; customer: fan@superior.local. Existing passwords are preserved; defaults are documented in README.md.')
