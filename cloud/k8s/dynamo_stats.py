from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

from .resources import as_float, gigabytes, mebibytes, millicores

_CFG = Config(connect_timeout=3, read_timeout=20, retries={"max_attempts": 2, "mode": "standard"})


def dynamo_configured() -> bool:
    return bool(
        settings.DYNAMO_TABLE
        and (settings.AWS_REGION_DYNAMO or settings.AWS_REGION)
        and settings.AWS_ACCESS_KEY_ID_DYANMOLOGS
        and settings.AWS_SECRET_ACCESS_KEY_DYANMOLOGS
    )


def _table():
    import boto3

    dynamodb = boto3.resource(
        "dynamodb",
        aws_access_key_id=settings.AWS_ACCESS_KEY_ID_DYANMOLOGS,
        aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY_DYANMOLOGS,
        region_name=settings.AWS_REGION_DYNAMO or settings.AWS_REGION or "ap-south-1",
        config=_CFG,
    )
    return dynamodb.Table(settings.DYNAMO_TABLE or "deployment-stats-details-prod")


def parse_raw(item: dict | None) -> dict | None:
    if not item:
        return None
    raw = item.get("raw_data") or {}
    if not isinstance(raw, dict):
        raw = {}
    timestamp = item.get("timestamp") or raw.get("timestamp")
    namespace = item.get("namespace") or raw.get("Namespace") or ""
    return {
        "namespace": namespace,
        "metrics_at": timestamp,
        "timestamp": timestamp,
        "status": raw.get("status") or "",
        "cpu_used_m": millicores(raw.get("total_cpu_used")),
        "cpu_alloted_m": millicores(raw.get("total_cpu_alloted")),
        "memory_used_mi": mebibytes(raw.get("total_memory_used")),
        "memory_alloted_mi": mebibytes(raw.get("total_memory_alloted")),
        "storage_used_gb": gigabytes(raw.get("total_storage_used_gb")),
        "storage_alloted_gb": gigabytes(raw.get("total_storage_alloted_gb")),
        "network_received_gb": as_float(raw.get("total_network_received_gb")),
        "network_transmit_gb": as_float(raw.get("total_network_transmit_gb")),
        "metrics_source": "dynamodb",
    }


def _query(table, namespace: str, *, start: str | None = None, end: str | None = None, forward: bool = False, limit: int = 1):
    kwargs = {
        "KeyConditionExpression": "namespace = :ns",
        "ExpressionAttributeValues": {":ns": namespace},
        "ScanIndexForward": forward,
        "Limit": limit,
    }
    if start and end:
        kwargs["KeyConditionExpression"] = "namespace = :ns AND #ts BETWEEN :start AND :end"
        kwargs["ExpressionAttributeNames"] = {"#ts": "timestamp"}
        kwargs["ExpressionAttributeValues"] = {":ns": namespace, ":start": start, ":end": end}
    resp = table.query(**kwargs)
    items = resp.get("Items") or []
    return items[0] if items else None


def fetch_namespace_pair(namespace: str, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    table = _table()
    latest_item = _query(table, namespace, forward=False, limit=1)
    week_end = now - timedelta(days=6)
    week_start = now - timedelta(days=8)
    week_item = _query(
        table,
        namespace,
        start=week_start.isoformat(),
        end=week_end.isoformat(),
        forward=True,
        limit=1,
    )
    return {"latest": parse_raw(latest_item), "week_ago": parse_raw(week_item)}


def fetch_latest_for_namespaces(namespaces: list[str], max_workers: int = 12) -> dict[str, dict]:
    if not namespaces:
        return {}
    if not dynamo_configured():
        raise RuntimeError(
            "Set DYNAMO_TABLE, AWS_REGION_DYNAMO, AWS_ACCESS_KEY_ID_DYANMOLOGS, "
            "and AWS_SECRET_ACCESS_KEY_DYANMOLOGS to read Toystack cluster metrics."
        )
    out: dict[str, dict] = {}
    errors: list[str] = []

    def one(name: str):
        return name, fetch_namespace_pair(name)

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(namespaces)))) as pool:
        futures = [pool.submit(one, name) for name in namespaces]
        for future in as_completed(futures):
            try:
                name, pair = future.result()
                out[name] = pair
            except (ClientError, BotoCoreError) as exc:
                errors.append(str(exc)[:200])
            except Exception as exc:
                errors.append(str(exc)[:200])
    if errors and not out:
        raise RuntimeError(errors[0])
    return out
