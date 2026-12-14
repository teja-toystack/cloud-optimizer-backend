import uuid

from django.conf import settings
from django.db import models


class ScanJob(models.Model):
    class Kind(models.TextChoices):
        INVENTORY = "inventory", "Inventory"
        COST = "cost", "Cost"
        FULL = "full", "Full"

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        PARTIAL = "partial", "Partial"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="scans")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.QUEUED)
    progress = models.PositiveSmallIntegerField(default=0)
    progress_message = models.CharField(max_length=300, blank=True)
    errors = models.JSONField(default=list)
    started_at = models.DateTimeField(null=True)
    finished_at = models.DateTimeField(null=True)
    triggered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    ai_summary = models.TextField(blank=True)
    service_summaries = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Resource(models.Model):
    class Activity(models.TextChoices):
        ACTIVE = "active", "Active"
        UNDERUTILIZED = "underutilized", "Underutilized"
        IDLE = "idle", "Idle"
        STOPPED = "stopped", "Stopped"
        ORPHANED = "orphaned", "Orphaned"
        UNKNOWN = "unknown", "Unknown"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="resources")
    provider_resource_id = models.CharField(max_length=500)
    service = models.CharField(max_length=60)
    resource_type = models.CharField(max_length=100)
    region = models.CharField(max_length=50)
    name = models.CharField(max_length=300, blank=True)
    state = models.CharField(max_length=50, blank=True)
    tags = models.JSONField(default=dict)
    attributes = models.JSONField(default=dict)
    activity = models.CharField(max_length=20, choices=Activity.choices, default=Activity.UNKNOWN)
    monthly_cost = models.DecimalField(max_digits=14, decimal_places=4, null=True)
    first_seen_at = models.DateTimeField()
    last_seen_at = models.DateTimeField()
    deleted_at = models.DateTimeField(null=True)

    class Meta:
        unique_together = ("account", "provider_resource_id")
        indexes = [models.Index(fields=["account", "service", "activity"])]
        ordering = ["service", "name"]


class MetricSummary(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name="metrics")
    window_days = models.PositiveSmallIntegerField(default=30)
    metric = models.CharField(max_length=50)
    avg = models.FloatField(null=True)
    p95 = models.FloatField(null=True)
    p99 = models.FloatField(null=True)
    max = models.FloatField(null=True)
    datapoints = models.PositiveIntegerField(default=0)
    unit = models.CharField(max_length=20)
    collected_at = models.DateTimeField()

    class Meta:
        unique_together = ("resource", "metric", "window_days")
