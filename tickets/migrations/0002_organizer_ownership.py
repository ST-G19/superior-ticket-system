"""Preserve identities, transaction snapshots and original promo attribution."""
from django.db import migrations,models
import django.db.models.deletion
from django.contrib.auth.hashers import make_password


def assign_ownership(apps,schema_editor):
    Account=apps.get_model('tickets','Account')
    Organizer=apps.get_model('tickets','Organizer')
    Promo=apps.get_model('tickets','Promo')
    Order=apps.get_model('tickets','Order')
    profiles=list(Organizer.objects.order_by('pk'))
    # A single legacy contact makes the existing small demo unambiguous.
    # With multiple contacts, match email only; never grant arbitrary global access.
    for account in Account.objects.filter(role='admin').order_by('pk'):
        profile=next((p for p in profiles if p.email_key==account.email_key),None)
        if profile is None and len(profiles)==1: profile=profiles[0]
        if profile is None:
            profile=Organizer.objects.create(name=account.name,email=account.email,email_key=account.email_key)
        account.role='organizer';account.organizer_id=profile.pk
        account.save(update_fields=['role','organizer_id'])
    # Retain contact-only legacy organizations without handing them to an unrelated account.
    # Their identities can be provisioned deliberately by the database operator.
    profiles=list(Organizer.objects.order_by('pk'))
    for profile in profiles:
        if not Account.objects.filter(organizer_id=profile.pk).exists():
            address=profile.email or f'organizer-{profile.pk}@legacy.local'
            if Account.objects.filter(role='organizer',email_key=address.lower()).exists():
                address=f'organizer-{profile.pk}@legacy.local'
            Account.objects.create(role='organizer',organizer_id=profile.pk,name=profile.name,email=address,email_key=address.lower(),password_hash=make_password(None))
    for promo in list(Promo.objects.order_by('pk')):
        # Formerly global promos become independent codes in each existing organization.
        # Point each historical order to its own organization's copy without changing money.
        for index,profile in enumerate(profiles):
            if index==0:
                promo.organizer_id=profile.pk;promo.save(update_fields=['organizer_id']);copy_id=promo.pk
            else:
                copy=Promo.objects.create(organizer_id=profile.pk,code=promo.code,key=promo.key,enabled=promo.enabled,start_date=promo.start_date,end_date=promo.end_date,kind=promo.kind,value=promo.value,removed=promo.removed)
                copy_id=copy.pk
            Order.objects.filter(promo_id=promo.pk,show__concert__organizer_id=profile.pk).update(promo_id=copy_id)
        if not profiles:
            # A legacy unused promo still needs a scope; create a non-login legacy owner.
            profile=Organizer.objects.create(name='Legacy organizer')
            Account.objects.create(role='organizer',organizer_id=profile.pk,name=profile.name,email=f'organizer-{profile.pk}@legacy.local',email_key=f'organizer-{profile.pk}@legacy.local',password_hash=make_password(None))
            profiles.append(profile)
            promo.organizer_id=profile.pk;promo.save(update_fields=['organizer_id'])


class Migration(migrations.Migration):
    dependencies=[('tickets','0001_initial')]
    operations=[
        migrations.AddField(model_name='account',name='organizer',field=models.ForeignKey(to='tickets.organizer',on_delete=django.db.models.deletion.PROTECT,null=True,blank=True,related_name='accounts')),
        migrations.AddField(model_name='promo',name='organizer',field=models.ForeignKey(to='tickets.organizer',on_delete=django.db.models.deletion.PROTECT,null=True,related_name='promos')),
        migrations.AlterField(model_name='promo',name='key',field=models.CharField(max_length=50)),
        migrations.RunPython(assign_ownership,reverse_code=None),
        migrations.AlterField(model_name='account',name='role',field=models.CharField(max_length=10,choices=[('customer','Customer'),('organizer','Organizer')])),
        migrations.AlterField(model_name='promo',name='organizer',field=models.ForeignKey(to='tickets.organizer',on_delete=django.db.models.deletion.PROTECT,related_name='promos')),
        migrations.AddConstraint(model_name='account',constraint=models.CheckConstraint(condition=models.Q(role='customer',organizer__isnull=True) | models.Q(role='organizer',organizer__isnull=False),name='account_role_organization')),
        migrations.AddConstraint(model_name='promo',constraint=models.UniqueConstraint(fields=['organizer','key'],name='organizer_promo_key')),
    ]
