import uuid

from django.db import models


class Recommendation(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        ACCEPTED = "accepted", "Accepted"
        DISMISSED = "dismissed", "Dismissed"
        IMPLEMENTED = "implemented", "Implemented"

    class Severity(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="recommendations")
    resource = models.ForeignKey(
        "inventory.Resource",
        null=True,
        on_delete=models.SET_NULL,
        related_name="recommendations",
    )
    rule_id = models.CharField(max_length=80)
    category = models.CharField(max_length=40)
    title = models.CharField(max_length=300)
    current_config = models.JSONField(default=dict)
    suggested_config = models.JSONField(default=dict)
    current_monthly_cost = models.DecimalField(max_digits=14, decimal_places=2)
    estimated_monthly_cost = models.DecimalField(max_digits=14, decimal_places=2)
    estimated_monthly_savings = models.DecimalField(max_digits=14, decimal_places=2)
    confidence = models.CharField(max_length=10)
    severity = models.CharField(max_length=10, choices=Severity.choices)
    evidence = models.JSONField(default=dict)
    ai_explanation = models.TextField(blank=True)
    ai_risks = models.TextField(blank=True)
    ai_steps = models.JSONField(default=list)
    ai_model = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    dismissed_reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-estimated_monthly_savings"]
        indexes = [models.Index(fields=["account", "status", "rule_id"])]
