from datetime import date, timedelta
from decimal import Decimal

from django.utils import timezone

from apps.costs.models import CostRecord
from apps.inventory.models import Resource
from apps.ownership.allocate import allocate_costs
from apps.ownership.engine import assign_owners, refresh_ownership
from apps.ownership.identity import describe_identity, is_cicd, map_principal
from apps.ownership.models import CreationEvent, ResourceOwnership
from apps.providers.models import CloudAccount


def _account(org_a):
    return CloudAccount.objects.create(
        organization=org_a,
        provider="azure",
        display_name="Toystack-azure",
        external_account_id="sub-1",
        status=CloudAccount.Status.CONNECTED,
    )


def _resource(account, rid, tags=None, service="vm"):
    now = timezone.now()
    return Resource.objects.create(
        account=account,
        provider_resource_id=rid,
        service=service,
        resource_type="Standard_D2s_v3",
        region="eastus",
        name=rid.rsplit("/", 1)[-1],
        tags=tags or {},
        first_seen_at=now,
        last_seen_at=now,
    )


def _cost(account, rid, amount, service="vm"):
    return CostRecord.objects.create(
        account=account,
        date=date.today(),
        service=service,
        resource_id=rid,
        amount=Decimal(str(amount)),
        currency="INR",
        record_type="Usage",
    )


def test_map_sso_email():
    raw = "arn:aws:sts::123:assumed-role/AWSReservedSSO_Admin_abc/rajesh@company.com"
    assert map_principal(raw) == "rajesh@company.com"


def test_cicd_github():
    assert is_cicd("arn:aws:iam::123:role/github-actions-deploy")


def test_tag_owner_is_high_confidence(org_a):
    account = _account(org_a)
    rid = "/subscriptions/x/vm/web"
    _resource(account, rid, tags={"Owner": "rajesh@company.com"})
    _cost(account, rid, 100)
    refresh_ownership(account)
    row = ResourceOwnership.objects.get(account=account, provider_resource_id=rid)
    assert row.owner == "rajesh@company.com"
    assert row.confidence == "high"
    assert row.source.startswith("tag:")


def test_creator_used_when_no_tag(org_a):
    account = _account(org_a)
    rid = "/subscriptions/x/vm/api"
    _resource(account, rid, tags={})
    CreationEvent.objects.create(
        account=account,
        provider_resource_id=rid,
        event_name="Microsoft.Compute/virtualMachines/write",
        event_time=timezone.now(),
        principal="anita@company.com",
        provider="azure",
        raw_identity="anita@company.com",
    )
    refresh_ownership(account)
    row = ResourceOwnership.objects.get(account=account, provider_resource_id=rid)
    assert row.owner == "anita@company.com"
    assert row.confidence == "medium"
    assert row.source == "creator"


def test_shared_cost_split_by_direct_share(org_a):
    account = _account(org_a)
    a = "/subscriptions/x/vm/a"
    b = "/subscriptions/x/vm/b"
    _resource(account, a, tags={"owner": "rajesh@company.com"})
    _resource(account, b, tags={"owner": "anita@company.com"})
    _cost(account, a, 75)
    _cost(account, b, 25)
    _cost(account, "", 40, service="Support")
    refresh_ownership(account)
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    by_user = {row["user"]: row for row in result["by_user"]}
    assert Decimal(by_user["rajesh@company.com"]["allocated"]) == Decimal("30.0000")
    assert Decimal(by_user["anita@company.com"]["allocated"]) == Decimal("10.0000")
    assert "Unowned" not in by_user or Decimal(by_user.get("Unowned", {}).get("total", "0")) == 0


def test_runtime_config_is_not_treated_as_create():
    from cloud.aws.creators import is_create_event

    assert not is_create_event("GetRuntimeManagementConfig")
    assert is_create_event("RunInstances")
    assert is_create_event("CreateBucket")


def test_service_split_when_cost_has_no_resource_id(org_a):
    account = _account(org_a)
    _resource(account, "i-a", tags={"owner": "abhilasha_toystack"}, service="ec2")
    _resource(account, "i-b", tags={}, service="ec2")
    _cost(account, "", 100, service="Amazon Elastic Compute Cloud - Compute")
    refresh_ownership(account)
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    by_user = {row["user"]: row for row in result["by_user"]}
    assert Decimal(by_user["abhilasha_toystack"]["direct"]) == Decimal("50.0000")
    assert Decimal(by_user["i-b"]["direct"]) == Decimal("50.0000")
    assert "Unowned" not in by_user


def test_untagged_resource_uses_instance_name(org_a):
    account = _account(org_a)
    _resource(account, "i-prod", tags={"Name": "toystack-prod"}, service="ec2")
    Resource.objects.filter(account=account, provider_resource_id="i-prod").update(name="toystack-prod")
    refresh_ownership(account)
    row = ResourceOwnership.objects.get(account=account, provider_resource_id="i-prod")
    assert row.owner == "toystack-prod"
    assert row.source == "resource_name"


