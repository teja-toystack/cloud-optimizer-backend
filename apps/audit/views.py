from rest_framework import serializers, viewsets

from apps.accounts.permissions import HasOrg, IsOwnerOrAdmin

from .models import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True, allow_null=True)

    class Meta:
        model = AuditLog
        fields = (
            "id",
            "action",
            "target",
            "user_email",
            "ip_address",
            "details",
            "created_at",
        )


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = AuditLogSerializer
    permission_classes = [HasOrg, IsOwnerOrAdmin]
    filterset_fields = ("action",)

    def get_queryset(self):
        return AuditLog.objects.filter(organization=self.request.org).select_related("user")
