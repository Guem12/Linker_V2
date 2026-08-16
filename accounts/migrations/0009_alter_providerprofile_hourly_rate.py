from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_providerprofile_total_earned"),
    ]

    operations = [
        migrations.AlterField(
            model_name="providerprofile",
            name="hourly_rate",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                max_digits=10,
                null=True,
                verbose_name="Tarif indicatif (FCFA)",
            ),
        ),
    ]
