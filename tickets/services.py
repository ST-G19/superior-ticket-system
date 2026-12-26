"""All application mutations pass through these transactional business operations.

A PostgreSQL transaction advisory lock serializes the small teaching system's
writes and coherent read snapshots. A savepoint isolates rejected operations
from independent expiry cleanup. Never hold this lock across user interaction.
"""
import hashlib
import json
from django.conf import settings
from django.utils.translation import gettext as _
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
from django.contrib.auth.hashers import make_password, check_password
from django.core.exceptions import ValidationError, ObjectDoesNotExist
from django.db import connection, transaction, IntegrityError
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.utils import timezone
from .models import Account, Organizer, Concert, Show, Zone, Seat, Promo, Order, Ticket, Claim
from .rules import RuleError, text, email, phone, password, money, discount, totals, promo_key, contact

clock = timezone.now
TRANSACTION_LOCK = 73140211
MODELS = {'organizer':Organizer,'concert':Concert,'show':Show,'zone':Zone,'seat':Seat,'promo':Promo}

def _expire(now):
    expired = Order.objects.filter(status='pending').filter(Q(deadline__lte=now) | Q(show__starts_at__lte=now))
    ids=list(expired.values_list('pk',flat=True))
    Claim.objects.filter(order_id__in=ids).delete()
    expired.update(status='cancelled',cancelled_at=now,cancellation_reason='expired')

def serialized(fn=None, *, read_only=False):
    if fn is None:
        return lambda wrapped: serialized(wrapped, read_only=read_only)
    @wraps(fn)
    def run(*args, **kwargs):
        failure=None
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute('SELECT pg_advisory_xact_lock(%s)',[TRANSACTION_LOCK])
            now=clock()  # sample time after acquiring the lock
            if not read_only:
                _expire(now)
            try:
                with transaction.atomic():
                    result=fn(*args,_now=now,**kwargs)
            except (RuleError,ValidationError,IntegrityError,ProtectedError) as exc:
                if isinstance(exc,RuleError): failure=exc
                elif isinstance(exc,ValidationError): failure=RuleError(_validation_message(exc))
                else: failure=RuleError(_('This change conflicts with existing records or protected transaction history.'))
        if failure: raise failure
        return result
    return run


@serialized
def expire_orders(*, _now):
    """The write wrapper commits due cancellations for the background worker."""
    return _now


def active_claims(now):
    return Claim.objects.filter(Q(order__status='paid') |
        Q(order__status='pending', order__deadline__gt=now, order__show__starts_at__gt=now))


def effective_order(order, now):
    """A read projection; never saves or releases a claim during GET."""
    if order.status == 'pending' and (order.deadline <= now or order.show.starts_at <= now):
        order.status = 'cancelled'
        order.cancelled_at = min(order.deadline, order.show.starts_at)
        order.cancellation_reason = 'expired'
    return order


def _validation_message(error):
    """Show translated field labels rather than ORM or constraint identifiers."""
    labels={'email_key':_('Email'),'email':_('Email'),'phone':_('Phone'),
            'key':_('Promo code'),'role':_('Role'),'organizer':_('Organizer'),'concert':_('Concert'),
            'starts_at':_('Show start · Asia/Taipei'),'show':_('Show'),
            'zone':_('Zone'),'number':_('Seat number'),'name':_('Name')}
    if not hasattr(error,'error_dict'): return '; '.join(error.messages)
    result=[]
    for field,errors in error.error_dict.items():
        for item in errors:
            if item.code in ['unique','unique_together']:
                fields=(item.params or {}).get('unique_check',(field,))
                names=', '.join(labels.get(key,_(key)) for key in fields)
                result.append(_('%(fields)s is already in use.') % {'fields':names})
            elif item.code is None and 'customer_phone' in str(item.message):
                result.append(_('%(fields)s is already in use.') % {'fields':_('Phone')})
            elif item.code is None:
                result.append(_('These values conflict with existing records or references.'))
            else: result.extend(item.messages)
    return '; '.join(result)

