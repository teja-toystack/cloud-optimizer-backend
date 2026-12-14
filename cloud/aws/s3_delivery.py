"""Mark S3 buckets as CloudFront origins or S3-alone, plus a cheap last-modified sample."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from cloud.base import DiscoveredResource

_CFG = Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 1, "mode": "standard"})
_RECENT_DAYS = 30
_LIST_MAX_KEYS = 200


def enrich_s3_buckets(session, buckets: list[DiscoveredResource]) -> None:
    if not buckets:
        return
    origins = _cloudfront_origins(session)
    requests = _cloudfront_requests(session, list({row["distribution_id"] for rows in origins.values() for row in rows}))
    def _one(bucket: DiscoveredResource) -> None:
        name = bucket.name or bucket.provider_resource_id
        linked = origins.get(name.lower()) or origins.get(name) or []
        last_modified = _last_modified(session, name, bucket.region)
        created = (bucket.attributes or {}).get("created_at")
        cf_requests = sum(requests.get(item["distribution_id"], 0.0) for item in linked)
        delivery = "s3_with_cloudfront" if linked else "s3_alone"
        label = "S3 with CloudFront" if linked else "S3 alone"
        bits = [label]
        if created:
            bits.append(f"created {_short(created)}")
        if last_modified:
            bits.append(f"last modified {_short(last_modified)}")
        if linked:
            first = linked[0]
            domain = first.get("domain") or first.get("distribution_id")
            bits.append(domain)
            if cf_requests:
                bits.append(f"{_fmt(cf_requests)} CloudFront requests")
        bucket.resource_type = label
        bucket.attributes = {
            **(bucket.attributes or {}),
            "delivery": delivery,
            "delivery_label": label,
            "created_at": created,
            "last_modified_at": last_modified,
            "cloudfront_ids": [item["distribution_id"] for item in linked],
            "cloudfront_domain": (linked[0].get("domain") if linked else ""),
            "cloudfront_requests": cf_requests,
            "description": " · ".join(str(part) for part in bits if part),
        }

    workers = min(8, max(1, len(buckets)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_one, bucket) for bucket in buckets]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception:
                continue


def bucket_from_origin_domain(domain: str) -> str:
    text = (domain or "").strip().lower().rstrip(".")
    if not text:
        return ""
    if text.startswith("s3.") and ".amazonaws.com" in text:
        return ""
    for marker in (".s3-website-", ".s3-website.", ".s3.", ".s3-"):
        if marker in text:
            return text.split(marker, 1)[0]
    return ""


def _cloudfront_origins(session) -> dict[str, list[dict]]:
    mapping: dict[str, list[dict]] = {}
    try:
        client = session.client("cloudfront", config=_CFG)
        paginator = client.get_paginator("list_distributions")
        pages = paginator.paginate()
    except (BotoCoreError, ClientError):
        return mapping
    try:
        for page in pages:
            items = ((page.get("DistributionList") or {}).get("Items")) or []
            for dist in items:
                dist_id = dist.get("Id") or ""
                domain = dist.get("DomainName") or ""
                origins = ((dist.get("Origins") or {}).get("Items")) or []
                for origin in origins:
                    bucket = bucket_from_origin_domain(origin.get("DomainName") or "")
                    if not bucket:
                        continue
                    mapping.setdefault(bucket, []).append({"distribution_id": dist_id, "domain": domain})
    except (BotoCoreError, ClientError):
        return mapping
    return mapping


def _cloudfront_requests(session, distribution_ids: list[str]) -> dict[str, float]:
    ids = [item for item in distribution_ids if item]
    if not ids:
        return {}
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=_RECENT_DAYS)
    totals: dict[str, float] = {item: 0.0 for item in ids}
    try:
        cw = session.client("cloudwatch", region_name="us-east-1", config=_CFG)
    except (BotoCoreError, ClientError):
        return totals
    for offset in range(0, len(ids), 40):
        chunk = ids[offset : offset + 40]
        queries = []
        for index, dist_id in enumerate(chunk):
            queries.append(
                {
                    "Id": f"r{index}",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "Requests",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": dist_id},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 86400,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                }
            )
        try:
            resp = cw.get_metric_data(MetricDataQueries=queries, StartTime=start, EndTime=end)
        except (BotoCoreError, ClientError):
            continue
        by_id = {item.get("Id"): item for item in resp.get("MetricDataResults") or []}
        for index, dist_id in enumerate(chunk):
            values = by_id.get(f"r{index}", {}).get("Values") or []
            totals[dist_id] = float(sum(values))
    return totals


def _last_modified(session, bucket: str, region: str) -> str:
    try:
        s3 = session.client("s3", region_name=region or "us-east-1", config=_CFG)
        resp = s3.list_objects_v2(Bucket=bucket, MaxKeys=_LIST_MAX_KEYS)
    except (BotoCoreError, ClientError):
        return ""
    latest = None
    for item in resp.get("Contents") or []:
        stamp = item.get("LastModified")
        if stamp and (latest is None or stamp > latest):
            latest = stamp
    if latest is None:
        return ""
    if latest.tzinfo is None:
        latest = latest.replace(tzinfo=timezone.utc)
    return latest.isoformat()


def _short(value) -> str:
    text = str(value or "")
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return stamp.strftime("%d %b %Y")
    except ValueError:
        return text[:10]


def _fmt(value: float) -> str:
    if value >= 1000:
        return f"{value:,.0f}"
    return f"{value:.0f}"
