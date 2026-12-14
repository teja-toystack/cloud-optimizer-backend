from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from django.db.models import Count, Sum

from apps.costs.models import CostRecord
from apps.recommendations.models import Recommendation
from cloud.base import DiscoveredResource, MetricStats

from .models import MetricSummary, Resource, ScanJob


class ScanCancelled(Exception):
    """Raised when a user stops a scan that is still running."""


def abort_if_cancelled(scan: ScanJob) -> None:
    scan.refresh_from_db(fields=["status"])
    if scan.status == ScanJob.Status.CANCELLED:
        raise ScanCancelled()


def update_progress(scan: ScanJob, progress: int, message: str) -> None:
    abort_if_cancelled(scan)
    scan.progress = progress
    scan.progress_message = message
    scan.save(update_fields=["progress", "progress_message"])


def upsert_resource(account, discovered: DiscoveredResource, now) -> Resource:
    defaults = {
        "service": discovered.service,
        "resource_type": discovered.resource_type,
        "region": discovered.region,
        "name": discovered.name,
        "state": discovered.state,
        "tags": discovered.tags,
        "attributes": discovered.attributes,
        "last_seen_at": now,
        "deleted_at": None,
    }
    resource, _created = Resource.objects.update_or_create(
        account=account,
        provider_resource_id=discovered.provider_resource_id,
        defaults=defaults,
        create_defaults={**defaults, "first_seen_at": now},
    )
    return resource


def store_metrics(resource: Resource, stats: list[MetricStats], window_days: int, now) -> dict[str, MetricSummary]:
    stored: dict[str, MetricSummary] = {}
    for item in stats:
        obj, _ = MetricSummary.objects.update_or_create(
            resource=resource,
            metric=item.metric,
            window_days=window_days,
            defaults={
                "avg": item.avg,
                "p95": item.p95,
                "p99": item.p99,
                "max": item.max,
                "datapoints": item.datapoints,
                "unit": item.unit,
                "collected_at": now,
            },
        )
        stored[item.metric] = obj
    return stored


def classify_activity(resource: Resource, metrics: dict[str, MetricSummary]) -> str:
    """Decide activity from CPU, memory, storage I/O, requests, and CloudTrail."""
    if resource.service in {"ebs", "disk"} and resource.state in {"available", "unattached"}:
        return Resource.Activity.ORPHANED
    if resource.service in {"eip", "publicip"} and resource.state == "unassociated":
        return Resource.Activity.ORPHANED
    if resource.state == "stopped":
        return Resource.Activity.STOPPED
    if resource.service in {"eip", "publicip"}:
        return Resource.Activity.ACTIVE

    cpu = metrics.get("cpu")
    mem = metrics.get("memory")
    iops = metrics.get("iops")
    requests = metrics.get("requests")
    min_points = 24

    if resource.service in {"ec2", "rds", "vm", "sql"}:
        if not cpu or cpu.datapoints < min_points or cpu.p95 is None:
            return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)
        mem_hot = bool(mem and mem.p95 is not None and mem.p95 >= 70)
        if cpu.p95 < 5 and not mem_hot:
            return _upgrade_with_trail(resource, Resource.Activity.IDLE)
        if cpu.p95 < 40 and (cpu.max is None or cpu.max < 60) and not mem_hot:
            return Resource.Activity.UNDERUTILIZED
        return Resource.Activity.ACTIVE

    if resource.service in {"ebs", "disk"}:
        if not iops or iops.datapoints < min_points or iops.avg is None:
            return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)
        if iops.avg < 1:
            return _upgrade_with_trail(resource, Resource.Activity.IDLE)
        if iops.avg < 20:
            return Resource.Activity.UNDERUTILIZED
        return Resource.Activity.ACTIVE

    if resource.service == "bedrock":
        attrs = resource.attributes or {}
        try:
            invokes = int(attrs.get("invocations") or 0)
        except (TypeError, ValueError):
            invokes = 0
        if invokes > 0 or (requests and requests.datapoints >= 1 and (requests.max or requests.avg or 0) > 0):
            return Resource.Activity.ACTIVE
        return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)

    if resource.service == "s3":
        verdict = _classify_s3(resource, metrics, requests)
        return _upgrade_with_trail(resource, verdict)

    if resource.service == "cloudfront":
        verdict = _classify_requests(requests)
        return _upgrade_with_trail(resource, verdict)

    if resource.service in {"lambda", "elb", "function", "storage", "lb", "containerregistry", "dynamodb", "nat"}:
        storage = metrics.get("storage")
        objects = metrics.get("objects")
        size_val = (storage.max if storage and storage.max is not None else (storage.avg if storage else 0)) or 0
        obj_val = (objects.max if objects and objects.max is not None else (objects.avg if objects else 0)) or 0
        if requests and requests.datapoints >= 1:
            peak = requests.max if requests.max is not None else requests.avg or 0
            avg = requests.avg or 0
            if peak <= 0 and avg <= 0:
                return _upgrade_with_trail(resource, Resource.Activity.IDLE)
            if avg < 1:
                return Resource.Activity.UNDERUTILIZED
            return Resource.Activity.ACTIVE
        if storage and storage.datapoints:
            if size_val <= 0 and obj_val <= 0:
                return _upgrade_with_trail(resource, Resource.Activity.IDLE)
            return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)
        return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)

    return _upgrade_with_trail(resource, Resource.Activity.UNKNOWN)


