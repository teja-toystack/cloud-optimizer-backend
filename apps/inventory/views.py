from django.db.models import Count
from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.accounts.permissions import HasOrg
from apps.providers.models import CloudAccount

from .models import Resource, ScanJob
from .serializers import ResourceSerializer, ScanJobSerializer
from .services import inventory_summary


class ResourcePagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500


class ScanJobViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ScanJobSerializer
    permission_classes = [HasOrg]
    filterset_fields = ("account", "status", "kind")

    def get_queryset(self):
        return ScanJob.objects.filter(account__organization=self.request.org).select_related("account")


class ResourceViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = ResourceSerializer
    pagination_class = ResourcePagination
    permission_classes = [HasOrg]
    filterset_fields = ("service", "region", "activity", "account")
    search_fields = ("name", "provider_resource_id", "resource_type")
    ordering_fields = ("name", "monthly_cost", "service", "region", "activity")

    def get_queryset(self):
        return (
            Resource.objects.filter(account__organization=self.request.org, deleted_at__isnull=True)
            .select_related("account")
            .prefetch_related("metrics")
        )


@api_view(["GET"])
@permission_classes([HasOrg])
def account_inventory_summary(request, account_id):
    account = CloudAccount.objects.filter(organization=request.org, id=account_id).first()
    if not account:
        return Response({"detail": "Not found."}, status=404)
    latest = ScanJob.objects.filter(account=account).first()
    data = inventory_summary(account)
    data["ai_summary"] = latest.ai_summary if latest else ""
    data["service_summaries"] = latest.service_summaries if latest else {}
    data["last_scan"] = ScanJobSerializer(latest).data if latest else None
    return Response(data)


@api_view(["GET"])
@permission_classes([HasOrg])
def inventory_by_service(request, account_id):
    account = CloudAccount.objects.filter(organization=request.org, id=account_id).first()
    if not account:
        return Response({"detail": "Not found."}, status=404)
    latest = ScanJob.objects.filter(account=account).first()
    summaries = (latest.service_summaries if latest else {}) or {}
    qs = Resource.objects.filter(account=account, deleted_at__isnull=True)
    by_activity_rows = qs.values("service", "activity").annotate(count=Count("id"))
    by_service: dict[str, dict[str, int]] = {}
    totals: dict[str, int] = {}
    for row in by_activity_rows:
        service = row["service"]
        by_service.setdefault(service, {})[row["activity"]] = row["count"]
        totals[service] = totals.get(service, 0) + row["count"]
    groups = []
    for service, count in sorted(totals.items(), key=lambda item: item[1], reverse=True):
        groups.append(
            {
                "service": service,
                "count": count,
                "by_activity": by_service.get(service, {}),
                "ai_summary": summaries.get(service) or summaries.get(service.upper()) or "",
            }
        )
    return Response({"results": groups, "ai_summary": latest.ai_summary if latest else ""})


@api_view(["GET"])
@permission_classes([HasOrg])
def dashboard(request):
    accounts = CloudAccount.objects.filter(organization=request.org).exclude(status=CloudAccount.Status.DISABLED)
    resources = Resource.objects.filter(account__in=accounts, deleted_at__isnull=True)
    by_activity = {row["activity"]: row["count"] for row in resources.values("activity").annotate(count=Count("id"))}
    return Response(
        {
            "accounts": accounts.count(),
            "resources": resources.count(),
            "by_activity": by_activity,
        }
    )
