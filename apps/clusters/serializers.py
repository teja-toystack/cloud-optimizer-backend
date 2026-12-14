from rest_framework import serializers

from .models import Cluster


class ClusterSerializer(serializers.ModelSerializer):
    namespace_count = serializers.SerializerMethodField()
    has_secret = serializers.SerializerMethodField()
    uses_toystack_dynamo = serializers.SerializerMethodField()
    unsecure_count = serializers.SerializerMethodField()

    class Meta:
        model = Cluster
        fields = (
            "id",
            "kind",
            "display_name",
            "api_server",
            "kubernetes_version",
            "node_count",
            "namespaces",
            "hidden_namespaces",
            "excluded_namespaces",
            "tag",
            "cloud_provider",
            "instance_type",
            "instance_count",
            "instance_region",
            "instance_hourly_usd",
            "activity_days",
            "security_insights",
            "pricing",
            "status",
            "last_error",
            "last_sync_at",
            "created_at",
            "namespace_count",
            "has_secret",
            "uses_toystack_dynamo",
            "unsecure_count",
        )
        read_only_fields = fields

    def get_namespace_count(self, obj) -> int:
        return len(obj.namespaces or [])

    def get_has_secret(self, obj) -> bool:
        return bool(obj.secret_encrypted)

    def get_uses_toystack_dynamo(self, obj) -> bool:
        return obj.uses_toystack_dynamo()

    def get_unsecure_count(self, obj) -> int:
        return sum(1 for item in (obj.security_insights or []) if not item.get("secure"))


class ClusterCreateSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=200)
    kind = serializers.ChoiceField(choices=Cluster.Kind.choices, default=Cluster.Kind.SELF_HOSTED)
    kubeconfig = serializers.CharField(write_only=True)
    tag = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")


class ClusterSettingsSerializer(serializers.Serializer):
    display_name = serializers.CharField(max_length=200, required=False)
    tag = serializers.CharField(max_length=80, required=False, allow_blank=True)
    cloud_provider = serializers.ChoiceField(choices=Cluster.Cloud.choices, required=False, allow_blank=True)
    instance_type = serializers.CharField(max_length=80, required=False, allow_blank=True)
    instance_count = serializers.IntegerField(min_value=0, required=False)
    instance_region = serializers.CharField(max_length=40, required=False, allow_blank=True)
    instance_hourly_usd = serializers.DecimalField(
        max_digits=10, decimal_places=6, required=False, allow_null=True
    )
    excluded_namespaces = serializers.ListField(
        child=serializers.CharField(max_length=80),
        required=False,
    )
    activity_days = serializers.IntegerField(min_value=1, max_value=90, required=False)

    def validate_excluded_namespaces(self, value):
        seen = set()
        out = []
        for raw in value or []:
            name = str(raw).strip().lower()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append(name)
        return out

    def validate_tag(self, value):
        return (value or "").strip()
