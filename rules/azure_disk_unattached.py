from .base import Finding, Rule

_DISK_RATES = {
    "Premium_LRS": 0.12,
    "Premium_ZRS": 0.144,
    "StandardSSD_LRS": 0.075,
    "StandardSSD_ZRS": 0.09,
    "Standard_LRS": 0.04,
    "PremiumV2_LRS": 0.10,
    "UltraSSD_LRS": 0.12,
}


class AzureDiskUnattachedRule(Rule):
    rule_id = "azure.disk.unattached"
    providers = ("azure",)
    services = ("disk",)

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.state not in {"available", "unattached"}:
            return None
        size_gb = float(resource.attributes.get("size_gb") or 0)
        sku = resource.resource_type or "Standard_LRS"
        rate = _DISK_RATES.get(sku, 0.08)
        monthly = round(size_gb * rate, 2)
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Unattached managed disk {resource.name or resource.provider_resource_id} ({int(size_gb)} GB)",
            resource_id=resource.provider_resource_id,
            current_config={"state": resource.state, "size_gb": size_gb, "sku": sku},
            suggested_config={"action": "snapshot_and_delete"},
            current_monthly_cost=monthly,
            estimated_monthly_cost=0,
            confidence="high",
            evidence={"why": "Managed disk is not attached to any VM and still incurs storage cost."},
        )
