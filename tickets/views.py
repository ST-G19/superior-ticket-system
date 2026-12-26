from django.utils.translation import gettext as _
import secrets
from uuid import UUID, uuid4
from functools import wraps
from urllib.parse import urlencode
from django.contrib import messages
from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.forms.models import model_to_dict
from django.http import HttpResponse, HttpResponseForbidden, HttpResponseNotFound
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from . import services as s
from .templatetags.ticket_i18n import kind_label, ui
from .models import Account, Seat, Order, Promo
from .rules import RuleError
from .forms import ContactForm, RegisterForm, OrganizerRegisterForm, LoginForm, PasswordForm, CheckoutForm, MANAGEMENT_FORMS


def account(request):
    return Account.objects.filter(pk=request.session.get('account_id')).first()

def context(request):
    return {'actor':account(request),'management_groups':[kind for kind in s.MODELS if kind!='organizer']}

def access(role=None):
    def decorate(fn):
        @wraps(fn)
        def call(request,*args,**kwargs):
            request.account=account(request)
            if not request.account:
                return redirect(f'/login/{role or "customer"}/?'+urlencode({'next':request.get_full_path()}))
            if role and request.account.role!=role: return HttpResponseForbidden(_('You are not authorized for this operation.'))
            return fn(request,*args,**kwargs)
        return call
    return decorate

class LoginFlowMiddleware:
    def __init__(self,get_response): self.get_response=get_response
    def __call__(self,request):
        # The stateless JSON API must not touch an unrelated HTML login session,
        # especially on GET requests. HTML navigation keeps its original rule.
        # Browsers can fetch the site icon immediately after the login page.
        if (request.path != '/favicon.ico' and not request.path.startswith('/api/v1/') and
                not request.path.startswith('/login/') and request.path!='/challenge/leave/'):
            request.session.pop('challenge',None)
        return self.get_response(request)

def new_code(): return f'{secrets.randbelow(1000000):06d}'

def challenge(request,role):
    value={'code':new_code(),'token':secrets.token_urlsafe(24),'role':role}
    request.session['challenge']=value
    return value

def home(request):
    concerts=s.catalog(); status=request.GET.get('status','all')
    counts={key:sum(c.public_status==key for c in concerts) for key in ['available','sold_out','ended']}
    if status in counts: concerts=[c for c in concerts if c.public_status==status]
    response=render(request,'tickets/home.html',{'concerts':concerts,'filter':status,'counts':counts})
    response['X-Demo-Writes']='allowed' if settings.DEBUG and settings.ALLOW_DEMO_WRITES else 'denied'
    return response

def concert_detail(request,pk):
    concert=next((c for c in s.catalog() if c.pk==pk),None)
    if not concert: return HttpResponseNotFound(_('Concert is not publicly configured.'))
    return render(request,'tickets/concert.html',{'concert':concert})

def show_detail(request,pk):
    try: show=s.show_details(pk)
    except RuleError as exc: return HttpResponseNotFound(str(exc))
    return render(request,'tickets/show.html',{'show':show})

def faq(request): return render(request,'tickets/faq.html')

def register(request):
    form=RegisterForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        try:
            s.register(form.cleaned_data)
            messages.success(request,_('Account created. Sign in to book your next show.'))
            return redirect('/login/customer/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/form.html',{'form':form,'title':_('Create your account'),'show_login_link':True,'eyebrow':_('Your next live experience'),'submit':_('Create account')},status=400 if request.method=='POST' else 200)

def login(request,role):
    if role not in ['customer','organizer']: return HttpResponseNotFound()
    if request.method=='POST':
        old=request.session.pop('challenge',None)
        form=LoginForm(request.POST)
        if form.is_valid():
            d=form.cleaned_data
            valid=old and old['role']==role and secrets.compare_digest(old['token'],d['token']) and secrets.compare_digest(old['code'],d['code'])
            actor=Account.objects.filter(role=role,email_key=d['email'].strip().lower()).first()
            if valid and actor and check_password(d['password'],actor.password_hash):
                request.session.flush(); request.session['account_id']=actor.pk
                destination=d.get('next','')
                if not url_has_allowed_host_and_scheme(destination,allowed_hosts={request.get_host()},require_https=request.is_secure()): destination=''
                return redirect(destination or ('/manage/' if role=='organizer' else '/orders/'))
            form.add_error(None,_('Sign-in failed. Check your credentials and enter the new verification code.'))
        fresh=challenge(request,role)
        # Always show the fresh token, including after field-level form errors.
        data=request.POST.copy(); data['token']=fresh['token']; data['code']=''; data['password']=''
        errors=form.errors
        form=LoginForm(data); form.is_valid()
        form._errors=errors
    else:
        fresh=challenge(request,role)
        form=LoginForm(initial={'token':fresh['token'],'next':request.GET.get('next','')})
    return render(request,'tickets/login.html',{'form':form,'role':role,'challenge':fresh},status=400 if request.method=='POST' else 200)