def _classify_s3(resource: Resource, metrics: dict[str, MetricSummary], requests) -> str:
    attrs = getattr(resource, "attributes", None) or {}
    delivery = attrs.get("delivery") or "s3_alone"
    try:
        cf_requests = float(attrs.get("cloudfront_requests") or 0)
    except (TypeError, ValueError):
        cf_requests = 0
    if requests and requests.datapoints >= 1:
        peak = requests.max if requests.max is not None else requests.avg or 0
        avg = requests.avg or 0
        if (peak or 0) > 0 or (avg or 0) > 0:
            return Resource.Activity.ACTIVE
    if delivery == "s3_with_cloudfront":
        return Resource.Activity.ACTIVE if cf_requests > 0 else Resource.Activity.IDLE
    last_mod = _parse_iso(attrs.get("last_modified_at"))
    if last_mod and (datetime.now(timezone.utc) - last_mod).days <= 30:
        return Resource.Activity.ACTIVE
    storage = metrics.get("storage")
    objects = metrics.get("objects")
    size_val = (storage.max if storage and storage.max is not None else (storage.avg if storage else 0)) or 0
    obj_val = (objects.max if objects and objects.max is not None else (objects.avg if objects else 0)) or 0
    if storage and storage.datapoints and size_val <= 0 and obj_val <= 0:
        return Resource.Activity.IDLE
    if objects and objects.datapoints and obj_val <= 0 and size_val <= 0:
        return Resource.Activity.IDLE
    return Resource.Activity.UNKNOWN


def _classify_requests(requests) -> str:
    if not requests or requests.datapoints < 1:
        return Resource.Activity.UNKNOWN
    peak = requests.max if requests.max is not None else requests.avg or 0
    avg = requests.avg or 0
    if (peak or 0) > 0 or (avg or 0) > 0:
        return Resource.Activity.ACTIVE
    return Resource.Activity.IDLE


def _upgrade_with_trail(resource, verdict: str) -> str:
    if verdict in {Resource.Activity.ORPHANED, Resource.Activity.STOPPED, Resource.Activity.ACTIVE, Resource.Activity.UNDERUTILIZED}:
        return verdict
    attrs = getattr(resource, "attributes", None) or {}
    stamp = _parse_iso(attrs.get("last_trail_at"))
    if stamp and (datetime.now(timezone.utc) - stamp).days <= 30:
        return Resource.Activity.ACTIVE
    return verdict


def _parse_iso(value) -> datetime | None:
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp


