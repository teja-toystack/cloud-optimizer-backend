from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date


@dataclass
class DiscoveredResource:
    provider_resource_id: str
    service: str
    resource_type: str
    region: str
    name: str = ""
    state: str = ""
    tags: dict = field(default_factory=dict)
    attributes: dict = field(default_factory=dict)


@dataclass
class MetricStats:
    metric: str
    unit: str
    avg: float | None
    p95: float | None
    p99: float | None
    max: float | None
    datapoints: int


@dataclass
class CostLine:
    date: date
    service: str
    amount: float
    currency: str
    region: str = ""
    resource_id: str = ""
    record_type: str = "Usage"
    owner: str = ""


@dataclass
class ConnectionTestResult:
    ok: bool
    account_id: str = ""
    message: str = ""
    missing_permissions: list[str] = field(default_factory=list)


class CloudProvider(ABC):
    key: str
    display_name: str
    capabilities: dict = {
        "has_memory_metrics": False,
        "has_resource_level_costs": False,
        "has_native_recommendations": False,
    }

    def __init__(self, account_config: dict, secret: dict | None):
        self.config = account_config
        self.secret = secret or {}

    @classmethod
    @abstractmethod
    def onboarding_schema(cls) -> dict: ...

    @classmethod
    def onboarding_instructions(cls, context: dict) -> dict:
        return {}

    @abstractmethod
    def test_connection(self) -> ConnectionTestResult: ...

    @abstractmethod
    def list_regions(self) -> list[str]: ...

    @abstractmethod
    def discover(self, region: str) -> list[DiscoveredResource]: ...

    @abstractmethod
    def get_metrics(self, resource: DiscoveredResource, days: int) -> list[MetricStats]: ...

    @abstractmethod
    def get_costs(self, start: date, end: date) -> list[CostLine]: ...

    def get_creation_events(self, start: date, end: date) -> list[dict]:
        return []

    @abstractmethod
    def monthly_price(self, service: str, resource_type: str, region: str, **kw) -> float | None: ...

    def native_recommendations(self) -> list[dict]:
        return []

    def default_scanners(self) -> set[str]:
        return set()

    def scanners_by_region(self, rows: list[dict]) -> dict[str, set[str]]:
        return {}

    def discover_global(self, services: set[str] | None = None) -> list[DiscoveredResource]:
        return []

    def pricing(self):
        return None
