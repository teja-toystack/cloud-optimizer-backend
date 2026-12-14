from django.db.models import Count, Sum
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework import serializers

from apps.accounts.permissions import CanWriteRecommendations, HasOrg

from .models import Recommendation


class RecommendationSerializer(serializers.ModelSerializer):
    resource_name = serializers.CharField(source="resource.name", read_only=True, allow_null=True)
    account_name = serializers.CharField(source="account.display_name", read_only=True)
    provider = serializers.CharField(source="account.provider", read_only=True)

    class Meta:
        model = Recommendation
        fields = (
            "id",
            "account",
            "account_name",
            "provider",
            "resource",
            "resource_name",
            "rule_id",
            "category",
            "title",
            "current_config",
            "suggested_config",
            "current_monthly_cost",
            "estimated_monthly_cost",
            "estimated_monthly_savings",
            "confidence",
            "severity",
            "evidence",
            "ai_explanation",
            "ai_risks",
            "ai_steps",
            "status",
            "dismissed_reason",
            "created_at",
            "updated_at",
        )
        read_only_fields = [f for f in fields if f not in {"status", "dismissed_reason"}]


class RecommendationViewSet(viewsets.ModelViewSet):
    serializer_class = RecommendationSerializer
    permission_classes = [HasOrg]
    http_method_names = ["get", "patch"]
    filterset_fields = ("account", "category", "status", "rule_id")
    ordering_fields = ("estimated_monthly_savings", "created_at", "severity")

    def get_queryset(self):
        return Recommendation.objects.filter(account__organization=self.request.org).select_related(
            "account", "resource"
        )

    def get_permissions(self):
        if self.action in {"partial_update", "update"}:
            return [HasOrg(), CanWriteRecommendations()]
        return [HasOrg()]

    @action(detail=False, methods=["get"])
    def summary(self, request):
        qs = self.filter_queryset(self.get_queryset()).filter(status=Recommendation.Status.OPEN)
        return Response(
            {
                "count": qs.count(),
                "estimated_monthly_savings": str(qs.aggregate(total=Sum("estimated_monthly_savings"))["total"] or 0),
                "by_category": list(
                    qs.values("category").annotate(
                        count=Count("id"), savings=Sum("estimated_monthly_savings")
                    )
                ),
            }
        )