def sync_costs(account, provider, start: date, end: date) -> None:
    lines = list(provider.get_costs(start, end))
    CostRecord.objects.filter(account=account, date__gte=start, date__lt=end).delete()
    CostRecord.objects.bulk_create(
        [
            CostRecord(
                account=account,
                date=line.date,
                service=line.service[:120],
                region=(line.region or "")[:50],
                resource_id=(line.resource_id or "")[:500],
                amount=Decimal(str(line.amount)),
                currency=(line.currency or "USD")[:3],
                record_type=line.record_type or "Usage",
                owner=(line.owner or "")[:120],
            )
            for line in lines
        ],
        batch_size=500,
        ignore_conflicts=True,
    )


_METERED_SERVICES = {
    "storage",
    "function",
    "appservice",
    "cosmos",
    "dns",
    "servicebus",
    "s3",
    "lambda",
    "dynamodb",
    "bedrock",
    "cloudfront",
}

_COST_SPLIT = (
    ("s3", ("amazon simple storage service",), "size_bytes"),
    ("storage", ("storage",), "size_bytes"),
    ("rds", ("amazon relational database service",), "storage_gb"),
    ("ebs", ("amazon elastic block store",), "size_gb"),
    ("dynamodb", ("amazon dynamodb",), "size_bytes"),
    ("lambda", ("aws lambda",), "requests"),
    ("elb", ("elastic load balancing",), "requests"),
    ("bedrock", ("amazon bedrock", "anthropic", "claude"), "invocations"),
    ("disk", ("premium ssd", "standard ssd", "standard hdd", "disks"), "size_gb"),
)
_BILLABLE_SERVICES = {
    "vm",
    "vmss",
    "sql",
    "disk",
    "snapshot",
    "storage",
    "publicip",
    "lb",
    "nat",
    "bastion",
    "firewall",
    "vpn",
    "privateendpoint",
    "appservice",
    "appserviceplan",
    "function",
    "cosmos",
    "redis",
    "aks",
    "aci",
    "containerapp",
    "logicapp",
    "cdn",
    "eventhub",
    "servicebus",
    "apim",
    "search",
    "loganalytics",
    "backup",
    "databricks",
    "synapse",
    "ml",
    "datafactory",
    "cognitive",
    "iothub",
    "appinsights",
    "keyvault",
    "containerregistry",
}


def apply_owners(account) -> int:
    from apps.ownership.engine import refresh_ownership

    return refresh_ownership(account)


def apply_spend_signals(account) -> None:
    """When CPU/request metrics are missing, treat Cost Management spend as utilization."""
    end = date.today()
    start = end - timedelta(days=30)
    usage = CostRecord.objects.filter(account=account, date__gte=start, date__lte=end, record_type="Usage")
    if not usage.exists():
        return
    rows = usage.values("resource_id", "service", "region").annotate(total=Sum("amount"))
    by_id: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    by_name: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    by_rg: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for row in rows:
        total = row["total"] or Decimal("0")
        rid = (row["resource_id"] or "").strip().lower()
        if rid:
            by_id[rid] += total
            by_name[rid.rstrip("/").split("/")[-1]] += total
            parts = rid.split("/")
            if "resourcegroups" in parts:
                idx = parts.index("resourcegroups")
                if idx + 1 < len(parts):
                    by_rg[parts[idx + 1]] += total
        else:
            by_rg[(row["region"] or "").lower()] += total
    resource_level = bool(by_id)
    for resource in Resource.objects.filter(account=account, deleted_at__isnull=True):
        key = (resource.provider_resource_id or "").lower()
        spend = by_id.get(key)
        if spend is None:
            spend = by_name.get((resource.name or "").lower())
        rg = str((resource.attributes or {}).get("resource_group") or "").lower()
        rg_amount = by_rg.get(rg) if rg else None
        fields = []
        if spend and spend > 0 and resource.monthly_cost is None:
            resource.monthly_cost = spend
            fields.append("monthly_cost")
        if resource.activity == Resource.Activity.UNKNOWN:
            if spend and spend > 0 and resource.service in _METERED_SERVICES:
                resource.activity = Resource.Activity.ACTIVE
                fields.append("activity")
            elif resource_level and resource.service in _BILLABLE_SERVICES and (not spend or spend <= 0):
                resource.activity = Resource.Activity.IDLE
                fields.append("activity")
            elif rg_amount and rg_amount > 0 and resource.service in _METERED_SERVICES:
                resource.activity = Resource.Activity.ACTIVE
                fields.append("activity")
        if fields:
            resource.save(update_fields=fields)
    _split_service_spend(account, usage)


