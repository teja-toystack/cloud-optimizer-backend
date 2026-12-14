from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

from azure.core.exceptions import HttpResponseError
from azure.mgmt.costmanagement import CostManagementClient
from azure.mgmt.costmanagement.models import (
    QueryAggregation,
    QueryDataset,
    QueryDefinition,
    QueryGrouping,
    QueryTimePeriod,
)
from azure.mgmt.resource import ResourceManagementClient, SubscriptionClient
from django.conf import settings

from cloud.base import CloudProvider, ConnectionTestResult, CostLine, DiscoveredResource, MetricStats

from . import footprint as azure_footprint
from . import inventory as azure_inventory
from .metrics import collect_metrics
from .pricing import AzurePricing
from .session import client_credential

_COST_HEADERS = {"ClientType": "CloudOptimizer"}
_COST_SCOPE_GAP_SECONDS = 16
_DAILY_WINDOW_DAYS = 30


class AzureProvider(CloudProvider):
    key = "azure"
    display_name = "Microsoft Azure"
    capabilities = {
        "has_memory_metrics": True,
        "has_resource_level_costs": True,
        "has_native_recommendations": False,
    }

    def __init__(self, account_config: dict, secret: dict | None):
        super().__init__(account_config, secret)
        self._credential = None
        self._discovered: list[DiscoveredResource] | None = None
        self._pricing = None

    @classmethod
    def onboarding_schema(cls) -> dict:
        return {
            "type": "object",
            "required": ["display_name", "tenant_id", "subscription_id", "client_id"],
            "properties": {
                "display_name": {"type": "string", "title": "Display name"},
                "tenant_id": {"type": "string", "title": "Directory (tenant) ID"},
                "subscription_id": {"type": "string", "title": "Subscription ID"},
                "client_id": {"type": "string", "title": "Application (client) ID"},
                "client_secret": {
                    "type": "string",
                    "title": "Client secret",
                    "description": "Stored encrypted. Never used to change Azure resources.",
                },
            },
        }

    @classmethod
    def onboarding_instructions(cls, context: dict) -> dict:
        template_url = f"{settings.BACKEND_PUBLIC_URL}/api/public/azure/readonly-role.json"
        return {
            "steps": [
                "Sign in to the Azure tenant that owns the subscription you want to add (any subscription).",
                "Open Azure Cloud Shell (or your terminal with az login).",
                "Replace SUBSCRIPTION_ID and run the first command. It prints tenant, appId, and password.",
                "Replace APP_ID with that appId and run the two role commands. Then paste the four values below.",
            ],
            "commands": [
                "az ad sp create-for-rbac --name CloudOptimizerReadOnly --role Reader --scopes /subscriptions/SUBSCRIPTION_ID",
                'az role assignment create --assignee APP_ID --role "Cost Management Reader" --scope /subscriptions/SUBSCRIPTION_ID',
                'az role assignment create --assignee APP_ID --role "Monitoring Reader" --scope /subscriptions/SUBSCRIPTION_ID',
            ],
            "field_map": [
                {"from": "tenant", "to": "Directory (tenant) ID"},
                {"from": "Subscription ID from the portal", "to": "Subscription ID"},
                {"from": "appId", "to": "Application (client) ID"},
                {"from": "password", "to": "Client secret"},
            ],
            "template_url": template_url,
            "portal_url": "https://portal.azure.com/#view/Microsoft_Azure_Billing/SubscriptionsBlade",
            "cloud_shell_url": "https://portal.azure.com/#cloudshell/",
            "role_names": ["Reader", "Cost Management Reader", "Monitoring Reader"],
        }

    def _cred(self):
        if self._credential is None:
            self._credential = client_credential(self.config, self.secret)
        return self._credential

    def _subscription_id(self) -> str:
        sub = self.config.get("subscription_id")
        if not sub:
            raise RuntimeError("Azure subscription_id is required")
        return sub

    def test_connection(self) -> ConnectionTestResult:
        missing = []
        account_id = self.config.get("subscription_id") or ""
        try:
            cred = self._cred()
            sub_id = self._subscription_id()
            subs = SubscriptionClient(cred)
            current = subs.subscriptions.get(sub_id)
            account_id = current.subscription_id
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=str(exc))

        probes = {
            "Reader": lambda: list(ResourceManagementClient(cred, sub_id).resource_groups.list()),
        }
        for perm, call in probes.items():
            try:
                call()
            except HttpResponseError as exc:
                if getattr(exc, "status_code", None) == 429:
                    continue
                if getattr(exc, "status_code", None) in {401, 403}:
                    missing.append(perm)
                else:
                    missing.append(f"{perm} ({exc})")
            except Exception as exc:
                missing.append(f"{perm} ({exc})")
        return ConnectionTestResult(
            ok=not missing,
            account_id=account_id,
            message="Connected" if not missing else "Missing permissions",
            missing_permissions=missing,
        )

    def list_regions(self) -> list[str]:
        regions = sorted({item.region or "global" for item in self._all_discovered()})
        return regions or ["global"]

    def default_scanners(self) -> set[str]:
        found = {item.service for item in self._all_discovered()}
        return found or {"storage"}

    def scanners_by_region(self, rows: list[dict]) -> dict[str, set[str]]:
        mapping: dict[str, set[str]] = {}
        for item in self._all_discovered():
            mapping.setdefault(item.region or "global", set()).add(item.service)
        extra = azure_footprint.scanners_by_region(rows, set(), list(mapping.keys()) or self.list_regions())
        for region, scanners in extra.items():
            mapping.setdefault(region, set()).update(scanners)
        return mapping

    def discover(self, region: str, services: set[str] | None = None) -> list[DiscoveredResource]:
        wanted = services or self.default_scanners()
        return [
            item
            for item in self._all_discovered()
            if (item.region or "global") == region and item.service in wanted
        ]

    def get_metrics(self, resource: DiscoveredResource, days: int) -> list[MetricStats]:
        return collect_metrics(self._cred(), self._subscription_id(), resource, days)

    def get_creation_events(self, start: date, end: date) -> list[dict]:
        from .creators import lookup_creation_events

        try:
            return lookup_creation_events(self._cred(), self._subscription_id(), start, end)
        except Exception:
            return []

    def get_costs(self, start: date, end: date) -> list[CostLine]:
        client = CostManagementClient(self._cred())
        scope = f"/subscriptions/{self._subscription_id()}"
        end = min(end, date.today())
        if end <= start:
            return []
        grouping = [
            QueryGrouping(type="Dimension", name="ResourceId"),
            QueryGrouping(type="Dimension", name="ServiceName"),
        ]
        lines: list[CostLine] = []
        for index, (window_start, window_end) in enumerate(_daily_windows(start, end)):
            if index:
                time.sleep(_COST_SCOPE_GAP_SECONDS)
            chunk = self._cost_query(client, scope, window_start, window_end, grouping)
            if chunk:
                lines.extend(chunk)
                continue
            fallback = [
                QueryGrouping(type="Dimension", name="ServiceName"),
                QueryGrouping(type="Dimension", name="ResourceGroupName"),
            ]
            time.sleep(_COST_SCOPE_GAP_SECONDS)
            lines.extend(self._cost_query(client, scope, window_start, window_end, fallback))
        return lines

    def _cost_query(self, client, scope, start: date, end: date, grouping) -> list[CostLine]:
        start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
        end_dt = datetime(end.year, end.month, end.day, tzinfo=timezone.utc)
        last_error = None
        for metric in ("Cost", "PreTaxCost"):
            definition = QueryDefinition(
                type="ActualCost",
                timeframe="Custom",
                time_period=QueryTimePeriod(from_property=start_dt, to=end_dt),
                dataset=QueryDataset(
                    granularity="Daily",
                    aggregation={"totalCost": QueryAggregation(name=metric, function="Sum")},
                    grouping=grouping,
                ),
            )
            try:
                result = _usage_with_retry(client, scope, definition)
            except HttpResponseError as exc:
                if getattr(exc, "status_code", None) == 429:
                    raise
                last_error = exc
                continue
            return _rows_to_lines(result, start, metric)
        if last_error:
            raise last_error
        return []

    def monthly_price(self, service: str, resource_type: str, region: str, **kw) -> float | None:
        if service != "vm":
            return None
        return self.pricing().vm_monthly(resource_type, region, kw.get("platform") or "Linux")

    def pricing(self) -> AzurePricing:
        if self._pricing is None:
            self._pricing = AzurePricing(self._cred(), self._subscription_id())
        return self._pricing

    def _all_discovered(self) -> list[DiscoveredResource]:
        if self._discovered is None:
            self._discovered = azure_inventory.discover_all(self._cred(), self._subscription_id())
            self._attach_vm_sizes()
        return self._discovered

    def _attach_vm_sizes(self):
        pricing = self.pricing()
        for item in self._discovered or []:
            if item.service != "vm":
                continue
            meta_vcpu = pricing.vcpu(item.resource_type)
            meta_mem = pricing.memory_gb(item.resource_type)
            if meta_vcpu:
                item.attributes["vcpu"] = meta_vcpu
            if meta_mem:
                item.attributes["memory_gb"] = meta_mem


