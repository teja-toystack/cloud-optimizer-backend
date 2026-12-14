from apps.accounts.models import Membership
from apps.recommendations.models import Recommendation
from apps.providers.models import CloudAccount
from apps.tasks.models import Task


def test_task_key_and_org_isolation(auth_client_a, org_a, org_b, user_b):
    first = auth_client_a.post("/api/tasks/", {"title": "Fix nginx 502", "type": "incident"}, format="json")
    assert first.status_code == 201, first.data
    assert first.data["key"] == "DOP-1"
    second = auth_client_a.post("/api/tasks/", {"title": "Second"}, format="json")
    assert second.data["key"] == "DOP-2"

    from rest_framework.test import APIClient

    client_b = APIClient()
    login = client_b.post("/api/auth/login/", {"email": user_b.email, "password": "password-10-chars"}, format="json")
    client_b.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    listed = client_b.get("/api/tasks/")
    assert listed.data["results"] == []
    other = client_b.post("/api/tasks/", {"title": "Org B task"}, format="json")
    assert other.data["key"] == "DOP-1"


def test_close_requires_notes(auth_client_a):
    created = auth_client_a.post("/api/tasks/", {"title": "Patch"}, format="json")
    task_id = created.data["id"]
    failed = auth_client_a.patch(f"/api/tasks/{task_id}/", {"status": "closed"}, format="json")
    assert failed.status_code == 400
    ok = auth_client_a.patch(
        f"/api/tasks/{task_id}/",
        {
            "status": "closed",
            "root_cause": "Bad config",
            "what_i_did": "Rolled back nginx",
            "commands": "kubectl rollout undo",
            "outcome": "502 gone",
        },
        format="json",
    )
    assert ok.status_code == 200, ok.data
    assert ok.data["status"] == "closed"
    assert ok.data["events"]


def test_quick_log_resolved_needs_notes(auth_client_a):
    failed = auth_client_a.post("/api/tasks/", {"title": "Quick", "status": "resolved"}, format="json")
    assert failed.status_code == 400
    ok = auth_client_a.post(
        "/api/tasks/",
        {
            "title": "Quick restart",
            "status": "resolved",
            "type": "incident",
            "source": "quick",
            "root_cause": "OOM",
            "what_i_did": "Restarted pod",
            "commands": "kubectl delete pod x",
            "outcome": "Running",
        },
        format="json",
    )
    assert ok.status_code == 201
    assert ok.data["status"] == "resolved"


def test_create_from_recommendation(auth_client_a, org_a):
    account = CloudAccount.objects.create(
        organization=org_a,
        provider="aws",
        display_name="Prod",
        status=CloudAccount.Status.CONNECTED,
    )
    rec = Recommendation.objects.create(
        account=account,
        rule_id="idle-ec2",
        category="idle",
        title="Idle instance i-1",
        current_monthly_cost=40,
        estimated_monthly_cost=0,
        estimated_monthly_savings=40,
        confidence="high",
        severity="high",
    )
    resp = auth_client_a.post(
        "/api/tasks/from-source/",
        {"source": "recommendation", "recommendation_id": str(rec.id)},
        format="json",
    )
    assert resp.status_code == 201, resp.data
    assert resp.data["type"] == "cost_optimization"
    assert resp.data["title"] == "Reduce spend: Idle instance i-1"


def test_viewer_cannot_create_task(db, org_a, auth_client_a):
    from django.contrib.auth import get_user_model
    from rest_framework.test import APIClient

    User = get_user_model()
    viewer = User.objects.create_user(email="view@example.com", password="password-10-chars", name="Viewer")
    Membership.objects.create(user=viewer, organization=org_a, role=Membership.Role.VIEWER)
    client = APIClient()
    login = client.post("/api/auth/login/", {"email": viewer.email, "password": "password-10-chars"}, format="json")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
    resp = client.post("/api/tasks/", {"title": "Nope"}, format="json")
    assert resp.status_code == 403


def test_mine_scope(auth_client_a, org_a, user_a):
    Task.objects.create(
        organization=org_a,
        number=1,
        key="DOP-1",
        title="Mine",
        reporter=user_a,
        assignee=user_a,
    )
    other = Task.objects.create(
        organization=org_a,
        number=2,
        key="DOP-2",
        title="Other",
        reporter=user_a,
    )
    mine = auth_client_a.get("/api/tasks/?scope=mine")
    keys = {row["key"] for row in mine.data["results"]}
    assert "DOP-1" in keys
    assert "DOP-2" in keys  # reporter also counts as mine
    assert other.key == "DOP-2"


def test_task_summary_and_new_types(auth_client_a):
    created = auth_client_a.post(
        "/api/tasks/",
        {
            "title": "Rotate leftover secrets",
            "type": "toil",
            "priority": "p2",
            "pr_url": "https://github.com/acme/ops/pull/12",
        },
        format="json",
    )
    assert created.status_code == 201, created.data
    assert created.data["type"] == "toil"
    assert created.data["pr_url"] == "https://github.com/acme/ops/pull/12"
    summary = auth_client_a.get("/api/tasks/summary/?scope=all")
    assert summary.status_code == 200
    assert summary.data["open"] >= 1
    assert "hours_this_week" in summary.data
    assert "overdue" in summary.data
