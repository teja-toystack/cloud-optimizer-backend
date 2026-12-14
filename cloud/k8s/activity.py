from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .resources import as_float, millicores

IDLE_CPU_M = 5
IDLE_NET_GB = 0.01
IDLE_STORAGE_GB = 0.05
UNDER_RATIO = 0.15


def _parse_ts(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        ts = value
    else:
        text = str(value).replace("Z", "+00:00")
        try:
            ts = datetime.fromisoformat(text)
        except ValueError:
            return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)


def _window_days(days: int) -> int:
    try:
        value = int(days)
    except (TypeError, ValueError):
        value = 7
    return min(90, max(1, value))


def _idle(sample: dict) -> bool:
    if "cpu_used_m" in sample:
        cpu = as_float(sample.get("cpu_used_m"))
    else:
        cpu = millicores(sample.get("total_cpu_used"))
    received = as_float(sample.get("network_received_gb", sample.get("total_network_received_gb")))
    transmit = as_float(sample.get("network_transmit_gb", sample.get("total_network_transmit_gb")))
    storage = as_float(sample.get("storage_used_gb", sample.get("total_storage_used_gb")))
    return cpu <= IDLE_CPU_M and (received + transmit) <= IDLE_NET_GB and storage <= IDLE_STORAGE_GB


def _underutilized(sample: dict) -> bool:
    used = as_float(sample.get("cpu_used_m"))
    allotted = as_float(sample.get("cpu_alloted_m"))
    if allotted <= 0:
        return False
    return used > IDLE_CPU_M and (used / allotted) < UNDER_RATIO


def activity_for_samples(
    latest: dict | None,
    week_ago: dict | None,
    now: datetime | None = None,
    days: int = 7,
    logs_active: bool = False,
) -> dict:
    """Same labels as cloud resources: active, idle, underutilized, unknown."""
    now = now or datetime.now(timezone.utc)
    lookback = timedelta(days=_window_days(days))
    if logs_active:
        return {
            "activity": "active",
            "activity_reason": f"Pod logs in the last {_window_days(days)} day(s) show the namespace is in use.",
        }
    if not latest:
        return {
            "activity": "unknown",
            "activity_reason": "No CPU, memory, storage, or log samples yet.",
        }
    latest_at = _parse_ts(latest.get("metrics_at") or latest.get("timestamp"))
    if latest_at and now - latest_at >= lookback:
        return {
            "activity": "idle",
            "activity_reason": f"No usage metrics for more than {_window_days(days)} day(s).",
        }
    latest_idle = _idle(latest)
    if not latest_idle:
        if _underutilized(latest):
            return {
                "activity": "underutilized",
                "activity_reason": f"Some CPU/memory in the last {_window_days(days)} day(s), but well below what is allotted.",
            }
        return {
            "activity": "active",
            "activity_reason": f"Namespace used CPU, memory, storage, or network in the last {_window_days(days)} day(s).",
        }
    previous = week_ago or {}
    prev_at = _parse_ts(previous.get("metrics_at") or previous.get("timestamp"))
    prev_idle = _idle(previous) if previous else False
    if prev_at and prev_idle and latest_idle:
        return {
            "activity": "idle",
            "activity_reason": f"Idle CPU/memory/storage for more than {_window_days(days)} day(s) (pods may still be Running).",
        }
    if not previous:
        return {
            "activity": "unknown",
            "activity_reason": f"Currently quiet, but we do not yet have {_window_days(days)} day(s) of samples.",
        }
    return {
        "activity": "idle",
        "activity_reason": f"Currently idle. Earlier sample in the last {_window_days(days)} day(s) was also quiet.",
    }
