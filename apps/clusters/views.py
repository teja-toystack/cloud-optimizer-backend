from datetime import date
from pathlib import Path

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.accounts.permissions import HasOrg, IsOwnerOrAdmin
from apps.audit.models import AuditLog
from cloud.k8s.reader import is_hidden_namespace, parse_kubeconfig
from cloud.secrets import decrypt_secret, encrypt_secret

from cloud.k8s.namespace_cost import allocate_namespace_costs, cluster_compute_cost, hours_between, resolve_hourly_usd

from .enrich import enrich_namespaces
from .models import Cluster
from .serializers import ClusterCreateSerializer, ClusterSerializer, ClusterSettingsSerializer

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "cloud" / "k8s" / "onboarding" / "readonly-clusterrole.yaml"


def _apply_snapshot(cluster: Cluster, snapshot: dict) -> Cluster:
    cluster.api_server = snapshot.get("api_server") or cluster.api_server
    cluster.kubernetes_version = snapshot.get("kubernetes_version") or ""
    cluster.node_count = int(snapshot.get("node_count") or 0)
    cluster.namespaces = snapshot.get("namespaces") or []
    cluster.hidden_namespaces = snapshot.get("hidden") or []
    cluster.security_insights = snapshot.get("security_insights") or []
    cluster.pricing = snapshot.get("pricing") or cluster.pricing or {}
    cluster.status = Cluster.Status.CONNECTED
    cluster.last_error = snapshot.get("dynamo_error") or ""
    cluster.last_sync_at = timezone.now()
    cluster.save(
        update_fields=[
            "api_server",
            "kubernetes_version",
            "node_count",
            "namespaces",
            "hidden_namespaces",
            "security_insights",
            "pricing",
            "status",
            "last_error",
            "last_sync_at",
        ]
    )
    return cluster


def _sync_cluster(cluster: Cluster, kubeconfig: str, start=None, end=None) -> Cluster:
    snapshot = enrich_namespaces(cluster, kubeconfig, start=start, end=end)
    return _apply_snapshot(cluster, snapshot)


def _kubeconfig(cluster: Cluster) -> str:
    secret = decrypt_secret(cluster.secret_encrypted) or {}
    return secret.get("kubeconfig") or ""


def _range(request) -> tuple[date, date]:
    today = date.today()
    start = request.query_params.get("from") or request.data.get("from")
    end = request.query_params.get("to") or request.data.get("to")
    try:
        start_d = date.fromisoformat(str(start)[:10]) if start else today
    except ValueError:
        start_d = today
    try:
        end_d = date.fromisoformat(str(end)[:10]) if end else today
    except ValueError:
        end_d = today
    if end_d < start_d:
        start_d, end_d = end_d, start_d
    return start_d, end_d


@api_view(["GET"])
@permission_classes([AllowAny])
def readonly_clusterrole_template(_request):
    response = HttpResponse(TEMPLATE_PATH.read_text(), content_type="application/x-yaml")
    response["Content-Disposition"] = 'attachment; filename="multicloudops-readonly-clusterrole.yaml"'
    return response


