import uuid

from django.conf import settings
from django.db import models


TOYSTACK_SELFHOSTED_TAG = "toystack-selfhosted-cluster"


class Cluster(models.Model):
    class Kind(models.TextChoices):
        SELF_HOSTED = "self_hosted", "Self-hosted"
        EKS = "eks", "Amazon EKS"
        AKS = "aks", "Azure AKS"
        GKE = "gke", "Google GKE"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CONNECTED = "connected", "Connected"
        ERROR = "error", "Error"
        DISABLED = "disabled", "Disabled"

    class Cloud(models.TextChoices):
        AWS = "aws", "AWS"
        AZURE = "azure", "Azure"
        GCP = "gcp", "GCP"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="clusters",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.SELF_HOSTED)
    display_name = models.CharField(max_length=200)
    api_server = models.CharField(max_length=300, blank=True)
    kubernetes_version = models.CharField(max_length=80, blank=True)
    node_count = models.PositiveIntegerField(default=0)
    namespaces = models.JSONField(default=list, blank=True)
    hidden_namespaces = models.JSONField(default=list, blank=True)
    excluded_namespaces = models.JSONField(default=list, blank=True)
    tag = models.CharField(max_length=80, blank=True, db_index=True)
    cloud_provider = models.CharField(max_length=20, choices=Cloud.choices, blank=True)
    instance_type = models.CharField(max_length=80, blank=True)
    instance_count = models.PositiveIntegerField(default=0)
    instance_region = models.CharField(max_length=40, blank=True)
    instance_hourly_usd = models.DecimalField(max_digits=10, decimal_places=6, null=True, blank=True)
    activity_days = models.PositiveIntegerField(default=7)
    security_insights = models.JSONField(default=list, blank=True)
    pricing = models.JSONField(default=dict, blank=True)
    secret_encrypted = models.BinaryField(null=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    last_error = models.TextField(blank=True)
    last_sync_at = models.DateTimeField(null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["display_name"]

    def __str__(self) -> str:
        return f"{self.display_name} ({self.kind})"

    def uses_toystack_dynamo(self) -> bool:
        expected = getattr(settings, "TOYSTACK_SELFHOSTED_CLUSTER_TAG", TOYSTACK_SELFHOSTED_TAG)
        return (self.tag or "").strip().lower() == expected.strip().lower()

    def effective_instance_count(self) -> int:
        return int(self.instance_count or self.node_count or 0)

    def extra_hidden(self) -> list[str]:
        return [str(name).strip() for name in (self.excluded_namespaces or []) if str(name).strip()]

    def effective_activity_days(self) -> int:
        try:
            value = int(self.activity_days or 7)
        except (TypeError, ValueError):
            value = 7
        return min(90, max(1, value))
