"""Recent CloudTrail management events → last-seen activity on a resource."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

_CFG = Config(connect_timeout=3, read_timeout=8, retries={"max_attempts": 1, "mode": "standard"})

ACTIVITY_EVENTS = (
    "PutObject",
    "DeleteObject",
    "CopyObject",
    "PutBucketPolicy",
    "PutBucketWebsite",
    "PutBucketAcl",
    "CreateBucket",
    "CreateDistribution",
    "UpdateDistribution",
    "GetDistribution",
    "StartInstances",
    "StopInstances",
    "RebootInstances",
    "CreateFunction20150331",
    "UpdateFunctionCode20150331v2",
    "CreateDBInstance",
    "CreateTable",
    "CreateLoadBalancer",
    "CreateNatGateway",
    "AllocateAddress",
    "CreateVolume",
    "InvokeModel",
    "Converse",
)


def lookup_recent_activity(session, days: int = 30) -> list[dict]:
    client = session.client("cloudtrail", config=_CFG)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=max(1, min(days, 90)))
    found: list[dict] = []
    for name in ACTIVITY_EVENTS:
        found.extend(_lookup(client, start, end, name))
    return found


def apply_activity(resources, events: list[dict]) -> int:
    """Stamp last_trail_* on matching resources. Returns how many were updated."""
    if not events:
        return 0
    index = _event_index(events)
    updated = 0
    for resource in resources:
        hit = _best_match(resource, events, index)
        if not hit:
            continue
        attrs = dict(resource.attributes or {})
        attrs["last_trail_event"] = hit["event_name"]
        attrs["last_trail_at"] = _iso(hit.get("event_time"))
        attrs["last_trail_user"] = hit.get("principal") or ""
        desc = attrs.get("description") or ""
        stamp = attrs["last_trail_at"][:10] if attrs["last_trail_at"] else ""
        extra = f"CloudTrail {hit['event_name']}" + (f" {stamp}" if stamp else "")
        if extra not in desc:
            attrs["description"] = f"{desc} · {extra}".strip(" ·")
        resource.attributes = attrs
        updated += 1
    return updated


def _lookup(client, start, end, event_name: str) -> list[dict]:
    rows: list[dict] = []
    token = None
    pages = 0
    while pages < 3:
        kwargs = {
            "LookupAttributes": [{"AttributeKey": "EventName", "AttributeValue": event_name}],
            "StartTime": start,
            "EndTime": end,
            "MaxResults": 50,
        }
        if token:
            kwargs["NextToken"] = token
        try:
            resp = client.lookup_events(**kwargs)
        except BotoCoreError:
            break
        except ClientError as exc:
            code = (exc.response or {}).get("Error", {}).get("Code", "")
            if code in {"AccessDeniedException", "AccessDenied", "UnauthorizedOperation"}:
                break
            break
        for cloud_event in resp.get("Events") or []:
            try:
                detail = json.loads(cloud_event.get("CloudTrailEvent") or "{}")
            except json.JSONDecodeError:
                detail = {}
            identity = detail.get("userIdentity") or {}
            principal = identity.get("userName") or identity.get("arn") or cloud_event.get("Username") or ""
            ids = _ids(detail, cloud_event)
            if not ids:
                continue
            rows.append(
                {
                    "resource_ids": ids,
                    "event_name": cloud_event.get("EventName") or event_name,
                    "event_time": cloud_event.get("EventTime"),
                    "principal": principal,
                }
            )
        token = resp.get("NextToken")
        pages += 1
        if not token:
            break
    return rows


def _ids(detail: dict, cloud_event: dict) -> list[str]:
    ids: list[str] = []
    for item in cloud_event.get("Resources") or detail.get("resources") or []:
        rid = item.get("ResourceName") or item.get("ARN") or item.get("resourceName") or ""
        if rid:
            ids.append(str(rid))
    req = detail.get("requestParameters") or {}
    resp = detail.get("responseElements") or {}
    for key in (
        "bucketName",
        "id",
        "distributionId",
        "instanceId",
        "volumeId",
        "functionName",
        "dBInstanceIdentifier",
        "tableName",
        "loadBalancerName",
        "natGatewayId",
        "allocationId",
    ):
        value = req.get(key) or resp.get(key)
        if value:
            ids.append(str(value))
    instances = ((resp.get("instancesSet") or {}).get("items")) or []
    for inst in instances:
        if inst.get("instanceId"):
            ids.append(inst["instanceId"])
    dist = resp.get("distribution") or {}
    if dist.get("id"):
        ids.append(str(dist["id"]))
    return list(dict.fromkeys(ids))


def _event_index(events: list[dict]) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = {}
    for event in events:
        added: set[str] = set()
        for rid in event.get("resource_ids") or []:
            for key in _index_keys(rid):
                if key in added:
                    continue
                added.add(key)
                index.setdefault(key, []).append(event)
    return index


def _index_keys(value: str) -> set[str]:
    text = str(value).lower()
    keys = {text}
    path_parts = text.split("/")
    for i, part in enumerate(path_parts):
        if part:
            keys.add(part)
        if i:
            keys.add("/".join(path_parts[i:]))
    colon_parts = text.split(":")
    for i, part in enumerate(colon_parts):
        if part:
            keys.add(part)
        if i:
            keys.add(":".join(colon_parts[i:]))
    return keys


def _best_match(resource, events: list[dict], index: dict[str, list[dict]] | None = None) -> dict | None:
    rid = str(resource.provider_resource_id or "")
    name = str(getattr(resource, "name", "") or "")
    needles = {part.lower() for part in (rid, name) if part}
    if not needles:
        return None
    candidates: list[dict] = []
    seen: set[int] = set()
    if index is not None:
        for needle in needles:
            for event in index.get(needle) or ():
                marker = id(event)
                if marker in seen:
                    continue
                seen.add(marker)
                candidates.append(event)
    else:
        candidates = events
    best = None
    best_at = None
    for event in candidates:
        if not any(_matches(needle, event.get("resource_ids") or []) for needle in needles):
            continue
        stamp = event.get("event_time")
        if best is None or (stamp and best_at and stamp > best_at) or (stamp and not best_at):
            best = event
            best_at = stamp
    return best


def _matches(needle: str, ids: list[str]) -> bool:
    for item in ids:
        text = str(item).lower()
        if needle == text or text.endswith("/" + needle) or text.endswith(":" + needle) or needle in text.split("/"):
            return True
    return False


def _iso(value) -> str:
    if not value:
        return ""
    if isinstance(value, datetime):
        stamp = value
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.isoformat()
    return str(value)
