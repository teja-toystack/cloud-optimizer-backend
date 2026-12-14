from dataclasses import dataclass


@dataclass
class Finding:
    rule_id: str
    category: str
    title: str
    resource_id: str | None
    current_config: dict
    suggested_config: dict
    current_monthly_cost: float
    estimated_monthly_cost: float
    confidence: str
    evidence: dict

    @property
    def savings(self) -> float:
        return round(self.current_monthly_cost - self.estimated_monthly_cost, 2)


class Rule:
    rule_id: str
    providers: tuple[str, ...]
    services: tuple[str, ...]

    def evaluate(self, resource, metrics: dict, pricing) -> Finding | None:
        raise NotImplementedError
