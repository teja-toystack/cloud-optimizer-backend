from collections import defaultdict
from decimal import Decimal

from django.db.models import Sum

from apps.costs.models import CostRecord
from apps.inventory.models import Resource
from cloud.owners import resource_keys

from .identity import describe_identity
from .models import CreationEvent, ResourceOwnership

UNOWNED = "Unowned"
DEVOPS = "DevOps"

CE_TO_INVENTORY = {
    "amazon elastic compute cloud - compute": ("ec2",),
    "ec2 - other": ("ebs", "eip", "nat", "ec2"),
    "amazon elastic block store": ("ebs",),
    "amazon relational database service": ("rds",),
    "amazon simple storage service": ("s3",),
    "amazon dynamodb": ("dynamodb",),
    "amazon virtual private cloud": ("vpc",),
    "amazon elastic load balancing": ("elb", "elbv2"),
    "aws lambda": ("lambda",),
    "amazon elastic container service": ("ecs",),
    "amazon elastic kubernetes service": ("eks",),
    "amazon elasticip": ("eip",),
    "amazon bedrock": ("bedrock",),
}


_SOURCE_LABEL = {
    "creator": "CloudTrail",
    "identity_map": "CloudTrail",
    "dashboard": "assigned name",
    "resource_name": "resource name",
    "cicd": "CI/CD role",
    "default_team": "",
}


def _owner_identities(accounts) -> tuple[dict[str, list[dict]], dict[str, str]]:
    principals: dict[str, str] = {}
    for event in CreationEvent.objects.filter(account__in=accounts).order_by("event_time"):
        raw = event.raw_identity or event.principal
        if not raw:
            continue
        principals[event.provider_resource_id] = raw
        for key in resource_keys(event.provider_resource_id):
            principals[key] = raw
    by_owner: dict[str, dict[str, dict]] = defaultdict(dict)
    sources: dict[str, str] = {}
    for row in ResourceOwnership.objects.filter(account__in=accounts).exclude(owner=""):
        raw = principals.get(row.provider_resource_id)
        if not raw:
            for key in resource_keys(row.provider_resource_id):
                if key in principals:
                    raw = principals[key]
                    break
        identity = describe_identity(raw) if raw else None
        if identity is None and row.source in {"creator", "identity_map", "cicd"}:
            identity = describe_identity(row.owner)
        if identity:
            by_owner[row.owner][f"{identity['kind']}:{identity['name']}"] = identity
        if row.owner not in sources:
            if str(row.source or "").startswith("tag:"):
                sources[row.owner] = "AWS/Azure tag"
            else:
                sources[row.owner] = _SOURCE_LABEL.get(row.source, row.source or "")
    return {owner: list(items.values())[:5] for owner, items in by_owner.items()}, sources


def _identity_label(identities: list[dict]) -> str:
    return " · ".join(f"{item['kind']} {item['name']}" for item in identities if item.get("name"))


def _index_ownership(accounts) -> dict[str, ResourceOwnership]:
    index: dict[str, ResourceOwnership] = {}
    for row in ResourceOwnership.objects.filter(account__in=accounts):
        index[row.provider_resource_id] = row
        for key in resource_keys(row.provider_resource_id):
            index[key] = row
    return index


def _match(rid: str, index: dict) -> ResourceOwnership | None:
    if not rid:
        return None
    if rid in index:
        return index[rid]
    for key in resource_keys(rid):
        if key in index:
            return index[key]
    return None


def _ce_services(ce_service: str) -> tuple[str, ...]:
    key = (ce_service or "").strip().lower()
    if key in CE_TO_INVENTORY:
        return CE_TO_INVENTORY[key]
    if "bedrock" in key or "anthropic" in key or key.startswith("claude"):
        return ("bedrock",)
    return (key,)


def _inventory_rows(accounts) -> list[dict]:
    ownership = {
        row.provider_resource_id: row
        for row in ResourceOwnership.objects.filter(account__in=accounts).only(
            "provider_resource_id", "owner", "source", "account_id"
        )
    }
    rows = []
    for resource in Resource.objects.filter(account__in=accounts, deleted_at__isnull=True).only(
        "provider_resource_id", "service", "name", "region", "monthly_cost", "account_id", "attributes"
    ):
        owned = ownership.get(resource.provider_resource_id)
        attrs = resource.attributes or {}
        weight = Decimal(str(resource.monthly_cost or attrs.get("invocations") or 1))
        if weight <= 0:
            weight = Decimal("1")
        rows.append(
            {
                "rid": resource.provider_resource_id,
                "service": (resource.service or "").lower(),
                "name": (resource.name or resource.provider_resource_id)[:120],
                "region": (resource.region or "")[:50],
                "account_id": str(resource.account_id),
                "owner": (owned.owner if owned else ""),
                "source": (owned.source if owned else ""),
                "weight": weight,
            }
        )
    return rows


def _service_weights(rows: list[dict]) -> tuple[dict[str, dict[str, Decimal]], dict[str, Decimal]]:
    named: dict[str, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: Decimal("0")))
    unowned: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    for row in rows:
        if row["owner"]:
            named[row["service"]][row["owner"]] += row["weight"]
        else:
            unowned[row["service"]] += row["weight"]
    return named, unowned


