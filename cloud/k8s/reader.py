from __future__ import annotations

import yaml

HIDDEN_NAMESPACES = frozenset(
    {
        "default",
        "kube-system",
        "kube-public",
        "kube-node-lease",
    }
)


def is_hidden_namespace(name: str, extra: list[str] | None = None) -> bool:
    lowered = (name or "").strip().lower()
    if not lowered:
        return True
    if lowered in HIDDEN_NAMESPACES:
        return True
    if lowered.startswith("kube-"):
        return True
    extras = {item.strip().lower() for item in (extra or []) if item and item.strip()}
    return lowered in extras


def parse_kubeconfig(raw: str) -> dict:
    data = yaml.safe_load(raw or "")
    if not isinstance(data, dict) or not data.get("clusters"):
        raise ValueError("Paste a kubeconfig YAML (clusters/users/contexts).")
    return data


def api_server_from_kubeconfig(data: dict) -> str:
    clusters = data.get("clusters") or []
    if not clusters:
        return ""
    cluster = clusters[0].get("cluster") or {}
    return str(cluster.get("server") or "")[:300]


def core_v1(kubeconfig_yaml: str):
    from kubernetes import client
    from kubernetes.config.kube_config import KubeConfigLoader

    data = parse_kubeconfig(kubeconfig_yaml)
    configuration = client.Configuration()
    KubeConfigLoader(config_dict=data).load_and_set(configuration)
    return client.CoreV1Api(client.ApiClient(configuration))


def list_application_namespaces(kubeconfig_yaml: str, extra_hidden: list[str] | None = None) -> dict:
    """Read-only: namespaces other than default/kube-* plus user excludes."""
    extra = extra_hidden or []
    api = core_v1(kubeconfig_yaml)
    ns_list = api.list_namespace(_request_timeout=20)
    hidden = []
    visible = []
    for item in ns_list.items or []:
        name = item.metadata.name if item.metadata else ""
        if is_hidden_namespace(name, extra):
            hidden.append(name)
            continue
        visible.append(
            {
                "name": name,
                "status": (item.status.phase if item.status else "") or "Active",
                "created_at": item.metadata.creation_timestamp.isoformat() if item.metadata.creation_timestamp else "",
            }
        )
    version = ""
    try:
        from kubernetes import client as k8s_client

        version = k8s_client.VersionApi(api.api_client).get_code().git_version or ""
    except Exception:
        pass
    nodes = 0
    try:
        node_list = api.list_node(_request_timeout=15)
        nodes = len(node_list.items or [])
    except Exception:
        pass
    return {
        "namespaces": visible,
        "hidden": sorted(hidden),
        "kubernetes_version": version[:80],
        "node_count": nodes,
        "api_server": api_server_from_kubeconfig(parse_kubeconfig(kubeconfig_yaml)),
    }
