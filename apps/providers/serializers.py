from datetime import date

from rest_framework import serializers

from apps.inventory.serializers import ScanJobSerializer
from apps.inventory.services import health_snapshot

from .models import CloudAccount


class CloudAccountSerializer(serializers.ModelSerializer):
    has_secret = serializers.SerializerMethodField()
    latest_scan = serializers.SerializerMethodField()
    health = serializers.SerializerMethodField()

    class Meta:
        model = CloudAccount
        fields = (
            "id",
            "provider",
            "display_name",
            "external_account_id",
            "config",
            "external_id",
            "status",
            "last_error",
            "last_scan_at",
            "created_at",
            "has_secret",
            "latest_scan",
            "health",
        )
        read_only_fields = (
            "id",
            "provider",
            "external_account_id",
            "external_id",
            "status",
            "last_error",
            "last_scan_at",
            "created_at",
            "has_secret",
            "latest_scan",
            "health",
        )

    def get_has_secret(self, obj) -> bool:
        return bool(obj.secret_encrypted)

    def get_latest_scan(self, obj):
        latest = obj.scans.first()
        return ScanJobSerializer(latest).data if latest else None

    def get_health(self, obj):
        request = self.context.get("request")
        start = end = None
        if request:
            try:
                if request.query_params.get("from"):
                    start = date.fromisoformat(request.query_params["from"])
                if request.query_params.get("to"):
                    end = date.fromisoformat(request.query_params["to"])
            except ValueError:
                start = end = None
        return health_snapshot(obj, start=start, end=end)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        config = dict(data.get("config") or {})
        config.pop("secret", None)
        data["config"] = config
        return data


class CloudAccountCreateSerializer(serializers.Serializer):
    provider = serializers.CharField()
    display_name = serializers.CharField(max_length=200)
    config = serializers.DictField(required=False)
    secret = serializers.DictField(required=False, write_only=True)
