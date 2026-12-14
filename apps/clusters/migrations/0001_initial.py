import uuid

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ("accounts", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Cluster",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("kind", models.CharField(choices=[("self_hosted", "Self-hosted"), ("eks", "Amazon EKS"), ("aks", "Azure AKS"), ("gke", "Google GKE"), ("other", "Other")], default="self_hosted", max_length=20)),
                ("display_name", models.CharField(max_length=200)),
                ("api_server", models.CharField(blank=True, max_length=300)),
                ("kubernetes_version", models.CharField(blank=True, max_length=80)),
                ("node_count", models.PositiveIntegerField(default=0)),
                ("namespaces", models.JSONField(blank=True, default=list)),
                ("hidden_namespaces", models.JSONField(blank=True, default=list)),
                ("secret_encrypted", models.BinaryField(null=True)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("connected", "Connected"), ("error", "Error"), ("disabled", "Disabled")], default="pending", max_length=20)),
                ("last_error", models.TextField(blank=True)),
                ("last_sync_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "organization",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="clusters",
                        to="accounts.organization",
                    ),
                ),
            ],
            options={"ordering": ["display_name"]},
        ),
    ]
