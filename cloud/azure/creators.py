from datetime import date, datetime, timezone

from azure.core.exceptions import HttpResponseError
from azure.mgmt.monitor import MonitorManagementClient


def lookup_creation_events(credential, subscription_id: str, start: date, end: date) -> list[dict]:
    client = MonitorManagementClient(credential, subscription_id)
    start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    end_dt = datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc)
    filt = (
        f"eventTimestamp ge {start_dt.isoformat()} and eventTimestamp le {end_dt.isoformat()} "
        "and eventChannels eq 'Admin, Operation'"
    )
    found: list[dict] = []
    try:
        pages = client.activity_logs.list(filter=filt)
    except HttpResponseError:
        return []
    count = 0
    for item in pages:
        if count >= 800:
            break
        status = ""
        if getattr(item, "status", None):
            status = getattr(item.status, "value", None) or str(item.status)
        if str(status).lower() not in {"succeeded", "success", ""}:
            continue
        op = ""
        if getattr(item, "operation_name", None):
            op = getattr(item.operation_name, "value", None) or str(item.operation_name)
        op_l = op.lower()
        if "/write" not in op_l and not any(part in op_l for part in ("create", "put", "deploy")):
            continue
        rid = getattr(item, "resource_id", None) or ""
        if not rid:
            continue
        caller = getattr(item, "caller", None) or ""
        found.append(
            {
                "resource_id": rid,
                "event_name": op[:200],
                "event_time": getattr(item, "event_timestamp", None),
                "principal": caller,
                "raw_identity": caller,
            }
        )
        count += 1
    return found
