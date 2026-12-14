from types import SimpleNamespace

from rules.aws_ec2_rightsize import EC2RightsizeRule


class FakePricing:
    def smallest_type_in_family(self, current, min_vcpu, min_memory_gb, region):
        return "m5.large"

    def ec2_monthly(self, instance_type, region, platform):
        return {"m5.xlarge": 140.16, "m5.large": 70.08}[instance_type]

    def vcpu(self, instance_type):
        return {"m5.xlarge": 4, "m5.large": 2}[instance_type]


def test_rightsize_triggers_for_low_cpu():
    resource = SimpleNamespace(
        state="running",
        name="web-prod-01",
        provider_resource_id="i-abc",
        resource_type="m5.xlarge",
        region="ap-south-1",
        attributes={"vcpu": 4, "memory_gb": 16, "platform": "Linux"},
        tags={},
    )
    cpu = SimpleNamespace(datapoints=14 * 24, p95=22.0, max=45.0)
    finding = EC2RightsizeRule().evaluate(resource, {"cpu": cpu}, FakePricing())
    assert finding is not None
    assert finding.suggested_config["instance_type"] == "m5.large"
    assert finding.savings == 70.08


def test_rightsize_skips_busy_cpu():
    resource = SimpleNamespace(
        state="running",
        name="busy",
        provider_resource_id="i-busy",
        resource_type="m5.xlarge",
        region="ap-south-1",
        attributes={"vcpu": 4, "memory_gb": 16, "platform": "Linux"},
        tags={},
    )
    cpu = SimpleNamespace(datapoints=14 * 24, p95=80.0, max=95.0)
    assert EC2RightsizeRule().evaluate(resource, {"cpu": cpu}, FakePricing()) is None
