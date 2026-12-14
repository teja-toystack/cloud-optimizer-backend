from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("clusters", "0002_cluster_settings"),
    ]

    operations = [
        migrations.AddField(
            model_name="cluster",
            name="activity_days",
            field=models.PositiveIntegerField(default=7),
        ),
    ]
