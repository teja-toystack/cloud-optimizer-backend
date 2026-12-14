from datetime import datetime, timedelta, timezone
from decimal import Decimal

from cloud.k8s.activity import activity_for_samples
from cloud.k8s.dynamo_stats import parse_raw
from cloud.k8s.namespace_cost import allocate_namespace_costs, cluster_compute_cost, hours_between
from cloud.k8s.reader import is_hidden_namespace, parse_kubeconfig


def test_hides_default_and_kube_namespaces():
    assert is_hidden_namespace("default")
    assert is_hidden_namespace("kube-system")
    assert is_hidden_namespace("kube-public")
    assert is_hidden_namespace("kube-node-lease")
    assert is_hidden_namespace("kube-flannel")
    assert not is_hidden_namespace("payments")
    assert not is_hidden_namespace("toystack-prod")


def test_extra_excluded_namespaces():
    extra = ["traefik", "cert-manager", "monitoring"]
    assert is_hidden_namespace("traefik", extra)
    assert is_hidden_namespace("Cert-Manager", extra)
    assert not is_hidden_namespace("payments", extra)


def test_rejects_non_kubeconfig():
    try:
        parse_kubeconfig("not yaml clusters")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_parses_kubeconfig_clusters():
    raw = """
apiVersion: v1
kind: Config
clusters:
  - name: demo
    cluster:
      server: https://k8s.example:6443
contexts: []
users: []
"""
    data = parse_kubeconfig(raw)
    assert data["clusters"][0]["cluster"]["server"] == "https://k8s.example:6443"


def test_parse_dynamo_raw_metrics():
    parsed = parse_raw(
        {
            "namespace": "app-one",
            "timestamp": "2026-10-28T10:00:00.000000",
            "raw_data": {
                "Namespace": "app-one",
                "total_cpu_used": "12m",
                "total_cpu_alloted": "500m",
                "total_memory_used": "80Mi",
                "total_memory_alloted": "1000Mi",
                "total_storage_used_gb": Decimal("0.20"),
                "total_storage_alloted_gb": Decimal("3.5"),
                "total_network_received_gb": Decimal("0.001"),
                "total_network_transmit_gb": Decimal("0.002"),
                "status": "all_pods_running",
            },
        }
    )
    assert parsed["cpu_used_m"] == 12
    assert parsed["cpu_alloted_m"] == 500
    assert parsed["memory_alloted_mi"] == 1000
    assert parsed["storage_alloted_gb"] == 3.5
    assert parsed["metrics_source"] == "dynamodb"


def test_activity_idle_for_a_week_is_idle():
    now = datetime(2026, 10, 28, tzinfo=timezone.utc)
    idle = {
        "cpu_used_m": 1,
        "network_received_gb": 0,
        "network_transmit_gb": 0,
        "storage_used_gb": 0,
        "timestamp": (now - timedelta(hours=1)).isoformat(),
    }
    week = {
        "cpu_used_m": 0,
        "network_received_gb": 0,
        "network_transmit_gb": 0,
        "storage_used_gb": 0,
        "timestamp": (now - timedelta(days=7)).isoformat(),
    }
    result = activity_for_samples(idle, week, now=now, days=7)
    assert result["activity"] == "idle"


def test_activity_used_is_active():
    now = datetime(2026, 10, 28, tzinfo=timezone.utc)
    latest = {
        "cpu_used_m": 220,
        "cpu_alloted_m": 500,
        "network_received_gb": 0.5,
        "network_transmit_gb": 0.2,
        "storage_used_gb": 0.2,
        "timestamp": now.isoformat(),
    }
    result = activity_for_samples(latest, None, now=now)
    assert result["activity"] == "active"


def test_activity_low_vs_allotted_is_underutilized():
    now = datetime(2026, 10, 28, tzinfo=timezone.utc)
    latest = {
        "cpu_used_m": 20,
        "cpu_alloted_m": 500,
        "network_received_gb": 0.1,
        "network_transmit_gb": 0.1,
        "timestamp": now.isoformat(),
    }
    result = activity_for_samples(latest, None, now=now)
    assert result["activity"] == "underutilized"


def test_activity_pod_logs_count_as_active():
    result = activity_for_samples(None, None, logs_active=True, days=7)
    assert result["activity"] == "active"


def test_activity_stale_metrics_idle():
    now = datetime(2026, 10, 28, tzinfo=timezone.utc)
    latest = {
        "cpu_used_m": 80,
        "network_received_gb": 1,
        "network_transmit_gb": 1,
        "timestamp": (now - timedelta(days=8)).isoformat(),
    }
    result = activity_for_samples(latest, None, now=now, days=7)
    assert result["activity"] == "idle"


