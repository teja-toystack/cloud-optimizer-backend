from .base import Finding, Rule

_SKIP = {"vnet", "nsg", "nic", "dns", "networkwatcher", "dcr", "identity", "connections"}


class AzureIdlePaidRule(Rule):
    rule_id = "azure.idle.paid"
    providers = ("azure",)
    services = (
        "storage",
        "keyvault",
        "loganalytics",
        "servicebus",
        "cosmos",
        "disk",
        "publicip",
        "appservice",
        "function",
        "sql",
    )
    MIN_MONTHLY = 50

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        if resource.service in _SKIP:
            return None
        if resource.activity not in {"idle", "unknown"}:
            return None
        cost = float(resource.monthly_cost or 0)
        if cost < self.MIN_MONTHLY:
            return None
        return Finding(
            rule_id=self.rule_id,
            category="waste",
            title=f"Idle {resource.service} {resource.name or resource.provider_resource_id} is still billed",
            resource_id=resource.provider_resource_id,
            current_config={"activity": resource.activity, "state": resource.state},
            suggested_config={"action": "stop_or_delete"},
            current_monthly_cost=round(cost, 2),
            estimated_monthly_cost=0,
            confidence="medium",
            evidence={"why": "No CPU, I/O, or request signal, but Cost Management still shows spend."},
        )
