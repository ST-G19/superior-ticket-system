"""RR-03a, RR-01c, RR-05a/b, RR-12a, RR-15a: exact SRS boundaries."""
from decimal import Decimal
import pytest
from tickets.rules import RuleError, text, email, phone, password, money, totals, promo_key

@pytest.mark.parametrize('value', ['', '   ', 'x' * 101])
def test_name_rejects_invalid(value):
    with pytest.raises(RuleError):
        text(value, 'Name', 100)

def test_unicode_names_trim_without_language_restriction():
    assert text(' 林可欣 ', 'Name', 100) == '林可欣'

@pytest.mark.parametrize('value', ['a@b', 'a@@b.tw', 'a b@c.tw', 'a@.tw', 'a@b..tw', 'a@b.', '@b.tw', 'a@', 'x'*101])
def test_email_contract(value):
    with pytest.raises(RuleError): email(value)

def test_email_normalization():
    assert email(' A+B@EXAMPLE.TW ') == 'A+B@EXAMPLE.TW'

@pytest.mark.parametrize('value', ['123456', '1'*16, '09 12345678', '09-12345678', '++1234567', '１２３４５６７'])
def test_phone_contract(value):
    with pytest.raises(RuleError): phone(value)

def test_phone_keeps_plus():
    assert phone(' +886912345678 ') == '+886912345678'

@pytest.mark.parametrize('value', ['short', ' '*8, 'x'*65])
def test_password_contract(value):
    with pytest.raises(RuleError): password(value)

def test_password_preserves_spaces():
    assert password(' pass word ') == ' pass word '

@pytest.mark.parametrize('value', ['-1', '1.001', 'NaN', 'Infinity', 'abc'])
def test_price_rejects_invalid(value):
    with pytest.raises(RuleError): money(value)

def test_zero_price_and_exact_rounding():
    assert money('0') == Decimal('0.00')
    assert totals([Decimal('0.05')]*2, 'percent', 5) == (Decimal('0.10'), Decimal('0.01'), Decimal('0.09'))
    assert totals([Decimal('10')], 'fixed', 100) == (Decimal('10'), Decimal('10'), Decimal('0'))

def test_promo_ascii_case_only():
    assert promo_key(' Summer十 ') == 'summer十'
    assert promo_key('Ä') != promo_key('ä')
    with pytest.raises(RuleError): promo_key('BAD CODE')
