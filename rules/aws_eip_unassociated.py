from .base import Finding, Rule


class EIPUnassociatedRule(Rule):
    rule_id = "aws.eip.unassociated"
    providers = ("aws",)
    services = ("eip",)

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.state != "unassociated":
            return None
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Unassociated Elastic IP {resource.name or resource.provider_resource_id}",
            resource_id=resource.provider_resource_id,
            current_config={"state": resource.state, "public_ip": resource.attributes.get("public_ip")},
            suggested_config={"action": "release"},
            current_monthly_cost=3.6,
            estimated_monthly_cost=0,
            confidence="high",
            evidence={"why": "AWS charges for Elastic IPs that are allocated but not attached to a running instance."},
        )
