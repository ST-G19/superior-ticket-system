import uuid
from django.db import models
from django.db.models import Q

class Account(models.Model):
    role = models.CharField(max_length=10, choices=[('customer','Customer'),('organizer','Organizer')])
    organizer = models.ForeignKey('Organizer',on_delete=models.PROTECT,null=True,blank=True,related_name='accounts')
    name = models.CharField(max_length=100)
    email = models.CharField(max_length=100)
    email_key = models.CharField(max_length=100)
    phone = models.CharField(max_length=16, null=True, blank=True)
    password_hash = models.CharField(max_length=255)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['role','email_key'], name='account_role_email'), models.UniqueConstraint(fields=['phone'], condition=Q(role='customer'), name='customer_phone'), models.CheckConstraint(condition=Q(role='customer',organizer__isnull=True) | Q(role='organizer',organizer__isnull=False),name='account_role_organization')]
    def __str__(self): return f'{self.name} ({self.role})'

class Organizer(models.Model):
    name = models.CharField(max_length=100)
    email = models.CharField(max_length=100, blank=True)
    email_key = models.CharField(max_length=100, unique=True, null=True, blank=True)
    phone = models.CharField(max_length=16, unique=True, null=True, blank=True)
    def __str__(self): return self.name

class Concert(models.Model):
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    organizer = models.ForeignKey(Organizer, on_delete=models.PROTECT, related_name='concerts')
    def __str__(self): return self.name

class Show(models.Model):
    concert = models.ForeignKey(Concert, on_delete=models.CASCADE, related_name='shows')
    starts_at = models.DateTimeField()
    location = models.CharField(max_length=150)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['concert','starts_at'], name='concert_show_start')]
    def __str__(self):
        from django.utils import timezone
        return f'{self.concert.name} · {timezone.localtime(self.starts_at):%Y/%m/%d %H:%M}'

class Zone(models.Model):
    show = models.ForeignKey(Show, on_delete=models.CASCADE, related_name='zones')
    name = models.CharField(max_length=50)
    price = models.DecimalField(max_digits=18, decimal_places=2)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['show','name'], name='show_zone_name'), models.CheckConstraint(condition=Q(price__gte=0), name='price_nonnegative')]
    def __str__(self): return f'{self.show} / {self.name} / NT$ {self.price}'

class Seat(models.Model):
    zone = models.ForeignKey(Zone, on_delete=models.CASCADE, related_name='seats')
    number = models.CharField(max_length=50)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['zone','number'], name='zone_seat_number')]
    def __str__(self): return f'{self.zone.name} {self.number}'

class Promo(models.Model):
    organizer = models.ForeignKey(Organizer,on_delete=models.PROTECT,related_name='promos')
    code = models.CharField(max_length=50)
    key = models.CharField(max_length=50)
    enabled = models.BooleanField(default=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    kind = models.CharField(max_length=10, choices=[('fixed','Fixed TWD'),('percent','Percentage off')])
    value = models.DecimalField(max_digits=18, decimal_places=2)
    removed = models.BooleanField(default=False)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['organizer','key'],name='organizer_promo_key')]
    def __str__(self): return self.code

class Order(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(Account, on_delete=models.PROTECT, related_name='orders')
    show = models.ForeignKey(Show, on_delete=models.PROTECT, related_name='orders')
    checkout_key = models.UUIDField(null=True, blank=True, editable=False)
    checkout_fingerprint = models.CharField(max_length=64, blank=True, default='', editable=False)
    created_at = models.DateTimeField()
    deadline = models.DateTimeField()
    name = models.CharField(max_length=100)
    email = models.CharField(max_length=100)
    phone = models.CharField(max_length=16)
    status = models.CharField(max_length=12, default='pending', choices=[('pending','Pending payment'),('paid','Paid'),('cancelled','Cancelled')])
    subtotal = models.DecimalField(max_digits=20, decimal_places=2)
    discount = models.DecimalField(max_digits=20, decimal_places=2)
    total = models.DecimalField(max_digits=20, decimal_places=2)
    promo = models.ForeignKey(Promo, on_delete=models.PROTECT, null=True, blank=True)
    promo_code = models.CharField(max_length=50, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.CharField(max_length=20, blank=True)
    refunded_at = models.DateTimeField(null=True, blank=True)
    refund_amount = models.DecimalField(max_digits=20, decimal_places=2, null=True, blank=True)
    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.CheckConstraint(condition=Q(total__gte=0, subtotal__gte=0, discount__gte=0), name='order_nonnegative'),
            models.UniqueConstraint(fields=['customer', 'checkout_key'], name='unique_customer_checkout_key'),
        ]
    @property
    def payment_state(self):
        return 'refunded' if self.refunded_at else ('paid' if self.paid_at else 'unpaid')
    @property
    def upcoming(self):
        from django.utils import timezone
        return timezone.now() < self.show.starts_at
    def __str__(self): return str(self.id)

class Ticket(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='tickets')
    seat = models.ForeignKey(Seat, on_delete=models.PROTECT, related_name='tickets')
    holder = models.CharField(max_length=100)
    unit_price = models.DecimalField(max_digits=18, decimal_places=2)
    class Meta:
        constraints = [models.UniqueConstraint(fields=['order','seat'], name='order_distinct_seat')]
    @property
    def state(self): return {'pending':'not yet effective','paid':'valid','cancelled':'cancelled'}[self.order.status]

class Claim(models.Model):
    seat = models.OneToOneField(Seat, on_delete=models.PROTECT, related_name='claim')
    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name='claims')
    ticket = models.OneToOneField(Ticket, on_delete=models.PROTECT, related_name='claim')
