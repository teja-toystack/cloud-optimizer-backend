from django.db import connection
from django.db.utils import ProgrammingError

from apps.inventory.models import Resource
from apps.costs.models import CostRecord
from cloud.owners import owner_from_tags_with_key, resource_keys

from .identity import DEVOPS_TEAM, apply_identity_maps, is_cicd, map_principal
from .models import CreationEvent, IdentityMap, OwnershipOverride, ResourceOwnership


def assign_owners(account, resource_ids: list[str], owner: str, user=None) -> int:
    label = (owner or "").strip()[:120]
    if not label:
        return 0
    count = 0
    for rid in resource_ids:
        rid = (rid or "").strip()
        if not rid:
            continue
        OwnershipOverride.objects.update_or_create(
            account=account,
            provider_resource_id=rid,
            defaults={"owner": label, "updated_by": user},
        )
        count += 1
    if count:
        refresh_ownership(account)
    return count


def refresh_ownership(account) -> int:
    maps = list(IdentityMap.objects.filter(organization=account.organization))
    creators = _latest_creators(account)
    overrides = _override_index(account)
    resources = list(
        Resource.objects.filter(account=account, deleted_at__isnull=True).only(
            "provider_resource_id", "tags", "name"
        )
    )
    seen: set[str] = set()
    rows: list[ResourceOwnership] = []

    for resource in resources:
        rid = resource.provider_resource_id
        seen.add(rid)
        rows.append(
            _ownership_row(
                account,
                rid,
                resource.tags or {},
                creators,
                maps,
                overrides,
                resource_name=resource.name or "",
            )
        )

    extra_ids = set(
        CostRecord.objects.filter(account=account).exclude(resource_id="").values_list("resource_id", flat=True)
    )
    extra_ids |= set(creators)
    for rid in extra_ids:
        if not rid or rid in seen:
            continue
        if any(rid.lower() == existing.lower() for existing in seen):
            continue
        rows.append(_ownership_row(account, rid, {}, creators, maps, overrides, resource_name=""))

    ResourceOwnership.objects.filter(account=account).delete()
    ResourceOwnership.objects.bulk_create(rows, batch_size=500)
    _stamp_cost_owners(account)
    return len(rows)


def _latest_creators(account) -> dict[str, CreationEvent]:
    latest: dict[str, CreationEvent] = {}
    for event in CreationEvent.objects.filter(account=account).order_by("event_time"):
        latest[event.provider_resource_id] = event
        for key in resource_keys(event.provider_resource_id):
            latest[key] = event
    return latest


def _override_index(account) -> dict[str, str]:
    index: dict[str, str] = {}
    try:
        rows = OwnershipOverride.objects.filter(account=account).exclude(owner="")
        for row in rows:
            index[row.provider_resource_id] = row.owner
            for key in resource_keys(row.provider_resource_id):
                index[key] = row.owner
    except ProgrammingError:
        connection.rollback()
        return {}
    return index


def _find_override(rid: str, overrides: dict[str, str]) -> str:
    if rid in overrides:
        return overrides[rid]
    for key in resource_keys(rid):
        if key in overrides:
            return overrides[key]
    return ""


def _find_creator(rid: str, creators: dict) -> CreationEvent | None:
    if rid in creators:
        return creators[rid]
    for key in resource_keys(rid):
        if key in creators:
            return creators[key]
    return None


def _fallback_name(rid: str, resource_name: str) -> str:
    name = (resource_name or "").strip()
    if name:
        return name[:120]
    raw = (rid or "").strip()
    if not raw:
        return ""
    if "/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    if ":" in raw:
        raw = raw.rsplit(":", 1)[-1]
    return raw[:120]


def _ownership_row(account, rid: str, tags: dict, creators: dict, maps, overrides, resource_name="") -> ResourceOwnership:
    owner, tag_key = owner_from_tags_with_key(tags)
    if owner:
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner=owner,
            team="",
            confidence=ResourceOwnership.Confidence.HIGH,
            source=f"tag:{tag_key}",
        )

    edited = _find_override(rid, overrides)
    if edited:
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner=edited,
            team="",
            confidence=ResourceOwnership.Confidence.HIGH,
            source="dashboard",
        )

    event = _find_creator(rid, creators)
    raw = (event.raw_identity or event.principal) if event else ""
    mapped_owner, mapped_team = apply_identity_maps(raw, maps) if raw else ("", "")
    if mapped_owner:
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner=mapped_owner,
            team=mapped_team or DEVOPS_TEAM,
            confidence=ResourceOwnership.Confidence.MEDIUM,
            source="identity_map",
        )
    if raw and is_cicd(raw):
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner="",
            team=DEVOPS_TEAM,
            confidence=ResourceOwnership.Confidence.MEDIUM,
            source="cicd",
        )
    person = map_principal(raw) if raw else ""
    if person:
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner=person,
            team="",
            confidence=ResourceOwnership.Confidence.MEDIUM,
            source="creator",
        )

    name = _fallback_name(rid, resource_name)
    if name:
        return ResourceOwnership(
            account=account,
            provider_resource_id=rid,
            owner=name,
            team="",
            confidence=ResourceOwnership.Confidence.LOW,
            source="resource_name",
        )
    return ResourceOwnership(
        account=account,
        provider_resource_id=rid,
        owner="",
        team=DEVOPS_TEAM,
        confidence=ResourceOwnership.Confidence.LOW,
        source="default_team",
    )


def _stamp_cost_owners(account) -> None:
    lookup: dict[str, str] = {}
    for row in ResourceOwnership.objects.filter(account=account).only("provider_resource_id", "owner"):
        if not row.owner:
            continue
        lookup[row.provider_resource_id] = row.owner
        for key in resource_keys(row.provider_resource_id):
            lookup[key] = row.owner
    updates = []
    for record in CostRecord.objects.filter(account=account).only("id", "resource_id", "owner"):
        owner = ""
        for key in resource_keys(record.resource_id):
            if key in lookup:
                owner = lookup[key]
                break
        if owner != record.owner:
            record.owner = owner
            updates.append(record)
    if updates:
        CostRecord.objects.bulk_update(updates, ["owner"], batch_size=500)