class ClusterViewSet(viewsets.ModelViewSet):
    serializer_class = ClusterSerializer
    permission_classes = [HasOrg]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = Cluster.objects.filter(organization=self.request.org)
        if self.action == "list":
            return qs.exclude(status=Cluster.Status.DISABLED)
        return qs

    def get_permissions(self):
        if self.action in {"create", "partial_update", "destroy"}:
            return [HasOrg(), IsOwnerOrAdmin()]
        return [HasOrg()]

    def create(self, request, *args, **kwargs):
        serializer = ClusterCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        kubeconfig = serializer.validated_data["kubeconfig"]
        try:
            parse_kubeconfig(kubeconfig)
        except ValueError as exc:
            return Response({"detail": str(exc)}, status=400)
        cluster = Cluster.objects.create(
            organization=request.org,
            kind=serializer.validated_data["kind"],
            display_name=serializer.validated_data["display_name"],
            tag=serializer.validated_data.get("tag") or "",
            secret_encrypted=encrypt_secret({"kubeconfig": kubeconfig}),
            created_by=request.user,
        )
        try:
            _sync_cluster(cluster, kubeconfig)
        except Exception as exc:
            cluster.status = Cluster.Status.ERROR
            cluster.last_error = str(exc)[:500]
            cluster.save(update_fields=["status", "last_error"])
            return Response(ClusterSerializer(cluster).data, status=status.HTTP_201_CREATED)
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="cluster.created",
            target=str(cluster.id),
            details={"kind": cluster.kind, "display_name": cluster.display_name, "tag": cluster.tag},
        )
        return Response(ClusterSerializer(cluster).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        cluster = self.get_object()
        serializer = ClusterSettingsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        fields = []
        for key in (
            "display_name",
            "tag",
            "cloud_provider",
            "instance_type",
            "instance_count",
            "instance_region",
            "instance_hourly_usd",
            "excluded_namespaces",
            "activity_days",
        ):
            if key in data:
                setattr(cluster, key, data[key])
                fields.append(key)
        if "excluded_namespaces" in fields:
            extra = cluster.extra_hidden()
            kept, dropped = [], []
            for row in cluster.namespaces or []:
                name = row.get("name") or ""
                if is_hidden_namespace(name, extra):
                    dropped.append(name)
                else:
                    kept.append(row)
            cluster.namespaces = kept
            cluster.hidden_namespaces = sorted(set(cluster.hidden_namespaces or []) | set(dropped))
            fields.extend(["namespaces", "hidden_namespaces"])
        if fields:
            cluster.save(update_fields=fields)
            details = {}
            for key in fields:
                if key not in data:
                    continue
                value = data[key]
                if key == "excluded_namespaces":
                    details[key] = len(value)
                else:
                    details[key] = str(value) if value is not None else ""
            AuditLog.objects.create(
                organization=request.org,
                user=request.user,
                action="cluster.settings",
                target=str(cluster.id),
                details=details,
            )
        return Response(ClusterSerializer(cluster).data)

    def destroy(self, request, *args, **kwargs):
        cluster = self.get_object()
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="cluster.deleted",
            target=str(cluster.id),
            details={"display_name": cluster.display_name},
        )
        cluster.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"])
    def refresh(self, request, pk=None):
        cluster = self.get_object()
        kubeconfig = _kubeconfig(cluster)
        if not kubeconfig:
            return Response({"detail": "No kubeconfig stored for this cluster."}, status=400)
        start, end = _range(request)
        try:
            _sync_cluster(cluster, kubeconfig, start=start, end=end)
        except Exception as exc:
            cluster.status = Cluster.Status.ERROR
            cluster.last_error = str(exc)[:500]
            cluster.save(update_fields=["status", "last_error"])
            return Response(ClusterSerializer(cluster).data, status=502)
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="cluster.synced",
            target=str(cluster.id),
            details={"namespaces": len(cluster.namespaces or [])},
        )
        return Response(ClusterSerializer(cluster).data)

    @action(detail=True, methods=["get"])
    def usage(self, request, pk=None):
        cluster = self.get_object()
        start, end = _range(request)
        hours = hours_between(start, end)
        hourly, source = resolve_hourly_usd(cluster)
        count = cluster.effective_instance_count()
        compute = cluster_compute_cost(hourly, count, hours)
        priced = allocate_namespace_costs(list(cluster.namespaces or []), compute, hours)
        data = ClusterSerializer(cluster).data
        data["namespaces"] = priced
        data["pricing"] = {
            **(cluster.pricing or {}),
            "hourly_usd": hourly,
            "instance_count": count,
            "hours": hours,
            "cluster_compute_usd": compute,
            "source": source,
            "from": start.isoformat(),
            "to": end.isoformat(),
        }
        data["from"] = start.isoformat()
        data["to"] = end.isoformat()
        return Response(data)

    @action(detail=False, methods=["get"], url_path="security-insights")
    def security_insights(self, request):
        rows = []
        for cluster in self.get_queryset():
            for item in cluster.security_insights or []:
                rows.append(
                    {
                        **item,
                        "cluster_id": str(cluster.id),
                        "cluster_name": cluster.display_name,
                    }
                )
        unsecure = [row for row in rows if not row.get("secure")]
        return Response({"results": rows, "unsecure": unsecure, "unsecure_count": len(unsecure)})
