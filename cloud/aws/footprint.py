CE_SCANNERS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("amazon elastic compute cloud", "ec2 - other", "amazon elastic block store"), ("ec2", "ebs", "eip", "nat")),
    (("amazon relational database service",), ("rds",)),
    (("amazon simple storage service",), ("s3",)),
    (("aws lambda",), ("lambda",)),
    (("elastic load balancing",), ("elb",)),
    (("amazon dynamodb",), ("dynamodb",)),
    (("amazon virtual private cloud",), ("nat", "eip")),
    (("amazon cloudfront",), ("cloudfront",)),
]


def scanners_for_ce_service(name: str) -> set[str]:
    lowered = (name or "").lower()
    found: set[str] = set()
    for needles, scanners in CE_SCANNERS:
        if any(needle in lowered for needle in needles):
            found.update(scanners)
    return found


def scanners_by_region(rows: list[dict]) -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for row in rows:
        service = row.get("service") or ""
        region = row.get("region") or "global"
        scanners = scanners_for_ce_service(service)
        if not scanners:
            continue
        mapping.setdefault(region, set()).update(scanners)
        if "s3" in scanners:
            mapping.setdefault("global", set()).add("s3")
        if "cloudfront" in scanners:
            mapping.setdefault("global", set()).add("cloudfront")
    return mapping
