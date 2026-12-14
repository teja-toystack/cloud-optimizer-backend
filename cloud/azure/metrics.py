import time
from datetime import datetime, timedelta, timezone
from statistics import mean

from azure.core.exceptions import HttpResponseError
from azure.mgmt.monitor import MonitorManagementClient

from cloud.base import DiscoveredResource, MetricStats

_throttle_until = 0.0

# name, aggregation, key, unit, metric namespace (optional)
_SPECS = {
    "vm": [
        ("Percentage CPU", "Average", "cpu", "Percent", "Microsoft.Compute/virtualMachines"),
        ("Available Memory Bytes", "Average", "memory_bytes", "Bytes", "Microsoft.Compute/virtualMachines"),
    ],
    "sql": [("cpu_percent", "Average", "cpu", "Percent", None)],
    "disk": [
        ("Composite Disk Read Operations/sec", "Average", "read_iops", "Count", "Microsoft.Compute/disks"),
        ("Composite Disk Write Operations/sec", "Average", "write_iops", "Count", "Microsoft.Compute/disks"),
    ],
    "function": [("FunctionExecutionCount", "Total", "requests", "Count", "Microsoft.Web/sites"),],
    "storage": [
        ("Transactions", "Total", "requests", "Count", "Microsoft.Storage/storageAccounts"),
        ("UsedCapacity", "Average", "storage", "Bytes", "Microsoft.Storage/storageAccounts"),
    ],
    "appservice": [
        ("Requests", "Total", "requests", "Count", "Microsoft.Web/sites"),
        ("CpuPercentage", "Average", "cpu", "Percent", "Microsoft.Web/sites"),
    ],
    "redis": [("percentProcessorTime", "Average", "cpu", "Percent", "Microsoft.Cache/redis")],
    "cosmos": [("TotalRequests", "Total", "requests", "Count", "Microsoft.DocumentDB/databaseAccounts")],
    "containerregistry": [
        ("TotalPullCount", "Total", "requests", "Count", "Microsoft.ContainerRegistry/registries"),
    ],
    "lb": [("ByteCount", "Total", "requests", "Count", None)],
}


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((p / 100) * (len(ordered) - 1))))
    return ordered[index]


def _stats(metric: str, unit: str, values: list[float]) -> MetricStats:
    return MetricStats(
        metric=metric,
        unit=unit,
        avg=mean(values) if values else None,
        p95=_percentile(values, 95),
        p99=_percentile(values, 99),
        max=max(values) if values else None,
        datapoints=len(values),
    )


def _series_values(metric_result, aggregation: str) -> list[float]:
    values: list[float] = []
    for item in getattr(metric_result, "value", None) or []:
        for series in item.timeseries or []:
            for point in series.data or []:
                raw = getattr(point, aggregation.lower(), None)
                if raw is None:
                    raw = point.average if point.average is not None else point.total
                if raw is not None:
                    values.append(float(raw))
    return values


def collect_metrics(credential, subscription_id: str, resource: DiscoveredResource, days: int) -> list[MetricStats]:
    global _throttle_until
    specs = _SPECS.get(resource.service) or []
    if not specs:
        return []
    if time.time() < _throttle_until:
        return []
    client = MonitorManagementClient(credential, subscription_id)
    end = datetime.now(timezone.utc).replace(microsecond=0)
    start = end - timedelta(days=days)
    timespan = f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}"
    interval = "P1D" if resource.service == "storage" else "PT1H"
    results: list[MetricStats] = []
    collected: dict[str, list[float]] = {}
    for metric_name, aggregation, key, unit, namespace in specs:
        try:
            kwargs = {
                "timespan": timespan,
                "interval": interval,
                "metricnames": metric_name,
                "aggregation": aggregation,
                "auto_adjust_timegrain": True,
                "validate_dimensions": False,
            }
            if namespace:
                kwargs["metricnamespace"] = namespace
            resp = client.metrics.list(resource.provider_resource_id, **kwargs)
            collected[key] = _series_values(resp, aggregation)
            if key not in {"read_iops", "write_iops", "memory_bytes"}:
                results.append(_stats(key, unit, collected[key]))
        except HttpResponseError as exc:
            if getattr(exc, "status_code", None) == 429:
                _throttle_until = time.time() + 30
                return results
            continue
        except Exception:
            continue
    if resource.service == "disk":
        reads = collected.get("read_iops") or []
        writes = collected.get("write_iops") or []
        if reads and writes and len(reads) == len(writes):
            ops = [a + b for a, b in zip(reads, writes)]
        else:
            ops = reads or writes
        results.append(_stats("iops", "Count", ops))
    if resource.service == "storage" and collected.get("storage"):
        latest = collected["storage"][-1] if collected["storage"] else None
        if latest is not None:
            resource.attributes["size_bytes"] = int(latest)
    if resource.service == "vm" and collected.get("memory_bytes"):
        total = float(resource.attributes.get("memory_gb") or 0) * 1024 * 1024 * 1024
        if total > 0:
            used_pct = [max(0.0, min(100.0, 100.0 * (1.0 - free / total))) for free in collected["memory_bytes"]]
            results.append(_stats("memory", "Percent", used_pct))
    return results
