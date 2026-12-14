CE_SCANNERS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("virtual machines", "virtual machines licenses"), ("vm",)),
    (("virtual machine scale",), ("vmss",)),
    (("storage", "premium ssd", "standard ssd", "standard hdd", "disks", "disk storage"), ("disk", "storage")),
    (
        (
            "sql database",
            "azure sql",
            "azure database for postgresql",
            "azure database for mysql",
            "cosmos db",
        ),
        ("sql", "cosmos"),
    ),
    (("functions", "azure app service", "app service"), ("function", "appservice", "appserviceplan")),
    (("load balancer", "application gateway"), ("lb",)),
    (("virtual network", "bandwidth", "public ip", "ip addresses"), ("publicip", "vnet", "nic", "nsg", "nat")),
    (("azure kubernetes", "kubernetes service", "container"), ("aks", "aci", "containerapp")),
    (("key vault",), ("keyvault",)),
    (("redis cache", "cache for redis"), ("redis",)),
    (("event hubs", "service bus", "event grid"), ("eventhub", "servicebus", "eventgrid")),
    (("cognitive", "openai", "ai services"), ("cognitive",)),
    (("log analytics", "monitor"), ("loganalytics",)),
    (("backup", "recovery services"), ("backup",)),
    (("databricks", "synapse", "data factory"), ("databricks", "synapse", "datafactory")),
]


def scanners_for_cost_service(name: str) -> set[str]:
    lowered = (name or "").lower()
    found: set[str] = set()
    for needles, scanners in CE_SCANNERS:
        if any(needle in lowered for needle in needles):
            found.update(scanners)
    return found


def scanners_by_region(rows: list[dict], default: set[str], regions: list[str]) -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for row in rows:
        scanners = scanners_for_cost_service(row.get("service") or "")
        if not scanners:
            continue
        region = (row.get("region") or "global").replace(" ", "").lower()
        mapping.setdefault(region, set()).update(scanners)
    for region in regions:
        mapping.setdefault(region, set()).update(default)
    return mapping