@require_POST
def leave_challenge(request):
    old=request.session.get('challenge')
    if old and secrets.compare_digest(old['token'],request.POST.get('token','')): request.session.pop('challenge',None)
    return HttpResponse(status=204)

@require_POST
def logout(request):
    request.session.flush()
    return redirect('/')

@access('customer')
def profile(request):
    form=ContactForm(request.POST or None,initial=model_to_dict(request.account))
    if request.method=='POST' and form.is_valid():
        try:
            s.update_profile(request.account,form.cleaned_data); messages.success(request,_('Profile updated. Existing order details stay independent.')); return redirect('/profile/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/form.html',{'form':form,'title':_('Your profile'),'submit':_('Save profile')},status=400 if request.method=='POST' else 200)

@access()
def password_view(request):
    form=PasswordForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        try:
            s.change_password(request.account,**form.cleaned_data); messages.success(request,_('Password changed.')); return redirect('/password/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/form.html',{'form':form,'title':_('Change password'),'submit':_('Update password')},status=400 if request.method=='POST' else 200)

@access('customer')
def checkout_result(request, key):
    order = s.checkout_status(request.account, key)
    if order:
        return redirect(f'/orders/{order.pk}/')
    return render(request, 'tickets/checkout_result.html', status=404)


@access('customer')
def checkout(request,pk):
    try:
        checkout_key = UUID(request.POST['checkout_key']) if 'checkout_key' in request.POST else uuid4()
    except ValueError:
        return HttpResponse(_('Invalid order.'), status=400)
    if request.method=='POST' and request.POST.get('action') not in ['preview','create']:
        return HttpResponse(_('Choose preview or create explicitly.'), status=400)
    try: show=s.show_details(pk)
    except RuleError as exc: return HttpResponseNotFound(str(exc))
    ids=(request.POST if request.method=='POST' else request.GET).getlist('seats')
    try: ids=[int(x) for x in ids]
    except ValueError: return HttpResponse(_('Invalid seats.'),status=400)
    if not ids: return redirect(f'/shows/{pk}/')
    seats=list(Seat.objects.filter(pk__in=ids,zone__show=show).select_related('zone'))
    form=CheckoutForm(request.POST or None,initial=model_to_dict(request.account))
    amount=None; holders=[]
    for seat in seats: holders.append((seat,request.POST.get(f'holder_{seat.pk}','')))
    if request.method=='POST' and form.is_valid():
        try:
            if request.POST.get('action')=='preview': amount=s.quote(request.account,pk,ids,form.cleaned_data['promo_code'])
            else:
                names=[request.POST.get(f'holder_{i}','') for i in ids]
                order=s.create_order(request.account,pk,ids,names,{k:form.cleaned_data[k] for k in ['name','email','phone']},form.cleaned_data['promo_code'],checkout_key=checkout_key)
                if getattr(order, 'checkout_replayed', False):
                    return redirect(f'/orders/{order.pk}/')
                messages.success(request,_('Seats reserved. Complete simulated payment before the deadline.')); return redirect(f'/orders/{order.pk}/')
        except RuleError as exc: form.add_error(None,str(exc))
    elif request.method=='GET':
        try: amount=s.quote(request.account,pk,ids)
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/checkout.html',{'checkout_key':checkout_key,'show':show,'form':form,'holders':holders,'seat_ids':ids,'amount':amount},status=400 if form.errors else 200)

@access('customer')
def orders(request):
    period=request.GET.get('period','upcoming')
    if period not in ['upcoming','past']: period='upcoming'
    return render(request,'tickets/orders.html',{'orders':s.list_orders(request.account,period),'period':period})

def visible_order(request,pk):
    try: return s.get_order(request.account,pk)
    except RuleError: return None

