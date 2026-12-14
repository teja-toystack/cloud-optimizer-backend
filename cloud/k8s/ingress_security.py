from __future__ import annotations

from .reader import HIDDEN_NAMESPACES, is_hidden_namespace


def _host_from_match(match: str) -> str:
    if "Host(" not in (match or ""):
        return ""
    return match.split("Host(")[-1].split(")")[0].strip().strip("`").strip('"').strip("'")


def _row(*, kind: str, name: str, namespace: str, host: str, secure: bool, what: str, detail: str) -> dict:
    return {
        "kind": kind,
        "name": name,
        "namespace": namespace,
        "host": host,
        "secure": secure,
        "what": what,
        "detail": detail,
    }


def _tls_on_pod_spec(spec) -> bool:
    if spec is None:
        return False
    volumes = getattr(spec, "volumes", None) or []
    for volume in volumes:
        name = (getattr(volume, "name", "") or "").lower()
        secret = getattr(volume, "secret", None)
        secret_name = ""
        if secret is not None:
            secret_name = (getattr(secret, "secret_name", None) or "").lower()
        if "tls" in name or "cert" in name or "tls" in secret_name or "cert" in secret_name:
            return True
    for container in getattr(spec, "containers", None) or []:
        for env in getattr(container, "env", None) or []:
            env_name = (getattr(env, "name", "") or "").lower()
            if "tls" in env_name or env_name.endswith("_cert"):
                return True
        for port in getattr(container, "ports", None) or []:
            number = getattr(port, "container_port", None)
            pname = (getattr(port, "name", "") or "").lower()
            if number in {443, 636, 8443, 9443} or "tls" in pname or "https" in pname:
                return True
    return False


def list_ingress_security(kubeconfig_yaml: str, extra_hidden: list[str] | None = None) -> list[dict]:
    from kubernetes import client

    from .reader import core_v1

    api = core_v1(kubeconfig_yaml)
    extra = extra_hidden or []
    rows: list[dict] = []
    tls_namespaces: set[str] = set()

    try:
        networking = client.NetworkingV1Api(api.api_client)
        for ingress in networking.list_ingress_for_all_namespaces(_request_timeout=20).items or []:
            namespace = ingress.metadata.namespace if ingress.metadata else ""
            name = ingress.metadata.name if ingress.metadata else ""
            if is_hidden_namespace(namespace, extra):
                continue
            tls_hosts = set()
            for tls in ingress.spec.tls or []:
                for host in tls.hosts or []:
                    tls_hosts.add(host)
            for rule in ingress.spec.rules or []:
                host = rule.host or ""
                if not host:
                    continue
                secure = host in tls_hosts and not str(host).startswith("http://")
                if secure:
                    tls_namespaces.add(namespace)
                rows.append(
                    _row(
                        kind="Ingress",
                        name=name,
                        namespace=namespace,
                        host=host,
                        secure=secure,
                        what="Application DNS / Ingress",
                        detail=(
                            f"Host {host} on Ingress {name} uses TLS."
                            if secure
                            else f"Host {host} on Ingress {name} has no TLS. DNS is reachable over HTTP."
                        ),
                    )
                )
    except Exception:
        pass

    crd = client.CustomObjectsApi(api.api_client)
    for group in ("traefik.io", "traefik.containo.us"):
        try:
            payload = crd.list_cluster_custom_object(
                group=group, version="v1alpha1", plural="ingressroutes", _request_timeout=20
            )
        except Exception:
            continue
        for item in payload.get("items") or []:
            meta = item.get("metadata") or {}
            spec = item.get("spec") or {}
            namespace = meta.get("namespace") or ""
            name = meta.get("name") or ""
            if is_hidden_namespace(namespace, extra) or namespace in HIDDEN_NAMESPACES:
                continue
            has_tls = "tls" in spec and spec.get("tls") is not None
            for route in spec.get("routes") or []:
                host = _host_from_match(route.get("match") or "")
                if not host:
                    continue
                host = host.strip("`").strip('"')
                secure = bool(has_tls) and not host.startswith("http://")
                if secure:
                    tls_namespaces.add(namespace)
                rows.append(
                    _row(
                        kind="IngressRoute",
                        name=name,
                        namespace=namespace,
                        host=host,
                        secure=secure,
                        what="Application DNS / IngressRoute",
                        detail=(
                            f"Host {host} on IngressRoute {name} uses TLS."
                            if secure
                            else f"Host {host} on IngressRoute {name} has no TLS. DNS is reachable over HTTP."
                        ),
                    )
                )
        break

    try:
        apps = client.AppsV1Api(api.api_client)
        for item in apps.list_stateful_set_for_all_namespaces(_request_timeout=20).items or []:
            namespace = item.metadata.namespace if item.metadata else ""
            name = item.metadata.name if item.metadata else ""
            if is_hidden_namespace(namespace, extra):
                continue
            spec = item.spec.template.spec if item.spec and item.spec.template else None
            has_tls = _tls_on_pod_spec(spec) or namespace in tls_namespaces
            rows.append(
                _row(
                    kind="StatefulSet",
                    name=name,
                    namespace=namespace,
                    host=name,
                    secure=has_tls,
                    what="StatefulSet TLS",
                    detail=(
                        f"StatefulSet {name} in {namespace} has TLS (secret/port 443 or a TLS ingress in this namespace)."
                        if has_tls
                        else f"StatefulSet {name} in {namespace} has no TLS secret, HTTPS port, or TLS ingress."
                    ),
                )
            )
    except Exception:
        pass
    return rows
