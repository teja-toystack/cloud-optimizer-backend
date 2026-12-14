from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth, TruncWeek, TruncYear
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.permissions import HasOrg, IsOwnerOrAdmin
from apps.inventory.models import Resource
from apps.ownership.allocate import allocate_costs
from apps.ownership.engine import assign_owners
from apps.ownership.models import ResourceOwnership
from apps.providers.models import CloudAccount

from .models import CostRecord

GRAINS = {"day", "week", "month", "year"}


def _sum(qs) -> Decimal:
    return qs.aggregate(total=Sum("amount"))["total"] or Decimal("0")


def _credits_by_service(credit_qs, applied: Decimal) -> list[dict]:
    rows = list(credit_qs.values("service").annotate(total=Sum("amount")))
    rows.sort(key=lambda row: abs(row["total"] or Decimal("0")), reverse=True)
    out = []
    for row in rows:
        amount = abs(row["total"] or Decimal("0"))
        if amount == 0:
            continue
        share = int(round((amount / applied) * 100)) if applied > 0 else 0
        out.append({"service": row["service"] or "Unspecified", "total": str(amount), "share_pct": share})
    return out


def _abs_period(rows: list[dict]) -> list[dict]:
    cleaned = []
    for row in rows:
        amount = abs(Decimal(str(row.get("total") or 0)))
        if amount == 0:
            continue
        cleaned.append({**row, "total": str(amount)})
    return cleaned


def _iso(value) -> str:
    if hasattr(value, "date"):
        value = value.date()
    return value.isoformat() if hasattr(value, "isoformat") else str(value)[:10]


def _by_period(usage_qs, grain: str):
    if grain == "week":
        rows = (
            usage_qs.annotate(period=TruncWeek("date"))
            .values("period")
            .annotate(total=Sum("amount"))
            .order_by("period")
        )
        return [{"period": _iso(row["period"]), "label": f"Week of {_iso(row['period'])}", "total": str(row["total"])} for row in rows]
    if grain == "month":
        rows = (
            usage_qs.annotate(period=TruncMonth("date"))
            .values("period")
            .annotate(total=Sum("amount"))
            .order_by("period")
        )
        return [{"period": _iso(row["period"])[:7], "label": _iso(row["period"])[:7], "total": str(row["total"])} for row in rows]
    if grain == "year":
        rows = (
            usage_qs.annotate(period=TruncYear("date"))
            .values("period")
            .annotate(total=Sum("amount"))
            .order_by("period")
        )
        return [{"period": _iso(row["period"])[:4], "label": _iso(row["period"])[:4], "total": str(row["total"])} for row in rows]

    daily = list(usage_qs.values("date").annotate(total=Sum("amount")).order_by("date"))
    return [{"period": row["date"].isoformat(), "label": row["date"].isoformat(), "total": str(row["total"])} for row in daily]