def _daily_windows(start: date, end: date) -> list[tuple[date, date]]:
    windows: list[tuple[date, date]] = []
    cursor = start
    while cursor < end:
        window_end = min(cursor + timedelta(days=_DAILY_WINDOW_DAYS), end)
        windows.append((cursor, window_end))
        cursor = window_end
    return windows


def _retry_after_seconds(exc: HttpResponseError) -> int:
    headers = getattr(getattr(exc, "response", None), "headers", None) or {}
    waits: list[int] = []
    for key, value in headers.items():
        lowered = str(key).lower()
        if lowered != "retry-after" and "retry-after" not in lowered:
            continue
        try:
            waits.append(int(float(value)))
        except (TypeError, ValueError):
            continue
    return max(waits) if waits else 20


def _usage_with_retry(client, scope, definition, attempts: int = 4):
    delay = 20
    last_error = None
    for _ in range(attempts):
        try:
            return client.query.usage(scope, definition, headers=_COST_HEADERS)
        except HttpResponseError as exc:
            last_error = exc
            if getattr(exc, "status_code", None) != 429:
                raise
            time.sleep(min(max(_retry_after_seconds(exc), delay), 90))
            delay = min(delay * 2, 90)
    raise last_error


def _rows_to_lines(result, fallback_date: date, metric: str) -> list[CostLine]:
    if result is None:
        return []
    columns = [col.name for col in (result.columns or [])]
    lines: list[CostLine] = []
    for row in result.rows or []:
        data = dict(zip(columns, row))
        amount = float(data.get("Cost") or data.get("PreTaxCost") or data.get(metric) or 0)
        if amount == 0:
            continue
        raw_currency = str(data.get("Currency") or data.get("BillingCurrency") or "INR").strip().upper()
        currency = raw_currency if len(raw_currency) == 3 and raw_currency.isalpha() else "INR"
        charge = str(data.get("ChargeType") or "Usage")
        lines.append(
            CostLine(
                date=_parse_cost_date(data.get("UsageDate") or data.get("Date"), fallback_date),
                service=str(data.get("ServiceName") or ""),
                amount=amount,
                currency=currency,
                region=str(data.get("ResourceLocation") or data.get("ResourceGroupName") or "")
                .replace(" ", "")
                .lower(),
                resource_id=str(data.get("ResourceId") or ""),
                record_type=_charge_type(charge),
            )
        )
    return lines


def _charge_type(charge: str) -> str:
    lowered = (charge or "").lower()
    if "credit" in lowered:
        return "Credit"
    if "refund" in lowered:
        return "Refund"
    if "tax" in lowered:
        return "Tax"
    return "Usage"


def _parse_cost_date(raw, fallback: date) -> date:
    if raw is None:
        return fallback
    if isinstance(raw, date) and not isinstance(raw, datetime):
        return raw
    if isinstance(raw, datetime):
        return raw.date()
    text = str(int(raw)) if isinstance(raw, (int, float)) else str(raw)
    if len(text) == 8 and text.isdigit():
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return fallback