def require(actor,role=None):
    actual=Account.objects.select_related('organizer').filter(pk=getattr(actor,'pk',None)).first()
    if not actual or actual.role not in ['customer','organizer'] or (role and actual.role!=role) or (actual.role=='organizer' and not actual.organizer_id):
        raise RuleError(_('You are not authorized for this operation.'))
    return actual

OWNER_PATHS={'organizer':'pk','concert':'organizer_id','show':'concert__organizer_id',
             'zone':'show__concert__organizer_id','seat':'zone__show__concert__organizer_id','promo':'organizer_id'}

def records(actor,kind):
    actor=require(actor,'organizer')
    if kind not in MODELS: raise RuleError(_('Unknown management group.'))
    return MODELS[kind].objects.filter(**{OWNER_PATHS[kind]:actor.organizer_id})

def get_owned(actor,kind,pk):
    try: return records(actor,kind).get(pk=pk)
    except (ObjectDoesNotExist,ValueError,TypeError,ValidationError):
        raise RuleError(_('This record is unavailable to your organization.'))

def get(model,pk):
    try: return model.objects.get(pk=pk)
    except (ObjectDoesNotExist,ValueError,TypeError,ValidationError):
        raise RuleError(_('%(record)s was not found.') % {'record':_(model.__name__)})

def save(obj):
    obj.full_clean()
    obj.save()
    return obj

@serialized
def register(data,role='customer',actor=None,*,_now):
    if role not in ['customer','organizer']: raise RuleError(_('Unknown role.'))
    name=text(data.get('name'),'Name',100)
    address=email(data.get('email'))
    raw=password(data.get('password'))
    profile=None
    telephone=None
    if role=='customer': telephone=phone(data.get('phone'))
    else:
        profile=Organizer(name=text(data.get('organization_name'),'Organizer name',100))
        _profile_values(profile,{'name':profile.name,'email':data.get('contact_email'),'phone':data.get('contact_phone')})
        save(profile)
    return save(Account(role=role,organizer=profile,name=name,email=address,email_key=address.lower(),phone=telephone,password_hash=make_password(raw)))

def _profile_values(obj,data):
    obj.name=text(data.get('name'),'Organizer name',100)
    obj.email=email(data['email']) if str(data.get('email') or '').strip() else ''
    obj.phone=phone(data['phone']) if str(data.get('phone') or '').strip() else None
    obj.email_key=obj.email.lower() or None
    if not obj.email and not obj.phone: raise RuleError(_('Provide at least one valid email or phone.'))

@serialized
def update_profile(actor,data,*,_now):
    actor=require(actor,'customer'); actor=get(Account,actor.pk)
    for k,v in contact(data).items(): setattr(actor,k,v)
    actor.email_key=actor.email.lower()
    return save(actor)

@serialized
def change_password(actor,old,new,confirm,*,_now):
    actor=require(actor); actor=get(Account,actor.pk)
    if not check_password(old,actor.password_hash): raise RuleError(_('Original password is incorrect.'))
    password(new)
    if new!=confirm: raise RuleError(_('New password confirmation does not match.'))
    if check_password(new,actor.password_hash): raise RuleError(_('New password must differ from the original.'))
    actor.password_hash=make_password(new); actor.save(update_fields=['password_hash'])
    return actor

def _date(value):
    if value in [None,'']: return None
    if isinstance(value,date) and not isinstance(value,datetime): return value
    try: return date.fromisoformat(str(value))
    except ValueError: raise RuleError(_('Enter a valid date.'))

def _start(value):
    try:
        dt=value if isinstance(value,datetime) else datetime.fromisoformat(str(value))
        return timezone.make_aware(dt) if timezone.is_naive(dt) else dt
    except (TypeError,ValueError): raise RuleError(_('Enter a valid show date and start time.'))

