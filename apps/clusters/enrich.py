from __future__ import annotations

from datetime import date, datetime, timezone

from cloud.k8s.activity import activity_for_samples
from cloud.k8s.dynamo_stats import fetch_latest_for_namespaces
from cloud.k8s.ingress_security import list_ingress_security
from cloud.k8s.namespace_cost import allocate_namespace_costs, cluster_compute_cost, hours_between, resolve_hourly_usd
from cloud.k8s.pod_logs import namespaces_with_recent_logs
from cloud.k8s.reader import list_application_namespaces
from cloud.k8s.workloads import list_workloads

from .models import Cluster


def _has_usage(sample: dict | None) -> bool:
    if not sample:
        return False
    return bool(sample.get("cpu_alloted_m") or sample.get("memory_alloted_mi") or sample.get("cpu_used_m"))


def merge_namespace_row(
    row: dict,
    work: dict,
    dynamo_pair: dict | None,
    days: int = 7,
    logs_active: bool = False,
) -> dict:
    pair = dynamo_pair or {}
    latest = pair.get("latest") if isinstance(pair, dict) else None
    week_ago = pair.get("week_ago") if isinstance(pair, dict) else None
    kube_allot_cpu = int(work.get("cpu_alloted_m") or 0)
    kube_allot_mem = int(work.get("memory_alloted_mi") or 0)
    kube_used_cpu = work.get("cpu_used_m")
    kube_used_mem = work.get("memory_used_mi")
    pvc = work.get("pvc_gb") or 0

    if _has_usage(latest):
        cpu_used = latest.get("cpu_used_m")
        cpu_alloted = latest.get("cpu_alloted_m") or kube_allot_cpu
        memory_used = latest.get("memory_used_mi")
        memory_alloted = latest.get("memory_alloted_mi") or kube_allot_mem
        storage_used = latest.get("storage_used_gb")
        source = "dynamodb"
        activity = activity_for_samples(latest, week_ago, days=days, logs_active=logs_active)
    else:
        cpu_used = kube_used_cpu
        cpu_alloted = kube_allot_cpu
        memory_used = kube_used_mem
        memory_alloted = kube_allot_mem
        storage_used = None
        source = "kube"
        if kube_used_cpu is not None or logs_active:
            activity = activity_for_samples(
                {
                    "cpu_used_m": kube_used_cpu or 0,
                    "cpu_alloted_m": kube_allot_cpu,
                    "memory_used_mi": kube_used_mem or 0,
                    "memory_alloted_mi": kube_allot_mem,
                    "storage_used_gb": 0,
                    "storage_alloted_gb": pvc,
                    "network_received_gb": 0,
                    "network_transmit_gb": 0,
                    "metrics_at": datetime.now(timezone.utc).isoformat(),
                },
                None,
                days=days,
                logs_active=logs_active,
            )
        else:
            activity = {
                "activity": "unknown",
                "activity_reason": (
                    f"No CPU, memory, storage, or pod logs in the last {days} day(s). "
                    "Allocated from the pod spec (same Requests/Limits as kubectl describe)."
                ),
            }

    storage_alloted = (latest or {}).get("storage_alloted_gb") or pvc or 0
    return {
        **row,
        "workload": work.get("workload") or "unknown",
        "deployments": int(work.get("deployments") or 0),
        "statefulsets": int(work.get("statefulsets") or 0),
        "running_pods": int(work.get("running_pods") or 0),
        "pvc_gb": pvc,
        "cpu_used_m": cpu_used,
        "cpu_alloted_m": cpu_alloted,
        "memory_used_mi": memory_used,
        "memory_alloted_mi": memory_alloted,
        "storage_used_gb": storage_used,
        "storage_alloted_gb": storage_alloted,
        "metrics_source": source,
        "name": row.get("name"),
        **activity,
    }


def enrich_namespaces(
    cluster: Cluster,
    kubeconfig: str,
    *,
    start: date | str | None = None,
    end: date | str | None = None,
) -> dict:
    extra = cluster.extra_hidden()
    days = cluster.effective_activity_days()
    snapshot = list_application_namespaces(kubeconfig, extra_hidden=extra)
    rows = list(snapshot.get("namespaces") or [])
    names = [row["name"] for row in rows]
    workloads = {}
    security = []
    try:
        workloads = list_workloads(kubeconfig, extra_hidden=extra)
    except Exception:
        workloads = {}
    try:
        security = list_ingress_security(kubeconfig, extra_hidden=extra)
    except Exception:
        security = []
    logs_ns: set[str] = set()
    try:
        logs_ns = namespaces_with_recent_logs(kubeconfig, names, days=days, extra_hidden=extra)
    except Exception:
        logs_ns = set()

    dynamo = {}
    dynamo_error = ""
    if cluster.uses_toystack_dynamo():
        try:
            dynamo = fetch_latest_for_namespaces(names)
        except Exception as exc:
            dynamo_error = str(exc)[:400]

    merged = [
        merge_namespace_row(
            row,
            workloads.get(row["name"]) or {},
            dynamo.get(row["name"]),
            days=days,
            logs_active=row["name"] in logs_ns,
        )
        for row in rows
    ]

    start = start or date.today()
    end = end or date.today()
    hours = hours_between(start, end)
    hourly, source = resolve_hourly_usd(cluster)
    count = cluster.effective_instance_count()
    compute = cluster_compute_cost(hourly, count, hours)
    priced = allocate_namespace_costs(merged, compute, hours)
    pricing = {
        "hourly_usd": hourly,
        "instance_count": count,
        "hours": hours,
        "cluster_compute_usd": compute,
        "source": source,
        "from": str(start)[:10],
        "to": str(end)[:10],
    }
    snapshot["namespaces"] = priced
    snapshot["security_insights"] = security
    snapshot["pricing"] = pricing
    snapshot["dynamo_error"] = dynamo_error
    snapshot["metrics_source"] = "dynamodb" if cluster.uses_toystack_dynamo() else "kube"
    snapshot["activity_days"] = days
    snapshot["synced_at"] = datetime.now(timezone.utc).isoformat()
    return snapshot
