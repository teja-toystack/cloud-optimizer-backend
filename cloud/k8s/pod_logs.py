from __future__ import annotations

from kubernetes.client.exceptions import ApiException

from .reader import is_hidden_namespace

_MAX_PODS = 6
_TAIL = 20


def namespaces_with_recent_logs(
    kubeconfig_yaml: str,
    namespaces: list[str],
    days: int = 7,
    extra_hidden: list[str] | None = None,
) -> set[str]:
    """Read-only: any log line in the lookback window counts as activity."""
    if not namespaces:
        return set()
    from .reader import core_v1

    api = core_v1(kubeconfig_yaml)
    extra = extra_hidden or []
    wanted = {name for name in namespaces if name and not is_hidden_namespace(name, extra)}
    since = max(1, int(days or 7)) * 24 * 60 * 60
    active: set[str] = set()
    try:
        pods = api.list_pod_for_all_namespaces(_request_timeout=20)
    except Exception:
        return active
    checked: dict[str, int] = {}
    for pod in pods.items or []:
        ns = pod.metadata.namespace if pod.metadata else ""
        name = pod.metadata.name if pod.metadata else ""
        if ns not in wanted or ns in active:
            continue
        phase = (pod.status.phase if pod.status else "") or ""
        if phase not in {"Running", "Pending"}:
            continue
        if checked.get(ns, 0) >= _MAX_PODS:
            continue
        checked[ns] = checked.get(ns, 0) + 1
        try:
            text = api.read_namespaced_pod_log(
                name=name,
                namespace=ns,
                timestamps=True,
                tail_lines=_TAIL,
                since_seconds=since,
                _request_timeout=5,
            )
        except ApiException:
            continue
        except Exception:
            continue
        if str(text or "").strip():
            active.add(ns)
    return active
