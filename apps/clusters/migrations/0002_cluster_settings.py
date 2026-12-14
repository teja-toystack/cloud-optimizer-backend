from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("clusters", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="cluster",
            name="cloud_provider",
            field=models.CharField(
                blank=True,
                choices=[("aws", "AWS"), ("azure", "Azure"), ("gcp", "GCP"), ("other", "Other")],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="cluster",
            name="excluded_namespaces",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="cluster",
            name="instance_count",
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="cluster",
            name="instance_hourly_usd",
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=10, null=True),
        ),
        migrations.AddField(
            model_name="cluster",
            name="instance_region",
            field=models.CharField(blank=True, max_length=40),
        ),
        migrations.AddField(
            model_name="cluster",
            name="instance_type",
            field=models.CharField(blank=True, max_length=80),
        ),
        migrations.AddField(
            model_name="cluster",
            name="pricing",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="cluster",
            name="security_insights",
            field=models.JSONField(blank=True, default=list),
        ),
        migrations.AddField(
            model_name="cluster",
            name="tag",
            field=models.CharField(blank=True, db_index=True, max_length=80),
        ),
    ]