@access()
def order_detail(request,pk):
    order=visible_order(request,pk)
    if not order: return HttpResponseForbidden(_('This order is unavailable to your account.'))
    tickets=list(order.tickets.select_related('seat__zone').order_by('id'))
    for ticket in tickets: ticket.order=order
    response=render(request,'tickets/order.html',{'order':order,'tickets':tickets})
    response['Cache-Control']='private, no-store'
    response['X-Order-ID']=str(order.pk)
    response['X-Order-Status']=order.status
    response['X-Payment-State']=order.payment_state
    response['X-Order-Total']=format(order.total,'.2f')
    response['X-Refund-Amount']=format(order.refund_amount or 0,'.2f')
    return response

@require_POST
@access('customer')
def pay(request,pk):
    if not visible_order(request,pk): return HttpResponseForbidden()
    if request.POST.get('result') not in ['success','failure']: return HttpResponse(_('Choose success or failure.'),status=400)
    try:
        order=s.pay(request.account,pk,request.POST['result']=='success')
        messages.success(request,_('Payment successful. Your ticket real names are now locked.') if order.status=='paid' else _('Simulated payment failed. You can retry before the original deadline.'))
    except RuleError as exc: messages.error(request,str(exc))
    return redirect(f'/orders/{pk}/')

@access('customer')
def edit_order(request,pk):
    order=visible_order(request,pk)
    if not order: return HttpResponseForbidden()
    form=ContactForm(request.POST or None,initial=model_to_dict(order))
    tickets=list(order.tickets.select_related('seat__zone').order_by('id'))
    if request.method=='POST' and form.is_valid():
        try:
            names=[request.POST.get(f'holder_{t.seat_id}','') for t in tickets] if order.status=='pending' else None
            if order.status!='pending' and any(k.startswith('holder_') for k in request.POST): raise RuleError(_('Paid ticket real names are permanently locked.'))
            forbidden=set(request.POST)-{'csrfmiddlewaretoken','name','email','phone'}-{f'holder_{t.seat_id}' for t in tickets}
            if forbidden: raise RuleError(_('Only contact details and eligible real names may change.'))
            s.edit_order(request.account,pk,form.cleaned_data,names)
            messages.success(request,_('Order details updated.')); return redirect(f'/orders/{pk}/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/edit_order.html',{'form':form,'order':order,'tickets':tickets},status=400 if request.method=='POST' else 200)

@access()
def cancel_order(request,pk):
    order=visible_order(request,pk)
    if not order: return HttpResponseForbidden()
    error=None
    if request.method=='POST':
        try:
            s.cancel(request.account,pk,request.POST.get('confirmed')=='yes')
            messages.success(request,_('Order cancelled and seats released. Any paid amount was fully refunded in simulation.')); return redirect(f'/orders/{pk}/')
        except RuleError as exc: error=str(exc)
    return render(request,'tickets/confirm.html',{'order':order,'operation':'cancel','error':error},status=400 if error else 200)

@access('organizer')
def dashboard(request):
    return render(request,'tickets/dashboard.html',{'counts':{kind:s.records(request.account,kind).filter(removed=False).count() if kind=='promo' else s.records(request.account,kind).count() for kind in s.MODELS if kind!='organizer'},'order_count':len(s.list_orders(request.account))})

@access('organizer')
def management(request,kind,pk=None):
    if kind not in s.MODELS or kind=='organizer': return HttpResponseNotFound()
    try: obj=s.get_owned(request.account,kind,pk) if pk else None
    except RuleError as exc: return HttpResponseNotFound(str(exc))
    if kind=='promo' and obj and obj.removed: return HttpResponseNotFound(_('Removed promo codes are retained in reports.'))
    initial=model_to_dict(obj) if obj else {}
    form=MANAGEMENT_FORMS[kind](request.POST or None,initial=initial,actor=request.account)
    if request.method=='POST' and any(key in request.POST for key in ['organizer','organizer_id','owner','owner_id']):
        form.add_error(None,_('Ownership is assigned to your organization and cannot be changed.'))
    if request.method=='POST' and form.is_valid():
        try:
            data={k:(v.pk if hasattr(v,'pk') else v) for k,v in form.cleaned_data.items()}
            saved=s.manage(request.account,kind,data,pk)
            messages.success(request,_('%(record)s saved.') % {'record':kind_label(kind)})
            response=redirect(f'/manage/{kind}/')
            response['X-Record-ID']=str(saved.pk)
            return response
        except RuleError as exc: form.add_error(None,str(exc))
    records=s.records(request.account,kind).order_by('pk')
    if kind=='promo': records=records.filter(removed=False)
    return render(request,'tickets/manage.html',{'kind':kind,'form':form,'records':records,'editing':obj},status=400 if request.method=='POST' else 200)

