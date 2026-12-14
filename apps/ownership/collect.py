from datetime import date, datetime, timedelta, timezone

from django.utils.dateparse import parse_datetime

from cloud.base import DiscoveredResource, MetricStats

from .models import CreationEvent, IdentityMap
from .identity import DEVOPS_TEAM, CICD_MARKERS, map_principal


def seed_identity_maps(organization) -> None:
    if IdentityMap.objects.filter(organization=organization).exists():
        return
    IdentityMap.objects.bulk_create(
        [
            IdentityMap(organization=organization, match=marker, owner="", team=DEVOPS_TEAM)
            for marker in CICD_MARKERS
        ]
    )


def sync_creation_events(account, provider, start: date, end: date) -> int:
    fetcher = getattr(provider, "get_creation_events", None)
    if not callable(fetcher):
        return 0
    events = list(fetcher(start, end) or [])
    if not events:
        return 0
    CreationEvent.objects.filter(account=account, event_time__date__gte=start, event_time__date__lte=end).delete()
    rows = []
    for item in events:
        event_time = item.get("event_time")
        if isinstance(event_time, str):
            event_time = parse_datetime(event_time) or datetime.now(timezone.utc)
        if event_time and event_time.tzinfo is None:
            event_time = event_time.replace(tzinfo=timezone.utc)
        rid = (item.get("resource_id") or "")[:500]
        if not rid:
            continue
        rows.append(
            CreationEvent(
                account=account,
                provider_resource_id=rid,
                event_name=(item.get("event_name") or "")[:200],
                event_time=event_time,
                principal=(item.get("principal") or "")[:300],
                provider=account.provider,
                raw_identity=(item.get("raw_identity") or item.get("principal") or "")[:500],
            )
        )
    CreationEvent.objects.bulk_create(rows, batch_size=500, ignore_conflicts=True)
    return len(rows)


def default_creator_window(end: date | None = None) -> tuple[date, date]:
    end = end or date.today()
    return end - timedelta(days=90), end


def sync_bedrock_usage(account, provider, start: date, end: date, now) -> int:
    """Turn CloudTrail Bedrock invokes into one inventory row per IAM user + region."""
    fetcher = getattr(provider, "get_bedrock_usage", None)
    if not callable(fetcher):
        return 0
    from apps.inventory.models import Resource
    from apps.inventory.services import store_metrics, upsert_resource

    regions = _bedrock_regions(account, provider)
    rows = list(fetcher(start, end, regions) or [])
    if not rows:
        Resource.objects.filter(account=account, service="bedrock", deleted_at__isnull=True).update(deleted_at=now)
        return 0
    count = 0
    seen: list = []
    for item in rows:
        principal = map_principal(item.get("principal") or "") or (item.get("principal") or "").strip()
        region = (item.get("region") or "unknown")[:50]
        if not principal:
            continue
        rid = f"bedrock:{region}:{principal}"[:500]
        invocations = int(item.get("invocations") or 0)
        discovered = DiscoveredResource(
            provider_resource_id=rid,
            service="bedrock",
            resource_type="model-invocation",
            region=region,
            name=principal[:300],
            state="active" if invocations else "unknown",
            attributes={"invocations": invocations},
        )
        resource = upsert_resource(account, discovered, now)
        seen.append(resource.id)
        resource.activity = Resource.Activity.ACTIVE if invocations else Resource.Activity.UNKNOWN
        resource.save(update_fields=["activity", "attributes"])
        store_metrics(
            resource,
            [
                MetricStats(
                    metric="requests",
                    unit="Count",
                    avg=float(invocations),
                    p95=float(invocations),
                    p99=float(invocations),
                    max=float(invocations),
                    datapoints=max(invocations, 1),
                )
            ],
            max(1, (end - start).days),
            now,
        )
        event_time = item.get("event_time") or now
        if isinstance(event_time, str):
            event_time = parse_datetime(event_time) or now
        if getattr(event_time, "tzinfo", None) is None:
            event_time = event_time.replace(tzinfo=timezone.utc)
        CreationEvent.objects.filter(
            account=account, provider_resource_id=rid, event_name="InvokeModel"
        ).delete()
        CreationEvent.objects.create(
            account=account,
            provider_resource_id=rid,
            event_name="InvokeModel",
            event_time=event_time,
            principal=principal[:300],
            provider=account.provider,
            raw_identity=principal[:500],
        )
        count += 1
    Resource.objects.filter(account=account, service="bedrock", deleted_at__isnull=True).exclude(id__in=seen).update(
        deleted_at=now
    )
    return count


def _bedrock_regions(account, provider) -> list[str]:
    from apps.costs.models import CostRecord

    ordered: list[str] = []
    billed = (
        CostRecord.objects.filter(account=account, record_type="Usage")
        .filter(service__icontains="bedrock")
        .exclude(region="")
        .values_list("region", flat=True)
        .distinct()
    )
    for region in billed:
        if region and region not in ordered:
            ordered.append(region)
    for extra in ("ap-south-1", "us-east-1"):
        if extra not in ordered:
            ordered.append(extra)
    return ordered[:6]
