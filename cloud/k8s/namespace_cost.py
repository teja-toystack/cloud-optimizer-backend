from __future__ import annotations

from datetime import date, datetime

from .resources import as_float

STORAGE_USD_PER_GB_MONTH = 0.08
HOURS_PER_MONTH = 730.0


def hours_between(start: date | datetime | str, end: date | datetime | str) -> float:
    start_d = _as_date(start)
    end_d = _as_date(end)
    days = max(1, (end_d - start_d).days + 1)
    return float(days * 24)


def _as_date(value) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def cluster_compute_cost(hourly_usd: float | None, instance_count: int, hours: float) -> float:
    if not hourly_usd or instance_count <= 0 or hours <= 0:
        return 0.0
    return round(float(hourly_usd) * instance_count * hours, 4)


def allocate_namespace_costs(rows: list[dict], cluster_compute: float, hours: float) -> list[dict]:
    cpu_total = sum(max(as_float(row.get("cpu_alloted_m")), 0.0) for row in rows) or 0.0
    mem_total = sum(max(as_float(row.get("memory_alloted_mi")), 0.0) for row in rows) or 0.0
    disk_hourly = STORAGE_USD_PER_GB_MONTH / HOURS_PER_MONTH
    out = []
    for row in rows:
        cpu = max(as_float(row.get("cpu_alloted_m")), 0.0)
        mem = max(as_float(row.get("memory_alloted_mi")), 0.0)
        cpu_share = (cpu / cpu_total) if cpu_total else 0.0
        mem_share = (mem / mem_total) if mem_total else 0.0
        if cpu_total and mem_total:
            compute = cluster_compute * ((cpu_share + mem_share) / 2.0)
        elif cpu_total:
            compute = cluster_compute * cpu_share
        elif mem_total:
            compute = cluster_compute * mem_share
        else:
            compute = 0.0
        storage_gb = max(as_float(row.get("storage_alloted_gb")), 0.0)
        storage = 0.0
        if (row.get("workload") in {"service", "mixed"}) and storage_gb:
            storage = storage_gb * disk_hourly * hours
        cost = round(compute + storage, 4)
        out.append({**row, "cost_usd": cost, "storage_cost_usd": round(storage, 4), "compute_cost_usd": round(compute, 4)})
    return out


def resolve_hourly_usd(cluster) -> tuple[float | None, str]:
    if cluster.instance_hourly_usd is not None:
        return float(cluster.instance_hourly_usd), "settings"
    cached = (cluster.pricing or {}).get("hourly_usd")
    if cached:
        return float(cached), str((cluster.pricing or {}).get("source") or "cached")
    if (cluster.cloud_provider or "").lower() != "aws" or not cluster.instance_type:
        return None, "missing"
    try:
        from cloud.aws.pricing import AWSPricing

        region = cluster.instance_region or "ap-south-1"
        monthly = AWSPricing(region).ec2_monthly(cluster.instance_type, region)
        if monthly is None:
            return None, "missing"
        hourly = round(float(monthly) / HOURS_PER_MONTH, 6)
        return hourly, "aws_pricing"
    except Exception:
        return None, "missing"
