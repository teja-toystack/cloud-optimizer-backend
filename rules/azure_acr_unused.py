from .base import Finding, Rule


class AzureAcrUnusedRule(Rule):
    rule_id = "azure.acr.unused"
    providers = ("azure",)
    services = ("containerregistry",)
    MIN_MONTHLY = 200

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        cost = float(resource.monthly_cost or 0)
        if cost < self.MIN_MONTHLY:
            return None
        pulls = metrics.get("requests")
        if pulls and pulls.datapoints >= 3 and (pulls.max or 0) > 0:
            return None
        sku = resource.resource_type or "Standard"
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Review unused Azure Container Registry {resource.name or resource.provider_resource_id}",
            resource_id=resource.provider_resource_id,
            current_config={"sku": sku, "monthly_cost": round(cost, 2)},
            suggested_config={"action": "downgrade_to_basic_or_delete"},
            current_monthly_cost=round(cost, 2),
            estimated_monthly_cost=0,
            confidence="medium",
            evidence={
                "why": "This registry is still billed every day, but no pull traffic was found. "
                "There are no AKS/VMs in inventory using it.",
                "pull_datapoints": getattr(pulls, "datapoints", 0) if pulls else 0,
            },
        )
