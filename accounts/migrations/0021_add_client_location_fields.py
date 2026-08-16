from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0020_saas_specification_updates'),
    ]

    operations = [
        migrations.AddField(
            model_name='clientprofile',
            name='quartier',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='services.quartier', verbose_name='Quartier'),
        ),
        migrations.AddField(
            model_name='clientprofile',
            name='region_obj',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to='services.region', verbose_name='Région (Mali)'),
        ),
    ]
