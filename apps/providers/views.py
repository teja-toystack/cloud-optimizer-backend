import secrets
from pathlib import Path

from django.http import HttpResponse
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.accounts.permissions import CanRunScans, HasOrg, IsOwnerOrAdmin
from apps.audit.models import AuditLog
from apps.inventory.models import ScanJob
from apps.inventory.tasks import enqueue_scan
from cloud.registry import build_provider, enabled_provider_classes, get_provider_class
from cloud.secrets import decrypt_secret, encrypt_secret

from .models import CloudAccount
from .serializers import CloudAccountCreateSerializer, CloudAccountSerializer


def _window_args(data) -> tuple[str | None, str | None]:
    start = data.get("from") or None
    end = data.get("to") or None
    return (str(start) if start else None, str(end) if end else None)


def _already_added(org, provider: str, external_id: str, exclude_id=None):
    if not (external_id or "").strip():
        return None
    qs = CloudAccount.objects.filter(
        organization=org,
        provider=provider,
        external_account_id=external_id.strip(),
    ).exclude(status=CloudAccount.Status.DISABLED)
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs.first()

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "cloud" / "aws" / "onboarding" / "readonly-role.yaml"
AZURE_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "cloud" / "azure" / "onboarding" / "readonly-role.json"


@api_view(["GET"])
@permission_classes([HasOrg])
def available_providers(_request):
    items = []
    for key, cls in enabled_provider_classes().items():
        items.append(
            {
                "key": key,
                "display_name": cls.display_name,
                "onboarding_schema": cls.onboarding_schema(),
                "capabilities": cls.capabilities,
            }
        )
    return Response(items)


@api_view(["GET"])
@permission_classes([AllowAny])
def aws_readonly_role_template(_request):
    response = HttpResponse(TEMPLATE_PATH.read_text(), content_type="application/x-yaml")
    response["Content-Disposition"] = 'attachment; filename="readonly-role.yaml"'
    return response


@api_view(["GET"])
@permission_classes([AllowAny])
def azure_readonly_role_template(_request):
    return HttpResponse(AZURE_TEMPLATE_PATH.read_text(), content_type="application/json")