def test_dashboard_override_survives_optimize_and_merges(org_a):
    account = _account(org_a)
    _resource(account, "i-a", tags={}, service="ec2")
    _resource(account, "i-b", tags={}, service="ec2")
    Resource.objects.filter(provider_resource_id="i-a").update(name="api-box")
    Resource.objects.filter(provider_resource_id="i-b").update(name="db-box")
    refresh_ownership(account)
    assign_owners(account, ["i-a", "i-b"], "hussain@toystack.ai")
    refresh_ownership(account)
    owners = set(ResourceOwnership.objects.filter(account=account).values_list("owner", flat=True))
    assert owners == {"hussain@toystack.ai"}
    _cost(account, "", 80, service="Amazon Elastic Compute Cloud - Compute")
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    by_user = {row["user"]: row for row in result["by_user"]}
    assert Decimal(by_user["hussain@toystack.ai"]["total"]) == Decimal("80.0000")


def test_by_user_includes_service_and_region(org_a):
    account = _account(org_a)
    _resource(account, "i-prod", tags={"Owner": "hussain"}, service="ec2")
    Resource.objects.filter(account=account, provider_resource_id="i-prod").update(region="ap-south-1", name="i-prod")
    _cost(account, "", 40, service="Amazon Elastic Compute Cloud - Compute")
    refresh_ownership(account)
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    by_user = {row["user"]: row for row in result["by_user"]}
    assert by_user["hussain"]["services"] == ["Amazon Elastic Compute Cloud - Compute"]
    assert "ap-south-1" in by_user["hussain"]["regions"]


def test_bedrock_bill_splits_to_iam_users(org_a):
    account = CloudAccount.objects.create(
        organization=org_a,
        provider="aws",
        display_name="Toystack-aws",
        external_account_id="123",
        status=CloudAccount.Status.CONNECTED,
    )
    now = timezone.now()
    Resource.objects.create(
        account=account,
        provider_resource_id="bedrock:ap-south-1:hussain",
        service="bedrock",
        resource_type="model-invocation",
        region="ap-south-1",
        name="hussain",
        attributes={"invocations": 90},
        monthly_cost=Decimal("90"),
        first_seen_at=now,
        last_seen_at=now,
    )
    Resource.objects.create(
        account=account,
        provider_resource_id="bedrock:ap-south-1:other",
        service="bedrock",
        resource_type="model-invocation",
        region="ap-south-1",
        name="other",
        attributes={"invocations": 10},
        monthly_cost=Decimal("10"),
        first_seen_at=now,
        last_seen_at=now,
    )
    refresh_ownership(account)
    _cost(account, "", 100, service="Amazon Bedrock")
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    by_user = {row["user"]: row for row in result["by_user"]}
    assert Decimal(by_user["hussain"]["direct"]) == Decimal("90.0000")
    assert Decimal(by_user["other"]["direct"]) == Decimal("10.0000")
    assert "Amazon Bedrock" in by_user["hussain"]["services"]


def test_bedrock_invoke_names():
    from cloud.aws.bedrock_usage import INVOKE_EVENT_NAMES

    assert "InvokeModel" in INVOKE_EVENT_NAMES
    assert "Converse" in INVOKE_EVENT_NAMES
    from cloud.aws.creators import is_create_event

    assert not is_create_event("InvokeModel")


def test_by_user_shows_iam_role(org_a):
    account = _account(org_a)
    rid = "i-role-1"
    _resource(account, rid, service="ec2")
    CreationEvent.objects.create(
        account=account,
        provider_resource_id=rid,
        event_name="RunInstances",
        event_time=timezone.now(),
        principal="arn:aws:sts::123456789012:assumed-role/DevRole/session",
        provider="aws",
        raw_identity="arn:aws:sts::123456789012:assumed-role/DevRole/session",
    )
    refresh_ownership(account)
    _cost(account, rid, 12, service="Amazon Elastic Compute Cloud - Compute")
    result = allocate_costs([account], date.today() - timedelta(days=1), date.today())
    named = [row for row in result["by_user"] if row["user"] != "Unowned"]
    assert named
    assert any(item.get("kind") == "IAM role" and item.get("name") == "DevRole" for item in named[0].get("identities") or [])


def test_describe_identity_user_and_role():
    user = describe_identity("arn:aws:iam::123456789012:user/hussain")
    role = describe_identity("arn:aws:sts::123456789012:assumed-role/CloudOptimizerReadOnly/session")
    assert user == {"kind": "IAM user", "name": "hussain", "raw": "arn:aws:iam::123456789012:user/hussain"}
    assert role["kind"] == "IAM role"
    assert role["name"] == "CloudOptimizerReadOnly"


def test_assign_owner_is_admin_only():
    from apps.accounts.permissions import IsOwnerOrAdmin
    from apps.costs.views import set_cost_owner

    assert IsOwnerOrAdmin in set_cost_owner.cls.permission_classes