@api_view(["GET"])
@permission_classes([HasOrg])
def cost_summary_view(request):
    account_id = request.query_params.get("account")
    accounts = CloudAccount.objects.filter(organization=request.org)
    if account_id:
        accounts = accounts.filter(id=account_id)
        if not accounts.exists():
            return Response({"detail": "Not found."}, status=404)
    end = date.fromisoformat(request.query_params["to"]) if request.query_params.get("to") else date.today()
    start = (
        date.fromisoformat(request.query_params["from"])
        if request.query_params.get("from")
        else end - timedelta(days=90)
    )
    if start > end:
        start, end = end, start
    grain = request.query_params.get("grain") or "day"
    if grain not in GRAINS:
        grain = "week" if (end - start).days > 45 else "day"

    qs = CostRecord.objects.filter(account__in=accounts, date__gte=start, date__lte=end)
    usage = _sum(qs.filter(record_type="Usage"))
    credits = _sum(qs.filter(record_type="Credit"))
    refunds = _sum(qs.filter(record_type="Refund"))
    tax = _sum(qs.filter(record_type="Tax"))
    net = _sum(qs)
    credits_applied = abs(credits)
    providers = set(accounts.values_list("provider", flat=True))
    cloud = "Azure" if providers == {"azure"} else "AWS" if providers == {"aws"} else "multi-cloud"
    if credits_applied > 0 and credits_applied >= usage * Decimal("0.95"):
        funding = "credits"
        funding_label = f"This period was covered by {cloud} credits"
    elif credits_applied > 0:
        funding = "mixed"
        funding_label = f"Part billed spend, part {cloud} credits"
    else:
        funding = "cash"
        funding_label = "Billed spend (no credits applied in this period)"
    currency = qs.values_list("currency", flat=True).first() or request.org.reporting_currency
    usage_qs = qs.filter(record_type="Usage")
    credit_qs = qs.filter(record_type="Credit")
    credits_by_service = _credits_by_service(credit_qs, credits_applied)
    credits_by_period = _abs_period(_by_period(credit_qs, grain))
    by_resource = list(
        usage_qs.exclude(resource_id="")
        .values("resource_id", "service")
        .annotate(total=Sum("amount"))
        .order_by("-total")[:15]
    )
    by_account = [
        {
            "account_id": str(row["account_id"]),
            "account": row["account__display_name"],
            "provider": row["account__provider"],
            "currency": row["currency"],
            "total": str(row["total"]),
        }
        for row in usage_qs.values("account_id", "account__display_name", "account__provider", "currency")
        .annotate(total=Sum("amount"))
        .order_by("-total")
    ]
    allocated = allocate_costs(accounts, start, end)
    person = (request.query_params.get("user") or "").strip()
    user_services = allocated["user_services"]
    user_resources = allocated["user_resources"]
    user_period = []
    if person:
        user_services = [row for row in user_services if row["user"] == person]
        user_resources = [row for row in user_resources if row["user"] == person]
        person_ids = {row["resource_id"] for row in user_resources}
        person_qs = usage_qs.filter(resource_id__in=person_ids) if person_ids else usage_qs.none()
        user_period = _by_period(person_qs, grain)
    totals_by_currency = [
        {"currency": row["currency"], "total": str(row["total"])}
        for row in usage_qs.values("currency").annotate(total=Sum("amount")).order_by("-total")
    ]
    return Response(
        {
            "total": str(net),
            "usage": str(usage),
            "credits": str(credits),
            "credits_applied": str(credits_applied),
            "credits_by_service": credits_by_service,
            "credits_by_period": credits_by_period,
            "refunds": str(refunds),
            "tax": str(tax),
            "net": str(net),
            "funding": funding,
            "funding_label": funding_label,
            "currency": currency,
            "from": start,
            "to": end,
            "grain": grain,
            "grain_note": "",
            "by_user": allocated["by_user"],
            "by_user_assigned": allocated["by_user_assigned"],
            "by_team": allocated["by_team"],
            "unowned": allocated["unowned"],
            "confidence": allocated["confidence"],
            "shared_split": allocated["shared_split"],
            "ownership_hint": allocated.get("ownership_hint") or "",
            "user_services": user_services,
            "user_resources": user_resources,
            "user_period": user_period,
            "by_account": by_account,
            "by_service": list(usage_qs.values("service").annotate(total=Sum("amount")).order_by("-total")),
            "by_region": list(usage_qs.values("region").annotate(total=Sum("amount")).order_by("-total")),
            "by_resource": by_resource,
            "by_day": list(usage_qs.values("date").annotate(total=Sum("amount")).order_by("date")),
            "by_period": _by_period(usage_qs, grain),
            "by_record_type": list(qs.values("record_type").annotate(total=Sum("amount")).order_by("record_type")),
            "totals_by_currency": totals_by_currency,
        }
    )


@api_view(["POST"])
@permission_classes([HasOrg, IsOwnerOrAdmin])
def set_cost_owner(request):
    owner = (request.data.get("owner") or "").strip()[:120]
    account_id = request.data.get("account")
    resource_id = (request.data.get("resource_id") or "").strip()
    from_owner = (request.data.get("from_owner") or "").strip()
    if not owner:
        return Response({"detail": "Owner name is required."}, status=400)
    if owner.lower() == "unowned":
        return Response({"detail": "Pick a person or resource name, not Unowned."}, status=400)
    account = CloudAccount.objects.filter(organization=request.org, id=account_id).first()
    if not account:
        return Response({"detail": "Not found."}, status=404)

    rids: list[str] = []
    if resource_id:
        rids = [resource_id]
        match = Resource.objects.filter(
            account=account, deleted_at__isnull=True, provider_resource_id=resource_id
        ).first()
        if not match:
            match = Resource.objects.filter(account=account, deleted_at__isnull=True, name=resource_id).first()
        if not match:
            try:
                match = Resource.objects.filter(account=account, deleted_at__isnull=True, id=resource_id).first()
            except Exception:
                match = None
        if match:
            rids = [match.provider_resource_id]
    elif from_owner:
        if from_owner.lower() == "unowned":
            rids = list(
                ResourceOwnership.objects.filter(account=account, owner="").values_list(
                    "provider_resource_id", flat=True
                )
            )
            owned = set(
                ResourceOwnership.objects.filter(account=account).exclude(owner="").values_list(
                    "provider_resource_id", flat=True
                )
            )
            rids += list(
                Resource.objects.filter(account=account, deleted_at__isnull=True)
                .exclude(provider_resource_id__in=owned)
                .values_list("provider_resource_id", flat=True)
            )
        else:
            rids = list(
                ResourceOwnership.objects.filter(account=account, owner=from_owner).values_list(
                    "provider_resource_id", flat=True
                )
            )
            rids += list(
                Resource.objects.filter(account=account, deleted_at__isnull=True, name=from_owner).values_list(
                    "provider_resource_id", flat=True
                )
            )
        rids = list(dict.fromkeys(rids))
    else:
        return Response({"detail": "Provide resource_id or from_owner."}, status=400)
    if not rids:
        return Response({"detail": "No matching resources to assign."}, status=400)

    updated = assign_owners(account, rids, owner, user=request.user)
    return Response({"ok": True, "updated": updated, "owner": owner})