def _metric_weight(resource: Resource, metric_name: str) -> float:
    row = resource.metrics.filter(metric=metric_name).order_by("-window_days").first()
    if not row:
        return 0.0
    if row.avg is not None and row.datapoints:
        return float(row.avg) * max(int(row.datapoints), 1)
    return float(row.max or row.avg or 0)


def _resource_weight(resource: Resource, key: str) -> float:
    attrs = resource.attributes or {}
    raw = attrs.get(key)
    if raw not in (None, "", 0, "0"):
        try:
            return float(raw)
        except (TypeError, ValueError):
            pass
    if key in {"requests", "invocations"}:
        if key == "invocations":
            try:
                return float(attrs.get("invocations") or 0)
            except (TypeError, ValueError):
                pass
        return _metric_weight(resource, "requests")
    if key == "size_bytes":
        return _metric_weight(resource, "storage")
    if key == "size_gb" and attrs.get("size_bytes"):
        return float(attrs["size_bytes"]) / (1024 * 1024 * 1024)
    return 0.0


def _split_service_spend(account, usage) -> None:
    totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for row in usage.values("service").annotate(total=Sum("amount")):
        totals[(row["service"] or "").lower()] = row["total"] or Decimal("0")
    resources = list(Resource.objects.filter(account=account, deleted_at__isnull=True).prefetch_related("metrics"))
    for service_key, needles, weight_key in _COST_SPLIT:
        spend = Decimal("0")
        for name, amount in totals.items():
            if any(needle in name for needle in needles):
                spend += amount
        if spend <= 0:
            continue
        group = [item for item in resources if item.service == service_key]
        if not group:
            continue
        weights = [(item, _resource_weight(item, weight_key)) for item in group]
        total_w = sum(weight for _item, weight in weights)
        changed = []
        for item, weight in weights:
            share = (spend * Decimal(str(weight / total_w)) if total_w > 0 else spend / len(group)).quantize(
                Decimal("0.0001")
            )
            if item.monthly_cost and service_key in {"ebs", "disk", "nat"}:
                continue
            item.monthly_cost = share
            changed.append(item)
        if changed:
            Resource.objects.bulk_update(changed, ["monthly_cost"], batch_size=200)


def run_rules_for_account(account, provider) -> list[Recommendation]:
    from rules import all_rules

    pricing = provider.pricing()
    created = []
    dismissed = {
        (row.resource_id, row.rule_id): row
        for row in Recommendation.objects.filter(account=account, status=Recommendation.Status.DISMISSED)
    }
    for resource in Resource.objects.filter(account=account, deleted_at__isnull=True).prefetch_related("metrics"):
        metric_rows = {m.metric: m for m in resource.metrics.all()}
        for rule in all_rules():
            if account.provider not in rule.providers or resource.service not in rule.services:
                continue
            finding = rule.evaluate(resource, metric_rows, pricing)
            if finding is None:
                continue
            existing = dismissed.get((resource.id, finding.rule_id))
            if existing and existing.evidence == finding.evidence:
                continue
            rec, _ = Recommendation.objects.update_or_create(
                account=account,
                resource=resource,
                rule_id=finding.rule_id,
                status=Recommendation.Status.OPEN,
                defaults={
                    "category": finding.category,
                    "title": finding.title,
                    "current_config": finding.current_config,
                    "suggested_config": finding.suggested_config,
                    "current_monthly_cost": finding.current_monthly_cost,
                    "estimated_monthly_cost": finding.estimated_monthly_cost,
                    "estimated_monthly_savings": finding.savings,
                    "confidence": finding.confidence,
                    "severity": "high" if finding.savings >= 50 else "medium",
                    "evidence": finding.evidence,
                },
            )
            created.append(rec)
    return created


