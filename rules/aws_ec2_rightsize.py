from cloud.aws.pricing import headroom_min_vcpu, peak_vcpus_used

from .base import Finding, Rule


class EC2RightsizeRule(Rule):
    rule_id = "aws.ec2.rightsize"
    providers = ("aws",)
    services = ("ec2",)

    CPU_P95_MAX = 40.0
    CPU_MAX_MAX = 60.0
    MEM_P95_MAX = 50.0
    MIN_DAYS = 14
    MIN_SAVINGS = 5

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.state != "running":
            return None
        cpu = metrics.get("cpu")
        if not cpu or cpu.datapoints < self.MIN_DAYS * 24:
            return None
        if cpu.p95 is None or cpu.max is None:
            return None
        if cpu.p95 >= self.CPU_P95_MAX or cpu.max >= self.CPU_MAX_MAX:
            return None

        mem = metrics.get("memory")
        if mem and mem.p95 is not None and mem.p95 >= self.MEM_P95_MAX:
            return None

        vcpu = resource.attributes.get("vcpu")
        if not vcpu:
            return None

        peak = peak_vcpus_used(vcpu, cpu.max)
        min_memory = 0.0
        if mem is None:
            current_mem = resource.attributes.get("memory_gb") or 0
            min_memory = max(1.0, current_mem / 2)
        else:
            used = (resource.attributes.get("memory_gb") or 0) * ((mem.p95 or 0) / 100)
            min_memory = max(1.0, used * 1.3)

        target = pricing.smallest_type_in_family(
            current=resource.resource_type,
            min_vcpu=headroom_min_vcpu(peak),
            min_memory_gb=min_memory,
            region=resource.region,
        )
        if not target or target == resource.resource_type:
            return None

        platform = resource.attributes.get("platform") or "Linux"
        current_cost = pricing.ec2_monthly(resource.resource_type, resource.region, platform)
        new_cost = pricing.ec2_monthly(target, resource.region, platform)
        if current_cost is None or new_cost is None or current_cost - new_cost < self.MIN_SAVINGS:
            return None

        return Finding(
            rule_id=self.rule_id,
            category="rightsize",
            title=f"Downsize {resource.name or resource.provider_resource_id} from {resource.resource_type} to {target}",
            resource_id=resource.provider_resource_id,
            current_config={"instance_type": resource.resource_type, "vcpu": vcpu},
            suggested_config={"instance_type": target, "vcpu": pricing.vcpu(target)},
            current_monthly_cost=round(current_cost, 2),
            estimated_monthly_cost=round(new_cost, 2),
            confidence="high" if mem else "medium",
            evidence={
                "window_days": 30,
                "cpu_p95": cpu.p95,
                "cpu_max": cpu.max,
                "peak_vcpus_used": round(peak, 2),
                "memory_p95": mem.p95 if mem else None,
                "memory_metrics_available": bool(mem),
                "in_auto_scaling_group": "aws:autoscaling:groupName" in (resource.tags or {}),
            },
        )
