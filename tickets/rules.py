"""Pure business rules. Deliberately follow the SRS rather than stricter defaults."""
from django.utils.translation import gettext as _
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

class RuleError(ValueError):
    pass

def text(value, label, limit):
    result = str(value or '').strip()
    if not result or len(result) > limit:
        raise RuleError(_('%(label)s is required and must be at most %(limit)s characters.') % {'label':_(label),'limit':limit})
    return result

def email(value):
    value = text(value, 'Email', 100)
    if re.search(r'\s', value) or value.count('@') != 1:
        raise RuleError(_('Email must have one @ and no whitespace.'))
    local, domain = value.split('@')
    if not local or '.' not in domain or not all(domain.split('.')):
        raise RuleError(_('Email must have a nonempty local part and a dotted domain.'))
    return value

def phone(value):
    value = str(value or '').strip()
    if not re.fullmatch(r'\+?[0-9]{7,15}', value):
        raise RuleError(_('Phone must contain 7–15 digits with an optional leading +.'))
    return value

def password(value):
    if not isinstance(value, str) or not 8 <= len(value) <= 64 or not value.strip():
        raise RuleError(_('Password must contain 8–64 characters and cannot be all whitespace.'))
    return value

def money(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or amount.as_tuple().exponent < -2:
            raise ValueError
        return amount.quantize(Decimal('.01'))
    except (ValueError, InvalidOperation):
        raise RuleError(_('Amount must be nonnegative with at most two decimal places.'))

def discount(kind, value):
    if kind == 'fixed':
        value = money(value)
        if value <= 0: raise RuleError(_('Fixed discount must be positive.'))
    elif kind == 'percent':
        try:
            value = Decimal(str(value))
            if not value.is_finite() or value != value.to_integral_value() or not 1 <= value <= 100:
                raise ValueError
        except (ValueError, InvalidOperation):
            raise RuleError(_('Percentage discount must be an integer from 1 to 100.'))
    else:
        raise RuleError(_('Choose exactly one discount type: fixed or percent.'))
    return value

def totals(prices, kind=None, value=None):
    subtotal = sum(prices, Decimal('0.00'))
    reduction = Decimal('0.00')
    if kind:
        value = discount(kind, value)
        reduction = value if kind == 'fixed' else (subtotal * value / 100).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
    reduction = min(subtotal, reduction)
    return subtotal, reduction, subtotal - reduction

def promo_key(value):
    value = text(value, 'Promo code', 50)
    if re.search(r'\s', value): raise RuleError(_('Promo code cannot contain whitespace.'))
    return value.translate(str.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'))

def contact(data):
    return {'name':text(data.get('name'), 'Name', 100), 'email':email(data.get('email')), 'phone':phone(data.get('phone'))}