@access('organizer')
def remove_record(request,kind,pk):
    if kind not in s.MODELS or kind=='organizer': return HttpResponseNotFound()
    try: obj=s.get_owned(request.account,kind,pk)
    except RuleError as exc: return HttpResponseNotFound(str(exc))
    error=None
    if request.method=='POST':
        try:
            if request.POST.get('confirmed')!='yes': raise RuleError(_('Confirm removal before continuing.'))
            s.remove(request.account,kind,pk); messages.success(request,_('%(record)s removed.') % {'record':kind_label(kind)}); return redirect(f'/manage/{kind}/')
        except RuleError as exc: error=str(exc)
    return render(request,'tickets/remove.html',{'object':obj,'kind':kind,'error':error},status=400 if error else 200)

def organizer_register(request):
    form=OrganizerRegisterForm(request.POST or None)
    if request.method=='POST' and form.is_valid():
        try:
            s.register(form.cleaned_data,'organizer')
            messages.success(request,_('Organizer account created. Sign in to manage your concerts.'))
            return redirect('/login/organizer/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/form.html',{'form':form,'title':_('Create an organizer account'),'submit':_('Register organizer'),'eyebrow':_('Your stage. Your audience.')},status=400 if request.method=='POST' else 200)

@access('organizer')
def organizer_profile(request):
    obj=request.account.organizer
    form=MANAGEMENT_FORMS['organizer'](request.POST or None,initial=model_to_dict(obj),actor=request.account)
    if request.method=='POST' and form.is_valid():
        try:
            s.manage(request.account,'organizer',form.cleaned_data,obj.pk)
            messages.success(request,_('Your public organizer profile has been updated.'))
            return redirect('/manage/profile/')
        except RuleError as exc: form.add_error(None,str(exc))
    return render(request,'tickets/form.html',{'form':form,'title':_('Organizer profile'),'submit':_('Save organizer profile'),'eyebrow':_('Your public contact information')},status=400 if request.method=='POST' else 200)

@access('organizer')
def organizer_orders(request):
    return render(request,'tickets/orders.html',{'orders':s.list_orders(request.account),'organizer_mode':True})

@access('organizer')
def release_order(request,pk):
    order=visible_order(request,pk)
    if not order: return HttpResponseNotFound()
    error=None
    if request.method=='POST':
        try:
            count=s.release(request.account,pk,request.POST.get('confirmed')=='yes')
            messages.success(request,_('%(count)s seat(s) released.') % {'count':count} if count else _('No seats remain to be released.')); return redirect(f'/orders/{pk}/')
        except RuleError as exc: error=str(exc)
    return render(request,'tickets/confirm.html',{'order':order,'operation':'release','error':error},status=400 if error else 200)

@access('organizer')
def reports(request):
    data=s.reports(request.account)
    labels={'sales':_('Ticket sales'),'revenue':_('Revenue performance'),'ticket_status':_('Ticket status'),'performance':_('Show performance'),'promos':_('Promo code usage')}
    column_labels={
        'concert':_('Concert'),'show':_('Show'),'tickets':_('Tickets'),'orders':_('Orders'),
        'revenue':_('Revenue'),'pending':_('Pending'),'valid':_('Valid'),'cancelled':_('Cancelled'),
        'total':_('Total'),'capacity':_('Capacity'),'sold':_('Sold'),'reserved':_('Reserved'),
        'remaining':_('Remaining'),'sold_percent':_('Sold percent'),'status':_('Status'),
        'code':_('Code'),'enabled':_('Enabled'),'removed':_('Removed'),'uses':_('Uses'),'discount':_('Discount'),
    }
    categorical={'status','enabled','removed','valid'}
    tables=[{'title':labels[key],'columns':[column_labels[column] for column in rows[0]] if rows else [],
             'rows':[[ui(value) if column in categorical and (isinstance(value,bool) or column=='status') else (_('All shows') if column=='show' and value=='All shows' else value) for column,value in row.items()] for row in rows]}
            for key,rows in data.items()]
    return render(request,'tickets/reports.html',{'tables':tables})