@serialized
def manage(actor,kind,data,pk=None,*,_now):
    actor=require(actor,'organizer')
    if kind not in MODELS: raise RuleError(_('Unknown management group.'))
    obj=get_owned(actor,kind,pk) if pk else MODELS[kind]()
    existing=bool(pk)
    if kind=='organizer':
        if not existing: raise RuleError(_('Organizer profiles are created during registration.'))
        _profile_values(obj,data)
    elif kind=='concert':
        if data.get('organizer') not in [None,'',actor.organizer_id,str(actor.organizer_id)]:
            raise RuleError(_('Concert ownership cannot be transferred.'))
        name=text(data.get('name'),'Concert name',150)
        if existing and obj.name!=name and Order.objects.filter(show__concert=obj).exists():
            raise RuleError(_('Concert name is protected by order history.'))
        obj.name=name; obj.description=str(data.get('description') or '').strip()
        obj.organizer=actor.organizer
    elif kind=='show':
        concert=get_owned(actor,'concert',data.get('concert')); starts=_start(data.get('starts_at')); location=text(data.get('location'),'Location',150)
        if existing and obj.orders.exists() and (obj.concert_id!=concert.pk or obj.starts_at!=starts or obj.location!=location):
            raise RuleError(_('Show date, location and concert are protected by order history.'))
        obj.concert=concert; obj.starts_at=starts; obj.location=location
    elif kind=='zone':
        show=get_owned(actor,'show',data.get('show')); name=text(data.get('name'),'Zone name',50)
        if existing and Ticket.objects.filter(seat__zone=obj).exists() and (obj.name!=name or obj.show_id!=show.pk):
            raise RuleError(_('Zone identity is protected by ticket history.'))
        obj.show=show; obj.name=name; obj.price=money(data.get('price'))
    elif kind=='seat':
        zone=get_owned(actor,'zone',data.get('zone')); number=text(data.get('number'),'Seat number',50)
        if existing and obj.tickets.exists() and (obj.zone_id!=zone.pk or obj.number!=number):
            raise RuleError(_('Seat identity is protected by ticket history.'))
        obj.zone=zone; obj.number=number
    else:
        if data.get('organizer') not in [None,'',actor.organizer_id,str(actor.organizer_id)]: raise RuleError(_('Promo ownership cannot be transferred.'))
        obj.organizer=actor.organizer
        if existing and obj.removed: raise RuleError(_('A removed promo cannot be edited or restored.'))
        code=text(data.get('code'),'Promo code',50); key=promo_key(code)
        if existing and obj.code!=code: raise RuleError(_('The original promo code cannot be renamed.'))
        obj.code=code; obj.key=key; obj.enabled=data.get('enabled',False) in [True,'true','on','1']
        obj.start_date=_date(data.get('start_date')); obj.end_date=_date(data.get('end_date'))
        if obj.start_date and obj.end_date and obj.start_date>obj.end_date: raise RuleError(_('Start date must not follow end date.'))
        if data.get('fixed') not in [None,''] and data.get('percent') not in [None,'']: raise RuleError(_('Choose only one discount type.'))
        obj.kind=data.get('kind'); obj.value=discount(obj.kind,data.get('value'))
    return save(obj)

@serialized
def remove(actor,kind,pk,*,_now):
    actor=require(actor,'organizer')
    if kind not in MODELS: raise RuleError(_('Unknown management group.'))
    obj=get_owned(actor,kind,pk)
    if kind=='concert' and Order.objects.filter(show__concert=obj).exists(): raise RuleError(_('Concert has order history.'))
    if kind=='show' and obj.orders.exists(): raise RuleError(_('Show has order history.'))
    if kind=='zone' and (obj.seats.exists() or Ticket.objects.filter(seat__zone=obj).exists()): raise RuleError(_('Zone has seat references or ticket history.'))
    if kind=='seat' and (obj.tickets.exists() or Claim.objects.filter(seat=obj).exists()): raise RuleError(_('Seat has ticket history or an active reservation.'))
    if kind=='organizer': raise RuleError(_('Organizer profiles belong to accounts and cannot be deleted.'))
    if kind=='promo':
        if obj.removed: raise RuleError(_('Promo has already been removed.'))
        obj.removed=True; obj.save(update_fields=['removed'])
    else: obj.delete()


