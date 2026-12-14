import uuid

from django.db import models


class CostRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    account = models.ForeignKey("providers.CloudAccount", on_delete=models.CASCADE, related_name="cost_records")
    date = models.DateField()
    service = models.CharField(max_length=120)
    region = models.CharField(max_length=50, blank=True)
    resource_id = models.CharField(max_length=500, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=4)
    currency = models.CharField(max_length=3)
    record_type = models.CharField(max_length=40, default="Usage")
    owner = models.CharField(max_length=120, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["account", "date"]),
            models.Index(fields=["account", "service"]),
            models.Index(fields=["account", "record_type"]),
            models.Index(fields=["account", "owner"]),
        ]
        unique_together = ("account", "date", "service", "region", "resource_id", "record_type")
