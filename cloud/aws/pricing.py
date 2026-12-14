from __future__ import annotations

import json
import math

from django.core.cache import cache

from .session import platform_session


FAMILY_SIZE_ORDER = [
    "nano",
    "micro",
    "small",
    "medium",
    "large",
    "xlarge",
    "2xlarge",
    "4xlarge",
    "8xlarge",
    "12xlarge",
    "16xlarge",
    "24xlarge",
    "32xlarge",
]


def split_instance_type(instance_type: str) -> tuple[str, str]:
    family, _, size = instance_type.partition(".")
    return family, size


class AWSPricing:
    def __init__(self, region: str):
        self.region = region
        self._session = platform_session()
        self._client = self._session.client("pricing", region_name="us-east-1")
        self._type_meta: dict[str, dict] = {}

    def vcpu(self, instance_type: str) -> int | None:
        meta = self._instance_meta(instance_type)
        return meta.get("vcpu") if meta else None

    def memory_gb(self, instance_type: str) -> float | None:
        meta = self._instance_meta(instance_type)
        return meta.get("memory_gb") if meta else None

    def ec2_monthly(self, instance_type: str, region: str, platform: str = "Linux") -> float | None:
        hourly = self._ec2_hourly(instance_type, region, platform)
        if hourly is None:
            return None
        return round(hourly * 730, 4)

    def _ec2_hourly(self, instance_type: str, region: str, platform: str) -> float | None:
        key = f"price:ec2:{region}:{instance_type}:{platform}"
        cached = cache.get(key)
        if cached is not None:
            return float(cached)
        try:
            resp = self._client.get_products(
                ServiceCode="AmazonEC2",
                Filters=[
                    {"Type": "TERM_MATCH", "Field": "instanceType", "Value": instance_type},
                    {"Type": "TERM_MATCH", "Field": "location", "Value": self._location(region)},
                    {"Type": "TERM_MATCH", "Field": "operatingSystem", "Value": platform},
                    {"Type": "TERM_MATCH", "Field": "tenancy", "Value": "Shared"},
                    {"Type": "TERM_MATCH", "Field": "preInstalledSw", "Value": "NA"},
                    {"Type": "TERM_MATCH", "Field": "capacitystatus", "Value": "Used"},
                ],
                MaxResults=1,
            )
        except Exception:
            return None
        price = self._extract_on_demand_hourly(resp.get("PriceList", []))
        if price is not None:
            cache.set(key, price, timeout=60 * 60 * 24)
        return price

    def smallest_type_in_family(
        self,
        current: str,
        min_vcpu: int,
        min_memory_gb: float,
        region: str,
    ) -> str | None:
        family, _ = split_instance_type(current)
        candidates = []
        for size in FAMILY_SIZE_ORDER:
            itype = f"{family}.{size}"
            meta = self._instance_meta(itype)
            if not meta:
                continue
            if meta["vcpu"] >= min_vcpu and meta["memory_gb"] >= min_memory_gb:
                candidates.append(itype)
                break
        if not candidates:
            return None
        return candidates[0]

    def _instance_meta(self, instance_type: str) -> dict | None:
        if instance_type in self._type_meta:
            return self._type_meta[instance_type]
        key = f"itype:{self.region}:{instance_type}"
        cached = cache.get(key)
        if cached:
            self._type_meta[instance_type] = cached
            return cached
        ec2 = self._session.client("ec2", region_name=self.region)
        try:
            resp = ec2.describe_instance_types(InstanceTypes=[instance_type])
        except Exception:
            return None
        types = resp.get("InstanceTypes") or []
        if not types:
            return None
        info = types[0]
        meta = {
            "vcpu": info["VCpuInfo"]["DefaultVCpus"],
            "memory_gb": info["MemoryInfo"]["SizeInMiB"] / 1024,
        }
        self._type_meta[instance_type] = meta
        cache.set(key, meta, timeout=60 * 60 * 24)
        return meta

    @staticmethod
    def _extract_on_demand_hourly(price_list: list) -> float | None:
        for raw in price_list:
            data = json.loads(raw) if isinstance(raw, str) else raw
            terms = data.get("terms", {}).get("OnDemand", {})
            for term in terms.values():
                for dim in term.get("priceDimensions", {}).values():
                    usd = dim.get("pricePerUnit", {}).get("USD")
                    if usd is not None:
                        return float(usd)
        return None

    @staticmethod
    def _location(region: str) -> str:
        mapping = {
            "us-east-1": "US East (N. Virginia)",
            "us-east-2": "US East (Ohio)",
            "us-west-1": "US West (N. California)",
            "us-west-2": "US West (Oregon)",
            "ap-south-1": "Asia Pacific (Mumbai)",
            "ap-southeast-1": "Asia Pacific (Singapore)",
            "ap-southeast-2": "Asia Pacific (Sydney)",
            "ap-northeast-1": "Asia Pacific (Tokyo)",
            "eu-west-1": "EU (Ireland)",
            "eu-central-1": "EU (Frankfurt)",
        }
        return mapping.get(region, region)


def peak_vcpus_used(vcpu: int, cpu_max: float) -> float:
    return vcpu * cpu_max / 100


def headroom_min_vcpu(peak: float) -> int:
    return max(1, math.ceil(peak * 1.3))
