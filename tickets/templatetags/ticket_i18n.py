"""Translate display labels without translating or rewriting stored business data."""
from django import template
from django.utils.translation import gettext, gettext_noop, get_language
register=template.Library()
KIND_LABELS={
    'organizer':gettext_noop('Organizer'),'concert':gettext_noop('Concert'),
    'show':gettext_noop('Show'),'zone':gettext_noop('Zone'),
    'seat':gettext_noop('Seat'),'promo':gettext_noop('Promo'),
}
STATE_LABELS={
    'available':gettext_noop('Available'),'selected':gettext_noop('Selected'),
    'reserved':gettext_noop('Reserved'),'sold':gettext_noop('Sold'),
    'sold_out':gettext_noop('Sold out'),'ended':gettext_noop('Ended'),
    'pending':gettext_noop('Pending payment'),'paid':gettext_noop('paid'),
    'unpaid':gettext_noop('unpaid'),'cancelled':gettext_noop('cancelled'),
    'refunded':gettext_noop('refunded'),'expired':gettext_noop('expired'),
    'customer':gettext_noop('customer'),'organizer':gettext_noop('organizer'),'admin':gettext_noop('admin'),
    'fixed':gettext_noop('fixed'),'percent':gettext_noop('percent'),
    'not yet effective':gettext_noop('not yet effective'),'valid':gettext_noop('valid'),
    'cancel':gettext_noop('cancel'),'release':gettext_noop('release'),
}

@register.filter
def ui(value):
    if isinstance(value,bool): return gettext('Yes') if value else gettext('No')
    return gettext(STATE_LABELS.get(str(value),str(value)))

@register.filter
def kind_label(value): return gettext(KIND_LABELS.get(str(value),str(value)))

@register.filter
def kind_lower(value):
    label=kind_label(value)
    return label.lower() if get_language()=='en' else label

# Labels used by model getters and dynamic validation messages.
DYNAMIC_LABELS=(gettext_noop('Paid'),gettext_noop('Account'),gettext_noop('Claim'),
    gettext_noop('Organizer name'),gettext_noop('Concert name'),gettext_noop('Zone name'),
    gettext_noop('Ticket holder real name'),gettext_noop('This field is required.'))