def _promo(code,now,organizer_id):
    code=str(code or '').strip()
    if not code: return None
    key=promo_key(code)
    p=Promo.objects.filter(key=key,organizer_id=organizer_id).first()
    today=timezone.localtime(now).date()
    if not p or p.removed: raise RuleError(_('Promo code does not exist or has been removed.'))
    if not p.enabled: raise RuleError(_('Promo code is disabled.'))
    if (p.start_date and today<p.start_date) or (p.end_date and today>p.end_date): raise RuleError(_('Promo code is outside its valid dates.'))
    return p

@serialized(read_only=True)
def quote(actor,show_id,seat_ids,code='',*,_now):
    actor=require(actor,'customer')
    show=get(Show,show_id)
    seats=_selections(show,seat_ids,_now)
    p=_promo(code,_now,show.concert.organizer_id)
    return totals([seat.zone.price for seat in seats],p.kind if p else None,p.value if p else None)

def _selections(show,seat_ids,now):
    if now>=show.starts_at: raise RuleError(_('This show has started. Ticket sales have ended.'))
    try: ids=[int(x) for x in seat_ids]
    except (ValueError,TypeError): raise RuleError(_('Invalid seat selection.'))
    if not 1<=len(ids)<=2: raise RuleError(_('Choose one or two seats for a single show.'))
    if len(set(ids))!=len(ids): raise RuleError(_('Duplicate seats are not allowed.'))
    seats=list(Seat.objects.filter(pk__in=ids,zone__show=show).select_related('zone'))
    if len(seats)!=len(ids): raise RuleError(_('All seats must belong to this show.'))
    if active_claims(now).filter(seat_id__in=ids).exists(): raise RuleError(_('A selected seat is reserved or sold. Please choose again.'))
    return sorted(seats,key=lambda seat:ids.index(seat.pk))

class CheckoutConflict(RuleError):
    """An existing checkout key was reused for another purchase."""


@serialized(read_only=True)
def checkout_status(actor, key, *, _now):
    actor = require(actor, 'customer')
    order = Order.objects.filter(customer=actor, checkout_key=key).first()
    return effective_order(order, _now) if order else None


@serialized
def create_order(actor,show_id,seat_ids,holders,contact_data,promo_code='',*,checkout_key=None,_now):
    actor = require(actor, 'customer')
    fingerprint = ''
    if checkout_key is not None:
        # Look up the original intent under the same transaction lock as seat validation.
        payload = [show_id, seat_ids, holders, contact_data, promo_code]
        fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        existing = Order.objects.filter(customer=actor, checkout_key=checkout_key).first()
        if existing:
            if existing.checkout_fingerprint != fingerprint:
                raise CheckoutConflict('This checkout key was already used for a different purchase.')
            existing.checkout_replayed = True
            return existing
    show=get(Show,show_id)
    values=contact(contact_data)
    seats=_selections(show,seat_ids,_now)
    if not isinstance(holders,list) or len(holders)!=len(seats): raise RuleError(_('Provide one real name for every ticket.'))
    names=[text(name,'Ticket holder real name',100) for name in holders]
    used=Claim.objects.filter(order__customer=actor,order__show=show,order__status__in=['pending','paid']).count()
    if used+len(seats)>2: raise RuleError(_('Each customer may hold at most two tickets per show.'))
    promo=_promo(promo_code,_now,show.concert.organizer_id)
    subtotal,reduction,total=totals([seat.zone.price for seat in seats],promo.kind if promo else None,promo.value if promo else None)
    order=Order.objects.create(customer=actor,show=show,checkout_key=checkout_key,
                               checkout_fingerprint=fingerprint,created_at=_now,deadline=min(_now+timedelta(minutes=15),show.starts_at),subtotal=subtotal,discount=reduction,total=total,promo=promo,promo_code=promo.code if promo else '',**values)
    for seat,holder in zip(seats,names):
        ticket=Ticket.objects.create(order=order,seat=seat,holder=holder,unit_price=seat.zone.price)
        Claim.objects.create(seat=seat,order=order,ticket=ticket)
    return order

