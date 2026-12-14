import uuid

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("accounts", "0001_initial"),
        ("providers", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="CreationEvent",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider_resource_id", models.CharField(max_length=500)),
                ("event_name", models.CharField(max_length=200)),
                ("event_time", models.DateTimeField()),
                ("principal", models.CharField(max_length=300)),
                ("provider", models.CharField(max_length=30)),
                ("raw_identity", models.CharField(blank=True, max_length=500)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="creation_events",
                        to="providers.cloudaccount",
                    ),
                ),
            ],
            options={"ordering": ["-event_time"]},
        ),
        migrations.CreateModel(
            name="ResourceOwnership",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("provider_resource_id", models.CharField(max_length=500)),
                ("owner", models.CharField(blank=True, max_length=120)),
                ("team", models.CharField(blank=True, max_length=80)),
                (
                    "confidence",
                    models.CharField(
                        choices=[("high", "High"), ("medium", "Medium"), ("low", "Low")],
                        default="low",
                        max_length=10,
                    ),
                ),
                ("source", models.CharField(max_length=80)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "account",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="ownerships",
                        to="providers.cloudaccount",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="IdentityMap",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("match", models.CharField(max_length=200)),
                ("owner", models.CharField(blank=True, max_length=120)),
                ("team", models.CharField(default="DevOps", max_length=80)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="identity_maps",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={"ordering": ["match"]},
        ),
        migrations.AddIndex(
            model_name="creationevent",
            index=models.Index(fields=["account", "provider_resource_id"], name="ownership_c_account_res_idx"),
        ),
        migrations.AddIndex(
            model_name="creationevent",
            index=models.Index(fields=["account", "event_time"], name="ownership_c_account_evt_idx"),
        ),
        migrations.AlterUniqueTogether(
            name="creationevent",
            unique_together={("account", "provider_resource_id", "event_name", "event_time", "principal")},
        ),
        migrations.AddIndex(
            model_name="resourceownership",
            index=models.Index(fields=["account", "owner"], name="ownership_r_account_own_idx"),
        ),
        migrations.AddIndex(
            model_name="resourceownership",
            index=models.Index(fields=["account", "team"], name="ownership_r_account_team_idx"),
        ),
        migrations.AlterUniqueTogether(
            name="resourceownership",
            unique_together={("account", "provider_resource_id")},
        ),
        migrations.AlterUniqueTogether(
            name="identitymap",
            unique_together={("organization", "match")},
        ),
    ]
