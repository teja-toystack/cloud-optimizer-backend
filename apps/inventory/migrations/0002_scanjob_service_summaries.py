from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="scanjob",
            name="service_summaries",
            field=models.JSONField(blank=True, default=dict),
        ),
    ]
