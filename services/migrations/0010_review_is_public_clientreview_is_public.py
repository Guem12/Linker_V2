from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("services", "0009_review_provider_reply_review_reply_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="review",
            name="is_public",
            field=models.BooleanField(default=False, verbose_name="Est public"),
        ),
        migrations.AddField(
            model_name="clientreview",
            name="is_public",
            field=models.BooleanField(default=False, verbose_name="Est public"),
        ),
    ]
