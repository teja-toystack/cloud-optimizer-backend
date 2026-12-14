from .base import Finding, Rule


class AzurePublicIpUnassociatedRule(Rule):
    rule_id = "azure.pip.unassociated"
    providers = ("azure",)
    services = ("publicip",)

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.state != "unassociated":
            return None
        monthly = 3.65
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Unassociated public IP {resource.name or resource.attributes.get('public_ip') or resource.provider_resource_id}",
            resource_id=resource.provider_resource_id,
            current_config={"state": resource.state, "public_ip": resource.attributes.get("public_ip")},
            suggested_config={"action": "delete"},
            current_monthly_cost=monthly,
            estimated_monthly_cost=0,
            confidence="high",
            evidence={"why": "Azure charges for a static public IP that is allocated but not attached to a NIC, VM, or load balancer."},
        )
