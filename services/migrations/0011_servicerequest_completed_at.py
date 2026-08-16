from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("services", "0010_review_is_public_clientreview_is_public"),
    ]

    operations = [
        migrations.AddField(
            model_name="servicerequest",
            name="completed_at",
            field=models.DateTimeField(
                blank=True,
                null=True,
                verbose_name="Date de fin de mission",
            ),
        ),
    ]
