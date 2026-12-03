"""FR-C-001–005; FR-M-001–004; RR-01a/b/c; RR-03a."""
import pytest
from django.contrib.auth.hashers import check_password
from tickets import services as s
from tickets.models import Account
from tickets.rules import RuleError
pytestmark=pytest.mark.django_db
DATA={'name':'User','email':' User@example.tw ','phone':'+886912345678','password':' password1 '}

def test_registration_normalization_and_scoped_identity(world):
    customer=s.register(DATA)
    assert customer.email=='User@example.tw' and customer.email_key=='user@example.tw'
    assert check_password(' password1 ',customer.password_hash)
    owner=s.register({**DATA,'organization_name':'New studio','contact_email':'contact@example.tw'},role='organizer')
    assert owner.email_key==customer.email_key and owner.phone is None
    with pytest.raises(RuleError): s.register({**DATA,'email':'USER@EXAMPLE.TW','phone':'0987654321'})
    with pytest.raises(RuleError): s.register({**DATA,'email':'other@example.tw'})

def test_organizer_registration_is_public_and_requires_contact(world):
    owner=s.register({**DATA,'organization_name':'Self service','contact_email':'public@example.tw'},role='organizer')
    assert owner.organizer.name=='Self service'
    with pytest.raises(RuleError): s.register({**DATA,'email':'another@example.tw','organization_name':'No contact'},role='organizer')

def test_profile_update_validation_and_history_independence(world):
    old=world.customer.email
    with pytest.raises(RuleError): s.update_profile(world.customer,{'name':'x','email':world.other.email,'phone':'0987654321'})
    world.customer.refresh_from_db(); assert world.customer.email==old
    s.update_profile(world.customer,{'name':'Updated','email':old.upper(),'phone':world.customer.phone})
    assert Account.objects.get(pk=world.customer.pk).name=='Updated'

@pytest.mark.parametrize('old,new,confirm',[('wrong','password2','password2'),('password1','password1','password1'),('password1','password2','mismatch'),('password1','short','short')])
def test_password_invalid_keeps_original(world,old,new,confirm):
    with pytest.raises(RuleError): s.change_password(world.customer,old,new,confirm)
    world.customer.refresh_from_db(); assert check_password('password1',world.customer.password_hash)

def test_password_change(world):
    s.change_password(world.customer,'password1','New Pass1','New Pass1')
    world.customer.refresh_from_db()
    assert check_password('New Pass1',world.customer.password_hash) and not check_password('password1',world.customer.password_hash)