def _order(actor,order_id,customer_only=False):
    actor=require(actor,'customer' if customer_only else None)
    order=get(Order,order_id)
    if actor.role=='organizer' and order.show.concert.organizer_id!=actor.organizer_id: raise RuleError(_('This order is unavailable to your organization.'))
    if actor.role!='organizer' and order.customer_id!=actor.pk: raise RuleError(_('This order does not belong to you.'))
    return order

@serialized(read_only=True)
def get_order(actor,order_id,*,_now):
    return effective_order(_order(actor,order_id), _now)

@serialized(read_only=True)
def list_orders(actor,period=None,*,_now):
    actor=require(actor)
    query=Order.objects.select_related('customer','show__concert').prefetch_related('tickets__seat__zone')
    if actor.role=='customer': query=query.filter(customer=actor)
    else: query=query.filter(show__concert__organizer_id=actor.organizer_id)
    if period=='upcoming': query=query.filter(show__starts_at__gt=_now)
    elif period=='past': query=query.filter(show__starts_at__lte=_now)
    return [effective_order(order, _now) for order in query]

@serialized
def pay(actor,order_id,success=True,*,_now):
    order=_order(actor,order_id,True)
    if order.status=='paid': return order
    if order.status!='pending': raise RuleError(_('Cancelled or expired orders cannot be paid.'))
    if _now>=order.deadline or _now>=order.show.starts_at: raise RuleError(_('Payment deadline has passed.'))
    ticket_ids=set(order.tickets.values_list('pk',flat=True))
    if set(order.claims.values_list('ticket_id',flat=True))!=ticket_ids or not ticket_ids:
        raise RuleError(_('The order no longer holds all reserved seats.'))
    if success:
        order.status='paid'; order.paid_at=_now; order.save(update_fields=['status','paid_at'])
    return order

@serialized
def edit_order(actor,order_id,data,holders=None,*,_now):
    order=_order(actor,order_id,True)
    if set(data)-{'name','email','phone'}: raise RuleError(_('Only order contact details may be changed.'))
    if order.status not in ['pending','paid'] or _now>=order.show.starts_at: raise RuleError(_('This order can no longer be edited.'))
    values=contact(data)
    tickets=list(order.tickets.order_by('id'))
    if holders is not None:
        if order.paid_at or order.status!='pending': raise RuleError(_('Ticket holder real names are permanently locked after payment.'))
        if len(holders)!=len(tickets): raise RuleError(_('Provide one real name per ticket.'))
        names=[text(n,'Ticket holder real name',100) for n in holders]
        for t,n in zip(tickets,names): t.holder=n; t.save(update_fields=['holder'])
    for k,v in values.items(): setattr(order,k,v)
    order.save(update_fields=list(values))
    return order

def _cancel(order,now,reason):
    order.status='cancelled'; order.cancelled_at=now; order.cancellation_reason=reason
    if order.paid_at:
        order.refunded_at=now; order.refund_amount=order.total
    order.save()
    order.claims.all().delete()
    return order

@serialized
def cancel(actor,order_id,confirmed=False,*,_now):
    actor=require(actor)
    order=_order(actor,order_id)
    if not confirmed: raise RuleError(_('Confirm the order identifier and cancellation consequences first.'))
    if order.status=='cancelled': return order
    if actor.role=='organizer':
        if order.status!='pending': raise RuleError(_('Organizers cannot cancel paid orders.'))
    elif _now>=order.show.starts_at: raise RuleError(_('Customers cannot cancel after the show starts.'))
    return _cancel(order,_now,'organizer' if actor.role=='organizer' else 'customer')

@serialized
def release(actor,order_id,confirmed=False,*,_now):
    actor=require(actor,'organizer'); order=_order(actor,order_id)
    if order.status=='paid': raise RuleError(_('Valid paid seats cannot be released by an organizer.'))
    count=order.claims.count()
    if order.status=='pending':
        if not confirmed: raise RuleError(_('Releasing a pending order cancels it. Confirmation is required.'))
        _cancel(order,_now,'organizer')
    else: order.claims.all().delete()
    return count


