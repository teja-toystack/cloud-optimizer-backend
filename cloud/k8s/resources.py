from __future__ import annotations

from decimal import Decimal


def millicores(value) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, (int, float, Decimal)):
        raw = float(value)
        return int(raw * 1000) if raw < 50 else int(raw)
    text = str(value).strip()
    if text.endswith("m"):
        return int(float(text[:-1] or 0))
    if text.endswith("n"):
        return int(float(text[:-1] or 0) / 1_000_000)
    try:
        cores = float(text)
    except ValueError:
        return 0
    return int(cores * 1000)


def mebibytes(value) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, (int, float, Decimal)):
        raw = float(value)
        if raw > 4096:
            return int(raw / (1024 * 1024))
        return int(raw)
    text = str(value).strip()
    try:
        if text.endswith("Ki"):
            return int(float(text[:-2]) / 1024)
        if text.endswith("Mi"):
            return int(float(text[:-2]))
        if text.endswith("Gi"):
            return int(float(text[:-2]) * 1024)
        if text.endswith("Ti"):
            return int(float(text[:-2]) * 1024 * 1024)
        if text.endswith("K"):
            return int(float(text[:-1]) / 1024)
        if text.endswith("M"):
            return int(float(text[:-1]))
        if text.endswith("G"):
            return int(float(text[:-1]) * 1024)
        return int(float(text))
    except ValueError:
        return 0


def gigabytes(value) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), 4)
    text = str(value).strip()
    try:
        if text.endswith("Gi"):
            return round(float(text[:-2]), 4)
        if text.endswith("Ti"):
            return round(float(text[:-2]) * 1024, 4)
        if text.endswith("Mi"):
            return round(float(text[:-2]) / 1024, 4)
        if text.endswith("G"):
            return round(float(text[:-1]), 4)
        return round(float(text), 4)
    except ValueError:
        return 0.0


def as_float(value, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    if isinstance(value, Decimal):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
