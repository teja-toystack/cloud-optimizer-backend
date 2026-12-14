import re

from cloud.owners import clean_owner

DEVOPS_TEAM = "DevOps"

SSO_EMAIL = re.compile(r"(AWSReservedSSO_[^/]+/)?([A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,})", re.I)

CICD_MARKERS = (
    "github-actions",
    "githubactions",
    "oidc-provider/token.actions.githubusercontent.com",
    "codebuild.amazonaws.com",
    "awscodebuild",
    "gitlab-ci",
    "gitlab-runner",
    "jenkins",
    "azure-pipelines",
    "azuredevops",
    "dev.azure.com",
    "terraform-cloud",
    "tfc-",
    "atlantis",
    "spinnaker",
    "argocd",
    "circleci",
    "bitbucket-pipelines",
)


def map_principal(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    email = SSO_EMAIL.search(text)
    if email:
        return email.group(2).lower()
    return clean_owner(text)


def is_cicd(raw: str) -> bool:
    lowered = (raw or "").lower()
    return any(marker in lowered for marker in CICD_MARKERS)


def describe_identity(raw: str) -> dict | None:
    """Turn a CloudTrail principal into IAM user / IAM role for the By user table."""
    text = (raw or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if "assumed-role/" in lowered:
        part = text.split("assumed-role/", 1)[-1]
        role = (part.split("/")[0] or "").strip()
        if role:
            return {"kind": "IAM role", "name": role[:120], "raw": text[:300]}
    if ":role/" in lowered:
        role = text.rsplit("/", 1)[-1].strip()
        if role:
            return {"kind": "IAM role", "name": role[:120], "raw": text[:300]}
    if ":user/" in lowered:
        name = text.rsplit("/", 1)[-1].strip()
        if name:
            return {"kind": "IAM user", "name": name[:120], "raw": text[:300]}
    email = SSO_EMAIL.search(text)
    if email:
        return {"kind": "SSO user", "name": email.group(2).lower()[:120], "raw": text[:300]}
    cleaned = clean_owner(text)
    if not cleaned:
        return None
    return {"kind": "IAM user", "name": cleaned[:120], "raw": text[:300]}


def apply_identity_maps(raw: str, maps) -> tuple[str, str]:
    lowered = (raw or "").lower()
    for item in maps:
        needle = (item.match or "").lower()
        if needle and needle in lowered:
            return (item.owner or "").strip(), (item.team or DEVOPS_TEAM)
    return "", ""
