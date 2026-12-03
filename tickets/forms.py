from django.utils.translation import gettext_lazy as _
from django import forms
from django.utils import timezone
from .models import Organizer, Concert, Show, Zone

class ContactForm(forms.Form):
    name=forms.CharField(max_length=100, label=_('Name'))
    email=forms.CharField(max_length=100, label=_('Email'))
    phone=forms.CharField(max_length=16, label=_('Phone'))

class RegisterForm(ContactForm):
    password=forms.CharField(min_length=8,max_length=64,strip=False,widget=forms.PasswordInput, label=_('Password'))

class OrganizerRegisterForm(forms.Form):
    name=forms.CharField(max_length=100, label=_('Name'))
    email=forms.CharField(max_length=100, label=_('Email'))
    password=forms.CharField(min_length=8,max_length=64,strip=False,widget=forms.PasswordInput, label=_('Password'))

    organization_name=forms.CharField(max_length=100,label=_('Organizer name'))
    contact_email=forms.CharField(required=False,max_length=100,label=_('Public contact email'))
    contact_phone=forms.CharField(required=False,max_length=16,label=_('Public contact phone'))

class ScopedManagementForm(forms.Form):
    def __init__(self,*args,actor=None,**kwargs):
        super().__init__(*args,**kwargs)
        from . import services
        for field,kind in [('concert','concert'),('show','show'),('zone','zone')]:
            if field in self.fields:
                self.fields[field].queryset=services.records(actor,kind) if actor else self.fields[field].queryset.none()

class LoginForm(forms.Form):
    email=forms.CharField(max_length=100, label=_('Email'))
    password=forms.CharField(strip=False,widget=forms.PasswordInput, label=_('Password'))
    code=forms.RegexField(r'^[0-9]{6}$',max_length=6,label=_('Six-digit verification code'),widget=forms.TextInput(attrs={'inputmode':'numeric','autocomplete':'off'}))
    token=forms.CharField(widget=forms.HiddenInput, label=_('Token'))
    next=forms.CharField(required=False,widget=forms.HiddenInput, label=_('Next'))

class PasswordForm(forms.Form):
    old=forms.CharField(label=_('Original password'),strip=False,widget=forms.PasswordInput)
    new=forms.CharField(label=_('New password'),strip=False,widget=forms.PasswordInput)
    confirm=forms.CharField(label=_('Confirm new password'),strip=False,widget=forms.PasswordInput)

class CheckoutForm(ContactForm):
    promo_code=forms.CharField(required=False,max_length=50,label=_('Promo code (optional)'))

class OrganizerForm(ScopedManagementForm):
    name=forms.CharField(max_length=100, label=_('Organizer name'))
    email=forms.CharField(required=False,max_length=100, label=_('Email'))
    phone=forms.CharField(required=False,max_length=16, label=_('Phone'))

class ConcertForm(ScopedManagementForm):
    name=forms.CharField(max_length=150, label=_('Concert name'))
    description=forms.CharField(required=False,widget=forms.Textarea(attrs={'rows':4}), label=_('Description'))

class ShowForm(ScopedManagementForm):
    concert=forms.ModelChoiceField(queryset=Concert.objects.all(), label=_('Concert'))
    starts_at=forms.DateTimeField(label=_('Show start · Asia/Taipei'),input_formats=['%Y-%m-%dT%H:%M','%Y-%m-%dT%H:%M:%S','%Y-%m-%d %H:%M:%S'],widget=forms.DateTimeInput(format='%Y-%m-%dT%H:%M',attrs={'type':'datetime-local'}))
    location=forms.CharField(max_length=150, label=_('Location'))

class ZoneForm(ScopedManagementForm):
    show=forms.ModelChoiceField(queryset=Show.objects.all(), label=_('Show'))
    name=forms.CharField(max_length=50, label=_('Zone name'))
    price=forms.CharField(label=_('Price · TWD'))

class SeatForm(ScopedManagementForm):
    zone=forms.ModelChoiceField(queryset=Zone.objects.all(), label=_('Zone'))
    number=forms.CharField(max_length=50, label=_('Seat number'))

class PromoForm(ScopedManagementForm):
    code=forms.CharField(max_length=50, label=_('Code'))
    enabled=forms.BooleanField(required=False,initial=True, label=_('Enabled'))
    start_date=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}), label=_('Start date'))
    end_date=forms.DateField(required=False,widget=forms.DateInput(attrs={'type':'date'}), label=_('End date'))
    kind=forms.ChoiceField(choices=[('fixed',_('Fixed amount off · TWD')),('percent',_('Percentage off · 1–100'))], label=_('Discount type'))
    value=forms.CharField(label=_('Discount value'))

MANAGEMENT_FORMS={'organizer':OrganizerForm,'concert':ConcertForm,'show':ShowForm,'zone':ZoneForm,'seat':SeatForm,'promo':PromoForm}
