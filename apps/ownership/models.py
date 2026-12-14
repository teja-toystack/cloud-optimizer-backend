import uuid

from django.conf import settings
from django.db import models


class CreationEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="creation_events")
    provider_resource_id = models.CharField(max_length=500)
    event_name = models.CharField(max_length=200)
    event_time = models.DateTimeField()
    principal = models.CharField(max_length=300)
    provider = models.CharField(max_length=30)
    raw_identity = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-event_time"]
        indexes = [
            models.Index(fields=["account", "provider_resource_id"]),
            models.Index(fields=["account", "event_time"]),
        ]
        unique_together = ("account", "provider_resource_id", "event_name", "event_time", "principal")


class ResourceOwnership(models.Model):
    class Confidence(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="ownerships")
    provider_resource_id = models.CharField(max_length=500)
    owner = models.CharField(max_length=120, blank=True)
    team = models.CharField(max_length=80, blank=True)
    confidence = models.CharField(max_length=10, choices=Confidence.choices, default=Confidence.LOW)
    source = models.CharField(max_length=80)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("account", "provider_resource_id")
        indexes = [models.Index(fields=["account", "owner"]), models.Index(fields=["account", "team"])]


class OwnershipOverride(models.Model):
    """Dashboard-assigned owner. Survives Optimize. Never written back to AWS/Azure."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="ownership_overrides")
    provider_resource_id = models.CharField(max_length=500)
    owner = models.CharField(max_length=120)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="ownership_overrides"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("account", "provider_resource_id")
        indexes = [models.Index(fields=["account", "owner"])]


class IdentityMap(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey("accounts.Organization", on_delete=models.CASCADE, related_name="identity_maps")
    match = models.CharField(max_length=200, help_text="Substring matched against the raw principal (case-insensitive).")
    owner = models.CharField(max_length=120, blank=True)
    team = models.CharField(max_length=80, default="DevOps")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("organization", "match")
        ordering = ["match"]
