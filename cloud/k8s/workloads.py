from __future__ import annotations

from collections import defaultdict

from .reader import is_hidden_namespace
from .resources import gigabytes, mebibytes, millicores


def _containers(spec) -> list:
    if spec is None:
        return []
    if isinstance(spec, dict):
        return spec.get("containers") or []
    return getattr(spec, "containers", None) or []


def _res_map(resources) -> dict:
    if resources is None:
        return {}
    if isinstance(resources, dict):
        return resources
    data = {}
    requests = getattr(resources, "requests", None) or {}
    limits = getattr(resources, "limits", None) or {}
    data["requests"] = dict(requests) if requests else {}
    data["limits"] = dict(limits) if limits else {}
    return data


def _add_container_alloc(bucket: dict, containers) -> None:
    for container in containers or []:
        resources = _res_map(container.get("resources") if isinstance(container, dict) else getattr(container, "resources", None))
        requests = resources.get("requests") or {}
        limits = resources.get("limits") or {}
        cpu_req = millicores(requests.get("cpu"))
        cpu_lim = millicores(limits.get("cpu"))
        mem_req = mebibytes(requests.get("memory"))
        mem_lim = mebibytes(limits.get("memory"))
        bucket["cpu_alloted_m"] += cpu_req or cpu_lim
        bucket["cpu_limit_m"] += cpu_lim or cpu_req
        bucket["memory_alloted_mi"] += mem_req or mem_lim
        bucket["memory_limit_mi"] += mem_lim or mem_req


def _empty() -> dict:
    return {
        "deployments": 0,
        "statefulsets": 0,
        "pvc_gb": 0.0,
        "cpu_alloted_m": 0,
        "cpu_limit_m": 0,
        "memory_alloted_mi": 0,
        "memory_limit_mi": 0,
        "cpu_used_m": None,
        "memory_used_mi": None,
        "running_pods": 0,
        "workload": "unknown",
        "metrics_source": "kube",
    }


def list_workloads(kubeconfig_yaml: str, extra_hidden: list[str] | None = None) -> dict[str, dict]:
    from kubernetes import client

    from .reader import core_v1

    api = core_v1(kubeconfig_yaml)
    apps = client.AppsV1Api(api.api_client)
    extra = extra_hidden or []
    by_ns: dict[str, dict] = defaultdict(_empty)

    try:
        for item in apps.list_deployment_for_all_namespaces(_request_timeout=20).items or []:
            ns = item.metadata.namespace if item.metadata else ""
            if is_hidden_namespace(ns, extra):
                continue
            by_ns[ns]["deployments"] += 1
            replicas = int(item.spec.replicas or 1) if item.spec else 1
            template_spec = item.spec.template.spec if item.spec and item.spec.template else None
            scratch = _empty()
            _add_container_alloc(scratch, _containers(template_spec))
            by_ns[ns]["_deploy_cpu"] = by_ns[ns].get("_deploy_cpu", 0) + scratch["cpu_alloted_m"] * replicas
            by_ns[ns]["_deploy_mem"] = by_ns[ns].get("_deploy_mem", 0) + scratch["memory_alloted_mi"] * replicas
    except Exception:
        pass
    try:
        for item in apps.list_stateful_set_for_all_namespaces(_request_timeout=20).items or []:
            ns = item.metadata.namespace if item.metadata else ""
            if is_hidden_namespace(ns, extra):
                continue
            by_ns[ns]["statefulsets"] += 1
            replicas = int(item.spec.replicas or 1) if item.spec else 1
            template_spec = item.spec.template.spec if item.spec and item.spec.template else None
            scratch = _empty()
            _add_container_alloc(scratch, _containers(template_spec))
            by_ns[ns]["_sts_cpu"] = by_ns[ns].get("_sts_cpu", 0) + scratch["cpu_alloted_m"] * replicas
            by_ns[ns]["_sts_mem"] = by_ns[ns].get("_sts_mem", 0) + scratch["memory_alloted_mi"] * replicas
    except Exception:
        pass
    try:
        for item in api.list_persistent_volume_claim_for_all_namespaces(_request_timeout=20).items or []:
            ns = item.metadata.namespace if item.metadata else ""
            if is_hidden_namespace(ns, extra):
                continue
            requests = ((item.spec.resources.requests if item.spec and item.spec.resources else None) or {})
            by_ns[ns]["pvc_gb"] = round(by_ns[ns]["pvc_gb"] + gigabytes(requests.get("storage")), 4)
    except Exception:
        pass

    token = None
    try:
        while True:
            kwargs = {"limit": 500, "_request_timeout": 30}
            if token:
                kwargs["_continue"] = token
            pod_list = api.list_pod_for_all_namespaces(**kwargs)
            for pod in pod_list.items or []:
                ns = pod.metadata.namespace if pod.metadata else ""
                if is_hidden_namespace(ns, extra):
                    continue
                phase = (pod.status.phase if pod.status else "") or ""
                if phase in {"Succeeded", "Failed"}:
                    continue
                by_ns[ns]["running_pods"] += 1
                _add_container_alloc(by_ns[ns], _containers(pod.spec))
            meta = pod_list.metadata
            token = (getattr(meta, "continue_", None) or getattr(meta, "_continue", None)) if meta else None
            if not token:
                break
    except Exception:
        pass

    try:
        crd = client.CustomObjectsApi(api.api_client)
        metrics = crd.list_cluster_custom_object(
            group="metrics.k8s.io", version="v1beta1", plural="pods", _request_timeout=20
        )
        for item in metrics.get("items") or []:
            ns = (item.get("metadata") or {}).get("namespace") or ""
            if is_hidden_namespace(ns, extra):
                continue
            used_cpu = 0
            used_mem = 0
            for container in item.get("containers") or []:
                usage = container.get("usage") or {}
                used_cpu += millicores(usage.get("cpu"))
                used_mem += mebibytes(usage.get("memory"))
            by_ns[ns]["cpu_used_m"] = int(by_ns[ns].get("cpu_used_m") or 0) + used_cpu
            by_ns[ns]["memory_used_mi"] = int(by_ns[ns].get("memory_used_mi") or 0) + used_mem
    except Exception:
        pass

    out = {}
    for ns, row in by_ns.items():
        if not row["cpu_alloted_m"]:
            row["cpu_alloted_m"] = int(row.get("_sts_cpu") or 0) + int(row.get("_deploy_cpu") or 0)
        if not row["memory_alloted_mi"]:
            row["memory_alloted_mi"] = int(row.get("_sts_mem") or 0) + int(row.get("_deploy_mem") or 0)
        if row["statefulsets"] and row["deployments"]:
            workload = "mixed"
        elif row["statefulsets"]:
            workload = "service"
        elif row["deployments"]:
            workload = "application"
        else:
            workload = "unknown"
        row.pop("_sts_cpu", None)
        row.pop("_sts_mem", None)
        row.pop("_deploy_cpu", None)
        row.pop("_deploy_mem", None)
        out[ns] = {**row, "workload": workload}
    return out
