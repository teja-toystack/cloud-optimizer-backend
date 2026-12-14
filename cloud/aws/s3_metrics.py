from collections import defaultdict
from datetime import datetime, timedelta, timezone

from cloud.base import DiscoveredResource, MetricStats

from .metrics import _stats


def collect_s3_for_buckets(
    session, buckets: list[DiscoveredResource], days: int
) -> dict[str, tuple[list[MetricStats], dict]]:
    """Daily CloudWatch size/object counts, plus request metrics when AWS publishes them."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=max(days, 1))
    by_region: dict[str, list[str]] = defaultdict(list)
    for bucket in buckets:
        by_region[bucket.region or "us-east-1"].append(bucket.name or bucket.provider_resource_id)

    size_vals: dict[str, list[float]] = defaultdict(list)
    object_vals: dict[str, list[float]] = defaultdict(list)
    request_vals: dict[str, list[float]] = defaultdict(list)
    latest_size: dict[str, float] = defaultdict(float)
    latest_objects: dict[str, float] = {}
    last_request: dict[str, datetime] = {}

    for region, names in by_region.items():
        wanted = set(names)
        cw = session.client("cloudwatch", region_name=region)
        catalog: list[tuple[str, list, str]] = []
        for metric_name in ("BucketSizeBytes", "NumberOfObjects", "AllRequests", "GetRequests", "PutRequests"):
            catalog.extend((bucket, dims, metric_name) for bucket, dims in _metrics_for(cw, metric_name, wanted))
        size_last: dict[str, dict] = defaultdict(dict)
        for bucket, metric_name, timestamps, values in _get_batches(cw, start, end, catalog):
            if metric_name == "BucketSizeBytes":
                size_vals[bucket].extend(values)
                if timestamps and values:
                    size_last[bucket][timestamps[0]] = size_last[bucket].get(timestamps[0], 0.0) + values[0]
            elif metric_name == "NumberOfObjects":
                object_vals[bucket].extend(values)
                if values:
                    latest_objects[bucket] = values[0]
            else:
                request_vals[bucket].extend(values)
                for ts, value in zip(timestamps, values):
                    if value > 0 and (bucket not in last_request or ts > last_request[bucket]):
                        last_request[bucket] = ts
        for bucket, by_ts in size_last.items():
            latest_size[bucket] = float(sum(by_ts.values()))

    results: dict[str, tuple[list[MetricStats], dict]] = {}
    for bucket in buckets:
        name = bucket.name or bucket.provider_resource_id
        stats: list[MetricStats] = []
        extra: dict = {}
        if name in latest_size:
            extra["size_bytes"] = int(latest_size[name])
            stats.append(_stats("storage", "Bytes", size_vals.get(name) or [latest_size[name]]))
        if name in latest_objects:
            extra["object_count"] = int(latest_objects[name])
            stats.append(_stats("objects", "Count", object_vals.get(name) or [latest_objects[name]]))
        stats.append(_stats("requests", "Count", request_vals.get(name) or []))
        if name in last_request:
            extra["last_request_at"] = last_request[name].isoformat()
        results[name] = (stats, extra)
    return results


def _metrics_for(cw, metric_name: str, wanted: set[str]) -> list[tuple[str, list]]:
    found: list[tuple[str, list]] = []
    token = None
    while True:
        kwargs = {"Namespace": "AWS/S3", "MetricName": metric_name}
        if token:
            kwargs["NextToken"] = token
        resp = cw.list_metrics(**kwargs)
        for metric in resp.get("Metrics") or []:
            dims = {item["Name"]: item["Value"] for item in metric.get("Dimensions") or []}
            bucket = dims.get("BucketName")
            if bucket in wanted:
                found.append((bucket, metric.get("Dimensions") or []))
        token = resp.get("NextToken")
        if not token:
            break
    return found


def _get_batches(cw, start, end, entries: list[tuple[str, list, str]]):
    offset = 0
    while offset < len(entries):
        chunk = entries[offset : offset + 400]
        queries = []
        for index, (_bucket, dims, metric_name) in enumerate(chunk):
            queries.append(
                {
                    "Id": f"m{index}",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/S3",
                            "MetricName": metric_name,
                            "Dimensions": dims,
                        },
                        "Period": 86400,
                        "Stat": "Average" if metric_name in {"BucketSizeBytes", "NumberOfObjects"} else "Sum",
                    },
                    "ReturnData": True,
                }
            )
        resp = cw.get_metric_data(
            MetricDataQueries=queries, StartTime=start, EndTime=end, ScanBy="TimestampDescending"
        )
        by_id = {item.get("Id"): item for item in resp.get("MetricDataResults") or []}
        for index, (bucket, _dims, metric_name) in enumerate(chunk):
            item = by_id.get(f"m{index}") or {}
            yield bucket, metric_name, item.get("Timestamps") or [], [float(v) for v in item.get("Values") or []]
        offset += 400
