from .base import Finding, Rule


class EBSUnattachedRule(Rule):
    rule_id = "aws.ebs.unattached"
    providers = ("aws",)
    services = ("ebs",)

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.state != "available":
            return None
        size_gb = float(resource.attributes.get("size_gb") or 0)
        monthly = round(size_gb * 0.08, 2)
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Unattached EBS volume {resource.name or resource.provider_resource_id} ({int(size_gb)} GB)",
            resource_id=resource.provider_resource_id,
            current_config={"state": resource.state, "size_gb": size_gb, "type": resource.resource_type},
            suggested_config={"action": "snapshot_and_delete"},
            current_monthly_cost=monthly,
            estimated_monthly_cost=0,
            confidence="high",
            evidence={"why": "Volume is available (not attached to any instance) and still incurs storage cost."},
        )
