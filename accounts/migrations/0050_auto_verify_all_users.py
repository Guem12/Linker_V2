from django.db import migrations


def verify_all_users(apps, schema_editor):
    User = apps.get_model('accounts', 'User')
    User.objects.filter(email_verified=False).update(email_verified=True)


def reverse(apps, schema_editor):
    pass  # Cannot reverse — verification emails were never sent


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0030_clientprofile_legal_representative_document_and_more'),
    ]

    operations = [
        migrations.RunPython(verify_all_users, reverse),
    ]