def health_snapshot(account, start: date | None = None, end: date | None = None) -> dict:
    qs = Resource.objects.filter(account=account, deleted_at__isnull=True)
    total = qs.count()
    by_activity = {row["activity"]: row["count"] for row in qs.values("activity").annotate(count=Count("id"))}
    idle = by_activity.get("idle", 0)
    orphaned = by_activity.get("orphaned", 0)
    under = by_activity.get("underutilized", 0)
    unknown = by_activity.get("unknown", 0)
    active = by_activity.get("active", 0)
    stopped = by_activity.get("stopped", 0)
    recs = Recommendation.objects.filter(account=account, status=Recommendation.Status.OPEN)
    savings = recs.aggregate(total=Sum("estimated_monthly_savings"))["total"] or Decimal("0")
    usage_qs = CostRecord.objects.filter(account=account, record_type="Usage")
    end = end or date.today()
    start = start or (end - timedelta(days=30))
    if start > end:
        start, end = end, start
    period = usage_qs.filter(date__gte=start, date__lte=end).aggregate(total=Sum("amount"))["total"] or Decimal("0")
    if period > 0:
        current = period.quantize(Decimal("0.01"))
    elif start == end - timedelta(days=30):
        last_90 = usage_qs.filter(date__gte=end - timedelta(days=90), date__lte=end).aggregate(total=Sum("amount"))[
            "total"
        ] or Decimal("0")
        current = (last_90 / Decimal("3")).quantize(Decimal("0.01")) if last_90 else Decimal("0")
    else:
        current = Decimal("0")
    optimized = current - savings
    if optimized < 0:
        optimized = Decimal("0")
    savings_pct = int(round((savings / current) * 100)) if current > 0 else 0
    if current == 0:
        label = "No spend recorded yet — run Optimize"
    elif savings_pct >= 20:
        label = f"Could be about {savings_pct}% cheaper after resize"
    elif savings_pct > 0:
        label = f"A little room to save — about {savings_pct}%"
    else:
        label = "Spend looks tight already"
    currency = (
        CostRecord.objects.filter(account=account).values_list("currency", flat=True).first()
        or account.organization.reporting_currency
    )
    used = list(usage_qs.values("service").annotate(total=Sum("amount")).order_by("-total")[:12])
    return {
        "resources": total,
        "active": active,
        "idle": idle,
        "orphaned": orphaned,
        "underutilized": under,
        "stopped": stopped,
        "unknown": unknown,
        "open_recommendations": recs.count(),
        "estimated_monthly_savings": str(savings),
        "current_cost": str(current),
        "optimized_cost": str(optimized),
        "savings_pct": savings_pct,
        "currency": currency,
        "label": label,
        "used_services": [{"service": row["service"], "amount": str(row["total"])} for row in used],
    }


def inventory_summary(account) -> dict:
    qs = Resource.objects.filter(account=account, deleted_at__isnull=True)
    by_activity = {row["activity"]: row["count"] for row in qs.values("activity").annotate(count=Count("id"))}
    by_service = list(qs.values("service").annotate(count=Count("id")).order_by("-count"))
    by_region = list(qs.values("region").annotate(count=Count("id")).order_by("-count"))
    return {
        "total": qs.count(),
        "by_activity": by_activity,
        "by_service": by_service,
        "by_region": by_region,
        "missing_memory_metrics": qs.filter(service="ec2", metrics__metric="memory").count() == 0,
    }


def cost_summary(account, start: date, end: date) -> dict:
    qs = CostRecord.objects.filter(account=account, date__gte=start, date__lte=end)
    total = qs.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    by_service = list(
        qs.values("service").annotate(total=Sum("amount")).order_by("-total")[:12]
    )
    by_region = list(qs.values("region").annotate(total=Sum("amount")).order_by("-total"))
    by_day = list(qs.values("date").annotate(total=Sum("amount")).order_by("date"))
    return {
        "total": str(total),
        "currency": account.organization.reporting_currency,
        "by_service": by_service,
        "by_region": by_region,
        "by_day": by_day,
    }