def test_activity_respects_custom_days():
    now = datetime(2026, 10, 28, tzinfo=timezone.utc)
    latest = {
        "cpu_used_m": 80,
        "network_received_gb": 1,
        "network_transmit_gb": 1,
        "timestamp": (now - timedelta(days=4)).isoformat(),
    }
    assert activity_for_samples(latest, None, now=now, days=3)["activity"] == "idle"
    assert activity_for_samples(latest, None, now=now, days=14)["activity"] == "active"


def test_statefulset_tls_detects_https_port():
    from types import SimpleNamespace

    from cloud.k8s.ingress_security import _tls_on_pod_spec

    spec = SimpleNamespace(
        volumes=[],
        containers=[SimpleNamespace(env=[], ports=[SimpleNamespace(container_port=443, name="https")])],
    )
    assert _tls_on_pod_spec(spec)
    assert not _tls_on_pod_spec(SimpleNamespace(volumes=[], containers=[]))


def test_namespace_cost_split_and_stateful_storage():
    hours = hours_between("2026-10-01", "2026-10-01")
    assert hours == 24
    compute = cluster_compute_cost(0.10, 2, hours)
    assert compute == 4.8
    rows = allocate_namespace_costs(
        [
            {"name": "web", "workload": "application", "cpu_alloted_m": 500, "memory_alloted_mi": 1000, "storage_alloted_gb": 10},
            {"name": "db", "workload": "service", "cpu_alloted_m": 500, "memory_alloted_mi": 1000, "storage_alloted_gb": 100},
        ],
        compute,
        hours,
    )
    web = next(item for item in rows if item["name"] == "web")
    db = next(item for item in rows if item["name"] == "db")
    assert web["compute_cost_usd"] == db["compute_cost_usd"]
    assert web["storage_cost_usd"] == 0
    assert db["storage_cost_usd"] > 0
    assert db["cost_usd"] > web["cost_usd"]


def test_cluster_settings_and_tag(auth_client_a, org_a):
    from apps.clusters.models import Cluster

    cluster = Cluster.objects.create(
        organization=org_a,
        display_name="toystack-cluster",
        kind=Cluster.Kind.SELF_HOSTED,
    )
    resp = auth_client_a.patch(
        f"/api/clusters/{cluster.id}/",
        {
            "tag": "toystack-selfhosted-cluster",
            "cloud_provider": "aws",
            "instance_type": "t3.large",
            "instance_count": 3,
            "instance_region": "ap-south-1",
            "instance_hourly_usd": "0.0832",
            "excluded_namespaces": ["traefik", "cert-manager"],
        },
        format="json",
    )
    assert resp.status_code == 200
    assert resp.data["uses_toystack_dynamo"] is True
    assert resp.data["excluded_namespaces"] == ["traefik", "cert-manager"]
    assert resp.data["instance_type"] == "t3.large"


def test_statefulset_falls_back_to_pod_requests():
    from apps.clusters.enrich import merge_namespace_row

    row = merge_namespace_row(
        {"name": "ts-analytics-prod", "status": "Active"},
        {
            "workload": "service",
            "statefulsets": 1,
            "deployments": 0,
            "cpu_alloted_m": 250,
            "memory_alloted_mi": 512,
            "pvc_gb": 3,
            "cpu_used_m": None,
            "memory_used_mi": None,
            "running_pods": 1,
        },
        None,
    )
    assert row["cpu_alloted_m"] == 250
    assert row["memory_alloted_mi"] == 512
    assert row["storage_alloted_gb"] == 3
    assert row["cpu_used_m"] is None
    assert row["metrics_source"] == "kube"
    assert row["activity"] == "unknown"


def test_dynamo_metrics_win_over_kube_requests():
    from apps.clusters.enrich import merge_namespace_row

    row = merge_namespace_row(
        {"name": "app-one", "status": "Active"},
        {"workload": "application", "cpu_alloted_m": 100, "memory_alloted_mi": 200, "pvc_gb": 0},
        {
            "latest": {
                "cpu_used_m": 220,
                "cpu_alloted_m": 500,
                "memory_used_mi": 80,
                "memory_alloted_mi": 1000,
                "storage_used_gb": 0.2,
                "storage_alloted_gb": 3.5,
                "network_received_gb": 0.5,
                "network_transmit_gb": 0.2,
                "timestamp": "2026-10-29T00:00:00+00:00",
            }
        },
    )
    assert row["cpu_alloted_m"] == 500
    assert row["cpu_used_m"] == 220
    assert row["metrics_source"] == "dynamodb"
    assert row["activity"] == "active"
