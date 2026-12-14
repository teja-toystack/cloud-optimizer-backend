from rest_framework import serializers

from .models import MetricSummary, Resource, ScanJob


class ScanJobSerializer(serializers.ModelSerializer):
    account_id = serializers.UUIDField(source="account.id", read_only=True)

    class Meta:
        model = ScanJob
        fields = (
            "id",
            "account_id",
            "kind",
            "status",
            "progress",
            "progress_message",
            "errors",
            "started_at",
            "finished_at",
            "ai_summary",
            "service_summaries",
            "created_at",
        )


class MetricSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = MetricSummary
        fields = ("metric", "window_days", "avg", "p95", "p99", "max", "datapoints", "unit", "collected_at")


class ResourceSerializer(serializers.ModelSerializer):
    metrics = MetricSummarySerializer(many=True, read_only=True)

    class Meta:
        model = Resource
        fields = (
            "id",
            "provider_resource_id",
            "service",
            "resource_type",
            "region",
            "name",
            "state",
            "tags",
            "attributes",
            "activity",
            "monthly_cost",
            "first_seen_at",
            "last_seen_at",
            "metrics",
        )