def _apply_service_split(
    amount: Decimal,
    service: str,
    named_weights: dict[str, dict[str, Decimal]],
    unowned_weights: dict[str, Decimal],
) -> tuple[dict[str, Decimal], Decimal] | None:
    owners: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    leftover = Decimal("0")
    total = Decimal("0")
    for key in _ce_services(service):
        for owner, weight in named_weights.get(key, {}).items():
            owners[owner] += weight
            total += weight
        leftover += unowned_weights.get(key, Decimal("0"))
        total += unowned_weights.get(key, Decimal("0"))
    if total <= 0:
        return None
    shares = {owner: (amount * weight / total).quantize(Decimal("0.0001")) for owner, weight in owners.items()}
    unowned_share = (amount * leftover / total).quantize(Decimal("0.0001"))
    return shares, unowned_share


def allocate_costs(accounts, start, end) -> dict:
    usage = CostRecord.objects.filter(
        account__in=accounts, date__gte=start, date__lte=end, record_type="Usage"
    )
    index = _index_ownership(accounts)
    inventory = _inventory_rows(accounts)
    identities_by_owner, sources_by_owner = _owner_identities(accounts)
    named_weights, unowned_weights = _service_weights(inventory)
    resource_meta: dict[tuple[str, str, str], dict] = {}
    direct_user: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    allocated: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    team_direct: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    user_conf: dict[str, str] = {}
    conf_totals = {"high": Decimal("0"), "medium": Decimal("0"), "low": Decimal("0"), "unowned": Decimal("0")}
    unowned_rows: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    user_services: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    user_resources: dict[tuple[str, str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    user_service_names: dict[str, set[str]] = defaultdict(set)
    user_region_names: dict[str, set[str]] = defaultdict(set)
    shared = Decimal("0")
    usage_total = Decimal("0")
    used_service_split = False
    missing_resource_ids = False

    grouped = usage.values("resource_id", "service").annotate(total=Sum("amount"))
    for row in grouped:
        amount = row["total"] or Decimal("0")
        usage_total += amount
        rid = row["resource_id"] or ""
        service = row["service"] or "Unknown"
        owned = _match(rid, index)
        if owned and owned.owner:
            direct_user[owned.owner] += amount
            user_conf[owned.owner] = owned.confidence
            conf_totals[owned.confidence] += amount
            user_services[(owned.owner, service)] += amount
            user_resources[(owned.owner, rid or "unknown", service)] += amount
            user_service_names[owned.owner].add(service)
            resource_meta[(owned.owner, rid or "unknown", service)] = {
                "account_id": str(owned.account_id),
                "resource_name": rid,
                "region": "",
                "source": owned.source,
                "editable": not owned.source.startswith("tag:"),
            }
            if owned.team:
                team_direct[owned.team] += amount
            continue
        if owned and owned.team:
            team_direct[owned.team] += amount
            conf_totals[owned.confidence] += amount
            continue
        if rid:
            unowned_rows[(rid, service)] += amount
            conf_totals["unowned"] += amount
            continue
        missing_resource_ids = True
        split = _apply_service_split(amount, service, named_weights, unowned_weights)
        if not split:
            shared += amount
            continue
        shares, unowned_share = split
        used_service_split = True
        for owner, share in shares.items():
            if share <= 0:
                continue
            direct_user[owner] += share
            sources = [item["source"] for item in inventory if item["owner"] == owner]
            if any(str(src).startswith("tag:") or src == "dashboard" for src in sources):
                conf = "high"
            elif any(src in {"creator", "identity_map"} for src in sources):
                conf = "medium"
            else:
                conf = "low"
            if user_conf.get(owner) != "high":
                user_conf[owner] = conf
            conf_totals[conf] += share
            user_services[(owner, service)] += share
            user_service_names[owner].add(service)
        keys = set(_ce_services(service))
        matching = [item for item in inventory if item["service"] in keys]
        total_w = sum((item["weight"] for item in matching), Decimal("0"))
        if total_w > 0:
            for item in matching:
                piece = (amount * item["weight"] / total_w).quantize(Decimal("0.0001"))
                if piece <= 0:
                    continue
                label = item["owner"] or UNOWNED
                user_resources[(label, item["rid"], service)] += piece
                if item.get("region"):
                    user_region_names[label].add(item["region"])
                user_service_names[label].add(service)
                resource_meta[(label, item["rid"], service)] = {
                    "account_id": item["account_id"],
                    "resource_name": item["name"],
                    "region": item.get("region") or "",
                    "source": item["source"] or "resource_name",
                    "editable": not str(item["source"] or "").startswith("tag:"),
                }
        if unowned_share > 0:
            unowned_rows[("", service)] += unowned_share
            conf_totals["unowned"] += unowned_share

    named_direct = sum(direct_user.values(), Decimal("0"))
    unowned = sum(unowned_rows.values(), Decimal("0"))
    if named_direct > 0 and shared > 0 and not used_service_split:
        for user, amount in direct_user.items():
            allocated[user] = (amount / named_direct * shared).quantize(Decimal("0.0001"))
    else:
        unowned += shared
        conf_totals["unowned"] += shared
        if shared > 0:
            unowned_rows[("", "shared")] += shared
        shared = Decimal("0")

    mapped = usage_total - conf_totals["unowned"]
    mapped_pct = int(round((mapped / usage_total) * 100)) if usage_total else 0
    high_pct = int(round((conf_totals["high"] / usage_total) * 100)) if usage_total else 0
    medium_pct = int(round((conf_totals["medium"] / usage_total) * 100)) if usage_total else 0
    low_pct = int(round((conf_totals["low"] / usage_total) * 100)) if usage_total else 0

    by_user = []
    for user, direct in sorted(direct_user.items(), key=lambda item: item[1] + allocated[item[0]], reverse=True):
        alloc = allocated.get(user, Decimal("0"))
        identities = identities_by_owner.get(user) or []
        by_user.append(
            {
                "user": user,
                "team": "",
                "direct": str(direct),
                "allocated": str(alloc),
                "total": str(direct + alloc),
                "confidence": user_conf.get(user, "medium"),
                "services": sorted(user_service_names.get(user, [])),
                "regions": sorted(user_region_names.get(user, [])),
                "identities": identities,
                "identity_label": _identity_label(identities),
                "source_label": sources_by_owner.get(user) or "",
            }
        )
    if unowned > 0:
        by_user.append(
            {
                "user": UNOWNED,
                "team": "",
                "direct": str(unowned),
                "allocated": "0",
                "total": str(unowned),
                "confidence": "unowned",
            }
        )

    by_team = [
        {
            "team": team,
            "direct": str(amount),
            "allocated": "0",
            "total": str(amount),
        }
        for team, amount in sorted(team_direct.items(), key=lambda item: item[1], reverse=True)
        if amount > 0
    ]

    unowned_list = [
        {"resource_id": rid or "(shared / no resource id)", "service": service, "total": str(amount)}
        for (rid, service), amount in sorted(unowned_rows.items(), key=lambda item: item[1], reverse=True)[:40]
    ]

    return {
        "by_user": by_user,
        "by_team": by_team,
        "by_user_assigned": sum(1 for row in by_user if row["user"] != UNOWNED),
        "unowned": unowned_list,
        "confidence": {
            "mapped_pct": mapped_pct,
            "high_pct": high_pct,
            "medium_pct": medium_pct,
            "low_pct": low_pct,
            "unowned_pct": max(0, 100 - mapped_pct),
            "label": f"{mapped_pct}% of spend high/medium/low mapped"
            if usage_total
            else "No spend in this window",
        },
        "user_services": [
            {"user": user, "service": service, "total": str(amount)}
            for (user, service), amount in sorted(user_services.items(), key=lambda item: item[1], reverse=True)[:80]
        ],
        "user_resources": [
            {
                "user": user,
                "resource_id": rid,
                "service": service,
                "total": str(amount),
                **(
                    resource_meta.get((user, rid, service))
                    or {"account_id": "", "resource_name": rid, "region": "", "source": "", "editable": True}
                ),
            }
            for (user, rid, service), amount in sorted(user_resources.items(), key=lambda item: item[1], reverse=True)[
                :80
            ]
        ],
        "shared_split": str(sum(allocated.values(), Decimal("0"))),
        "ownership_hint": _hint(
            usage_total,
            named_direct,
            bool(index),
            unowned,
            unowned_rows,
            missing_resource_ids,
            used_service_split,
        ),
    }


def _hint(
    usage_total,
    named_direct,
    has_ownership,
    unowned,
    unowned_rows,
    missing_resource_ids=False,
    used_service_split=False,
) -> str:
    if not usage_total:
        return "No spend in this window. Pick dates and run Optimize."
    if used_service_split:
        return (
            "Each row is a resource name until an admin assigns it to a person. "
            "Same person name groups those costs. Bedrock uses CloudTrail (who called the API), not an instance."
        )
    no_id = sum(amount for (rid, _service), amount in unowned_rows.items() if not rid)
    if named_direct == 0 and (missing_resource_ids or no_id >= usage_total * Decimal("0.5")):
        return (
            "This spend has no resource IDs from Cost Explorer, so it cannot be tied to IAM users. "
            "Those console users are logins, not bills. Enable Cost Explorer resource-level data "
            "(Billing → Cost Management Preferences), keep CloudTrail on, tag resources with owner, "
            "then Optimize again."
        )
    if named_direct == 0 and not has_ownership:
        return "Ownership has not been built yet. Click Optimize on the account, then refresh this page."
    if named_direct == 0:
        return (
            "IAM users in the AWS console do not appear here until a billed resource is tagged "
            "(owner / CreatedBy) or CloudTrail shows who created it. Re-run Optimize after the "
            "read-only role includes cloudtrail:LookupEvents."
        )
    if unowned > 0:
        return "Some spend is Unowned. Tag those resources with owner, or re-run Optimize so CloudTrail creators can fill in."
    return ""
