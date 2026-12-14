OWNER_KEYS = (
    "owner",
    "createdby",
    "created_by",
    "created-by",
    "user",
    "email",
    "assignedto",
    "assigned_to",
    "applicationowner",
    "appowner",
    "aws:createdby",
    "createdbyuser",
)


def owner_from_tags(tags: dict | None) -> str:
    owner, _key = owner_from_tags_with_key(tags)
    return owner


def owner_from_tags_with_key(tags: dict | None) -> tuple[str, str]:
    if not tags:
        return "", ""
    lowered = {str(key).lower(): str(value).strip() for key, value in tags.items() if value}
    original = {str(key).lower(): str(key) for key in tags}
    for key in OWNER_KEYS:
        if lowered.get(key):
            return clean_owner(lowered[key]), original.get(key, key)
    for key, value in lowered.items():
        if "owner" in key or key.endswith("createdby") or key.endswith("created_by"):
            return clean_owner(value), original.get(key, key)
    return "", ""


def clean_owner(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    if ":" in text and any(marker in text for marker in ("IAMUser", "AssumedRole", "Root", "FederatedUser")):
        text = text.rsplit(":", 1)[-1]
    return text[:120]


def resource_keys(resource_id: str) -> list[str]:
    raw = (resource_id or "").strip()
    if not raw:
        return []
    keys = {raw.lower()}
    if "/" in raw:
        keys.add(raw.rsplit("/", 1)[-1].lower())
    if ":" in raw:
        keys.add(raw.rsplit(":", 1)[-1].lower())
    return [key for key in keys if key]