def _show_status(show,now):
    seats=Seat.objects.filter(zone__show=show)
    if not seats.exists(): return None
    if now>=show.starts_at: return 'ended'
    return 'available' if seats.exclude(pk__in=active_claims(now).values('seat_id')).exists() else 'sold_out'

@serialized(read_only=True)
def catalog(*,_now):
    result=[]
    for concert in Concert.objects.select_related('organizer').order_by('id'):
        shows=[]
        for show in concert.shows.order_by('starts_at'):
            show.public_status=_show_status(show,_now)
            if show.public_status: shows.append(show)
        if not shows: continue
        concert.public_shows=shows
        statuses={show.public_status for show in shows}
        concert.public_status=next(status for status in ['available','sold_out','ended'] if status in statuses)
        result.append(concert)
    return result

@serialized(read_only=True)
def show_details(show_id,*,_now):
    show=get(Show,show_id); show.public_status=_show_status(show,_now)
    if not show.public_status: raise RuleError(_('This show is not yet publicly configured.'))
    states = None
    if settings.BATCH_SEAT_LOOKUP:
        states = dict(active_claims(_now).filter(seat__zone__show=show)
                      .values_list('seat_id', 'order__status'))
    rows=[]
    for zone in show.zones.order_by('id'):
        seats=list(zone.seats.order_by('number'))
        for seat in seats:
            if states is None:
                claim = active_claims(_now).filter(seat=seat).select_related('order').first()
                state = claim.order.status if claim else None
            else:
                state = states.get(seat.pk)
            seat.public_status = {'pending': 'reserved', 'paid': 'sold'}.get(state, 'available')
        rows.append((zone,seats))
    show.seat_rows=rows
    return show

@serialized(read_only=True)
def reports(actor,*,_now):
    actor=require(actor,'organizer')
    r={'sales':[],'revenue':[],'ticket_status':[],'performance':[],'promos':[]}
    for concert in Concert.objects.filter(organizer_id=actor.organizer_id).order_by('id'):
        concert_orders=Order.objects.filter(show__concert=concert,status='paid')
        r['sales'].append({'concert':concert.name,'show':'All shows','tickets':Ticket.objects.filter(order__in=concert_orders).count(),'orders':concert_orders.count()})
        r['revenue'].append({'concert':concert.name,'revenue':sum((o.total for o in concert_orders),Decimal('0.00'))})
        for show in concert.shows.order_by('starts_at'):
            orders=Order.objects.filter(show=show); paid=orders.filter(status='paid')
            tickets=Ticket.objects.filter(order__show=show)
            sold=tickets.filter(order__status='paid').count()
            reserved=active_claims(_now).filter(order__show=show,order__status='pending').count()
            r['sales'].append({'concert':concert.name,'show':str(show),'tickets':sold,'orders':paid.count()})
            pending=tickets.filter(order__status='pending', order__deadline__gt=_now, order__show__starts_at__gt=_now).count()
            r['ticket_status'].append({'show':str(show),'pending':pending,'valid':sold,'cancelled':tickets.count()-sold-pending,'total':tickets.count()})
            capacity=Seat.objects.filter(zone__show=show).count()
            if capacity:
                occupied=active_claims(_now).filter(seat__zone__show=show).count()
                r['performance'].append({'show':str(show),'capacity':capacity,'sold':sold,'reserved':reserved,'remaining':capacity-occupied,'revenue':sum((o.total for o in paid),Decimal('0.00')),'sold_percent':(Decimal(sold)/capacity*100).quantize(Decimal('.01'),rounding=ROUND_HALF_UP),'status':_show_status(show,_now)})
    today=timezone.localtime(_now).date()
    for promo in Promo.objects.filter(organizer_id=actor.organizer_id).order_by('id'):
        orders=Order.objects.filter(promo=promo,status='paid')
        valid=not promo.removed and promo.enabled and (not promo.start_date or today>=promo.start_date) and (not promo.end_date or today<=promo.end_date)
        r['promos'].append({'code':promo.code,'enabled':promo.enabled,'valid':valid,'removed':promo.removed,'uses':orders.count(),'discount':sum((o.discount for o in orders),Decimal('0.00'))})
    return r