class CloudAccountViewSet(viewsets.ModelViewSet):
    serializer_class = CloudAccountSerializer
    permission_classes = [HasOrg]

    def get_queryset(self):
        qs = CloudAccount.objects.filter(organization=self.request.org)
        if self.action == "list":
            return qs.exclude(status=CloudAccount.Status.DISABLED)
        return qs

    def get_permissions(self):
        if self.action in {"create", "update", "partial_update", "destroy", "test_connection"}:
            return [HasOrg(), IsOwnerOrAdmin()]
        if self.action in {"start_scan", "cancel_scan", "optimize_all"}:
            return [HasOrg(), CanRunScans()]
        return [HasOrg()]

    def create(self, request, *args, **kwargs):
        serializer = CloudAccountCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        provider_key = serializer.validated_data["provider"]
        try:
            cls = get_provider_class(provider_key)
        except KeyError:
            return Response({"detail": f"Provider {provider_key} is not enabled."}, status=400)

        config = dict(serializer.validated_data.get("config") or {})
        config.pop("external_id", None)
        if serializer.validated_data.get("display_name"):
            config.setdefault("display_name", serializer.validated_data["display_name"])

        account = CloudAccount.objects.create(
            organization=request.org,
            provider=provider_key,
            display_name=serializer.validated_data["display_name"],
            config=config,
            secret_encrypted=encrypt_secret(serializer.validated_data.get("secret")),
            external_id=secrets.token_urlsafe(32) if provider_key == "aws" else "",
            created_by=request.user,
        )
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="cloud_account.created",
            target=str(account.id),
            details={"provider": provider_key, "display_name": account.display_name},
        )
        return Response(CloudAccountSerializer(account).data, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        serializer.save()

    def destroy(self, request, *args, **kwargs):
        account = self.get_object()
        typed = request.data.get("confirmation")
        if typed != account.display_name:
            return Response(
                {"detail": "Type the account display name to confirm removal."},
                status=400,
            )
        display_name = account.display_name
        account_id = str(account.id)
        account.delete()
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="cloud_account.removed",
            target=account_id,
            details={"display_name": display_name},
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["get"], url_path="onboarding")
    def onboarding(self, request, pk=None):
        account = self.get_object()
        cls = get_provider_class(account.provider)
        return Response(
            cls.onboarding_instructions(
                {"external_id": account.external_id, "account_id": str(account.id)}
            )
        )

    @action(detail=True, methods=["post"], url_path="test-connection")
    def test_connection(self, request, pk=None):
        account = self.get_object()
        config = dict(account.config)
        updated = False
        for key in ("role_arn", "tenant_id", "subscription_id", "client_id"):
            value = request.data.get(key)
            if value:
                config[key] = value
                updated = True
        if updated:
            account.config = config
            account.save(update_fields=["config"])
        if request.data.get("client_secret"):
            secret = decrypt_secret(account.secret_encrypted) or {}
            secret["client_id"] = request.data.get("client_id") or config.get("client_id") or secret.get("client_id")
            secret["client_secret"] = request.data["client_secret"]
            account.secret_encrypted = encrypt_secret(secret)
            account.save(update_fields=["secret_encrypted"])
        try:
            provider = build_provider(account)
            result = provider.test_connection()
        except Exception as exc:
            account.status = CloudAccount.Status.ERROR
            account.last_error = str(exc)
            account.save(update_fields=["status", "last_error"])
            return Response({"ok": False, "message": str(exc)}, status=400)

        duplicate = _already_added(request.org, account.provider, result.account_id, exclude_id=account.id)
        if duplicate:
            return Response(
                {
                    "ok": False,
                    "message": f"You already added this account as “{duplicate.display_name}”.",
                },
                status=400,
            )

        account.external_account_id = result.account_id
        account.last_error = "" if result.ok else result.message
        account.status = CloudAccount.Status.CONNECTED if result.ok else CloudAccount.Status.ERROR
        account.save(update_fields=["external_account_id", "last_error", "status"])
        return Response(
            {
                "ok": result.ok,
                "account_id": result.account_id,
                "message": result.message,
                "missing_permissions": result.missing_permissions,
            }
        )

    @action(detail=True, methods=["post"], url_path="scans")
    def start_scan(self, request, pk=None):
        account = self.get_object()
        kind = request.data.get("kind") or ScanJob.Kind.FULL
        if kind not in ScanJob.Kind.values:
            return Response({"detail": "Invalid scan kind."}, status=400)
        start, end = _window_args(request.data)
        scan = ScanJob.objects.create(
            account=account,
            kind=kind,
            triggered_by=request.user,
            progress_message="Waiting for the scan worker…",
        )
        enqueue_scan(str(scan.id), start, end)
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="scan.started",
            target=str(scan.id),
            details={"account": str(account.id), "kind": kind, "from": start, "to": end},
        )
        return Response({"id": scan.id, "status": scan.status}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["post"], url_path="cancel-scan")
    def cancel_scan(self, request, pk=None):
        account = self.get_object()
        scan = (
            account.scans.filter(status__in=[ScanJob.Status.QUEUED, ScanJob.Status.RUNNING])
            .order_by("-created_at")
            .first()
        )
        if not scan:
            return Response({"detail": "No running scan to stop."}, status=400)
        scan.status = ScanJob.Status.CANCELLED
        scan.finished_at = timezone.now()
        scan.progress_message = "Stopped"
        scan.save(update_fields=["status", "finished_at", "progress_message"])
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="scan.stopped",
            target=str(scan.id),
            details={"account": str(account.id)},
        )
        return Response({"id": scan.id, "status": scan.status})

    @action(detail=False, methods=["post"], url_path="optimize-all")
    def optimize_all(self, request):
        accounts = self.get_queryset().filter(status=CloudAccount.Status.CONNECTED)
        start, end = _window_args(request.data)
        scans = []
        for account in accounts:
            scan = ScanJob.objects.create(
                account=account,
                kind=ScanJob.Kind.FULL,
                triggered_by=request.user,
                progress_message="Waiting for the scan worker…",
            )
            enqueue_scan(str(scan.id), start, end)
            scans.append({"account": str(account.id), "scan": str(scan.id)})
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="scan.central_started",
            target="all",
            details={"count": len(scans), "from": start, "to": end},
        )
        return Response({"scans": scans}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=["get"], url_path="report")
    def report(self, request, pk=None):
        from apps.inventory.report import build_account_report

        account = self.get_object()
        payload = build_account_report(account)
        response = HttpResponse(payload, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{account.display_name}-optimizer-report.pdf"'
        return response

    @action(detail=False, methods=["get"], url_path="central-report")
    def central_report(self, request):
        from apps.inventory.report import build_central_report

        accounts = self.get_queryset().filter(status=CloudAccount.Status.CONNECTED)
        payload = build_central_report(accounts)
        response = HttpResponse(payload, content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="cloud-optimizer-central-report.pdf"'
        return response
