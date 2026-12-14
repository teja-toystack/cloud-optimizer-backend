from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request

from django.core.cache import cache


def peak_vcpus_used(vcpu: int, cpu_max: float) -> float:
    return vcpu * cpu_max / 100


def headroom_min_vcpu(peak: float) -> int:
    return max(1, math.ceil(peak * 1.3))


def family_key(sku: str) -> str:
    return re.sub(r"\d+", "", sku or "")


class AzurePricing:
    def __init__(self, credential, subscription_id: str):
        self.credential = credential
        self.subscription_id = subscription_id
        self._skus: dict[str, dict] | None = None

    def vcpu(self, sku: str) -> int | None:
        meta = self._sku_meta(sku)
        return meta.get("vcpu") if meta else None

    def memory_gb(self, sku: str) -> float | None:
        meta = self._sku_meta(sku)
        return meta.get("memory_gb") if meta else None

    def vm_monthly(self, sku: str, region: str, platform: str = "Linux") -> float | None:
        hourly = self._vm_hourly(sku, region, platform)
        if hourly is None:
            return None
        return round(hourly * 730, 4)

    def smallest_type_in_family(self, current: str, min_vcpu: int, min_memory_gb: float, region: str) -> str | None:
        family = family_key(current)
        candidates = []
        for sku, meta in self._all_skus().items():
            if family_key(sku) != family:
                continue
            if region and meta.get("locations") and region.lower() not in {loc.lower() for loc in meta["locations"]}:
                continue
            if meta["vcpu"] >= min_vcpu and meta["memory_gb"] >= min_memory_gb:
                candidates.append((meta["vcpu"], meta["memory_gb"], sku))
        if not candidates:
            return None
        candidates.sort()
        return candidates[0][2]

    def _vm_hourly(self, sku: str, region: str, platform: str) -> float | None:
        key = f"price:azure:{region}:{sku}:{platform}"
        cached = cache.get(key)
        if cached is not None:
            return float(cached)
        filt = (
            f"armRegionName eq '{region}' and armSkuName eq '{sku}' "
            "and priceType eq 'Consumption' and contains(meterName, 'Spot') eq false"
        )
        url = "https://prices.azure.com/api/retail/prices?" + urllib.parse.urlencode({"$filter": filt})
        try:
            with urllib.request.urlopen(url, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except Exception:
            return None
        items = payload.get("Items") or []
        want_windows = platform.lower() == "windows"
        prices = []
        for item in items:
            product = (item.get("productName") or "").lower()
            meter = (item.get("meterName") or "").lower()
            if "spot" in meter or "low priority" in meter or "dev/test" in product:
                continue
            is_windows = "windows" in product
            if want_windows != is_windows:
                continue
            try:
                prices.append(float(item.get("retailPrice") or 0))
            except (TypeError, ValueError):
                continue
        if not prices:
            return None
        price = min(p for p in prices if p > 0) if any(p > 0 for p in prices) else None
        if price is not None:
            cache.set(key, price, timeout=60 * 60 * 24)
        return price

    def _sku_meta(self, sku: str) -> dict | None:
        return self._all_skus().get(sku)

    def _all_skus(self) -> dict[str, dict]:
        if self._skus is not None:
            return self._skus
        cache_key = f"azure:vm-skus:{self.subscription_id}"
        cached = cache.get(cache_key)
        if cached:
            self._skus = cached
            return cached
        skus: dict[str, dict] = {}
        try:
            from azure.mgmt.compute import ComputeManagementClient

            client = ComputeManagementClient(self.credential, self.subscription_id)
            for item in client.resource_skus.list():
                if (item.resource_type or "") != "virtualMachines":
                    continue
                vcpu = _capability(item, "vCPUs")
                memory = _capability(item, "MemoryGB")
                if vcpu is None or memory is None:
                    continue
                skus[item.name] = {
                    "vcpu": int(float(vcpu)),
                    "memory_gb": float(memory),
                    "locations": list(item.locations or []),
                }
        except Exception:
            skus = {}
        self._skus = skus
        if skus:
            cache.set(cache_key, skus, timeout=60 * 60 * 24)
        return skus


def _capability(sku, name: str) -> str | None:
    for cap in sku.capabilities or []:
        if cap.name == name:
            return cap.value
    return None
