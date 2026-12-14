from types import SimpleNamespace

from rules.azure_acr_unused import AzureAcrUnusedRule
from rules.azure_disk_unattached import AzureDiskUnattachedRule
from rules.azure_idle_paid import AzureIdlePaidRule
from rules.azure_pip_unassociated import AzurePublicIpUnassociatedRule
from rules.azure_vm_rightsize import AzureVMRightsizeRule


class FakePricing:
    def smallest_type_in_family(self, current, min_vcpu, min_memory_gb, region):
        return "Standard_D2s_v3"

    def vm_monthly(self, sku, region, platform):
        return {"Standard_D4s_v3": 140.16, "Standard_D2s_v3": 70.08}[sku]

    def vcpu(self, sku):
        return {"Standard_D4s_v3": 4, "Standard_D2s_v3": 2}[sku]


def test_azure_disk_unattached():
    resource = SimpleNamespace(
        state="available",
        name="idle-disk",
        provider_resource_id="/subscriptions/x/disks/idle-disk",
        resource_type="Premium_LRS",
        attributes={"size_gb": 128},
    )
    finding = AzureDiskUnattachedRule().evaluate(resource, {}, None)
    assert finding is not None
    assert finding.savings == round(128 * 0.12, 2)


def test_azure_pip_unassociated():
    resource = SimpleNamespace(
        state="unassociated",
        name="orphan-pip",
        provider_resource_id="/subscriptions/x/publicIPAddresses/orphan-pip",
        attributes={"public_ip": "20.1.2.3"},
    )
    finding = AzurePublicIpUnassociatedRule().evaluate(resource, {}, None)
    assert finding is not None
    assert finding.savings == 3.65


def test_azure_rightsize_low_cpu():
    resource = SimpleNamespace(
        state="running",
        name="web",
        provider_resource_id="/subscriptions/x/vm/web",
        resource_type="Standard_D4s_v3",
        region="eastus",
        attributes={"vcpu": 4, "memory_gb": 16, "platform": "Linux"},
        tags={},
    )
    cpu = SimpleNamespace(datapoints=14 * 24, p95=22.0, max=45.0)
    finding = AzureVMRightsizeRule().evaluate(resource, {"cpu": cpu}, FakePricing())
    assert finding is not None
    assert finding.suggested_config["vm_size"] == "Standard_D2s_v3"


def test_azure_rightsize_skips_busy():
    resource = SimpleNamespace(
        state="running",
        name="busy",
        provider_resource_id="/subscriptions/x/vm/busy",
        resource_type="Standard_D4s_v3",
        region="eastus",
        attributes={"vcpu": 4, "memory_gb": 16, "platform": "Linux"},
        tags={},
    )
    cpu = SimpleNamespace(datapoints=14 * 24, p95=80.0, max=95.0)
    assert AzureVMRightsizeRule().evaluate(resource, {"cpu": cpu}, FakePricing()) is None


def test_azure_acr_unused_without_pulls():
    resource = SimpleNamespace(
        name="toystackcoredev",
        provider_resource_id="/subscriptions/x/registries/toystackcoredev",
        resource_type="Standard",
        monthly_cost="3216.45",
    )
    finding = AzureAcrUnusedRule().evaluate(resource, {}, None)
    assert finding is not None
    assert finding.savings == 3216.45


def test_azure_acr_skips_when_pulls_exist():
    resource = SimpleNamespace(
        name="busy",
        provider_resource_id="/subscriptions/x/registries/busy",
        resource_type="Standard",
        monthly_cost="3216.45",
    )
    pulls = SimpleNamespace(datapoints=30, max=12, avg=4)
    assert AzureAcrUnusedRule().evaluate(resource, {"requests": pulls}, None) is None


def test_azure_idle_paid():
    resource = SimpleNamespace(
        name="cold-storage",
        service="storage",
        state="active",
        activity="idle",
        provider_resource_id="/subscriptions/x/storage/cold",
        monthly_cost="80",
    )
    finding = AzureIdlePaidRule().evaluate(resource, {}, None)
    assert finding is not None
    assert finding.savings == 80.0
