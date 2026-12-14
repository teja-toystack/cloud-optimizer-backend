from datetime import date, datetime, timezone
import json

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

_LOOKUP_CFG = Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 1, "mode": "standard"})

from cloud.owners import clean_owner

CREATE_EVENT_NAMES = (
    "RunInstances",
    "CreateBucket",
    "CreateDBInstance",
    "CreateDBCluster",
    "CreateFunction20150331",
    "CreateFunction",
    "CreateTable",
    "CreateVolume",
    "CreateSnapshot",
    "CreateLoadBalancer",
    "CreateTargetGroup",
    "CreateListener",
    "CreateCluster",
    "CreateService",
    "CreateNatGateway",
    "CreateVpc",
    "CreateSubnet",
    "CreateInternetGateway",
    "CreateSecurityGroup",
    "AllocateAddress",
    "CreateFileSystem",
    "CreateMountTarget",
    "CreateRepository",
    "CreateCacheCluster",
    "CreateReplicationGroup",
)

SKIP_IDENTITY_TYPES = {"AWSService", "AWSAccount"}
SKIP_PRINCIPALS = {"unknown", "hidden", "awsserviceevent", "resource-explorer-2", "aws internal"}


def is_create_event(name: str) -> bool:
    n = name or ""
    if n.startswith(("Get", "Describe", "List", "Head", "Lookup", "Delete", "Update", "Modify", "PutObject")):
        return False
    return n in CREATE_EVENT_NAMES or n.startswith(("Create", "RunInstances", "AllocateAddress", "Register"))


def _usable_principal(event: dict, cloud_event: dict) -> str:
    identity = event.get("userIdentity") or {}
    if (identity.get("type") or "") in SKIP_IDENTITY_TYPES:
        return ""
    user_name = identity.get("userName") or cloud_event.get("Username") or ""
    if user_name and user_name.lower() not in SKIP_PRINCIPALS and not user_name.endswith(".amazonaws.com"):
        return user_name
    arn = identity.get("arn") or ""
    if arn:
        cleaned = clean_owner(arn) or arn
        if cleaned.lower() not in SKIP_PRINCIPALS and not cleaned.endswith(".amazonaws.com"):
            return cleaned
    invoked = (identity.get("sessionContext") or {}).get("sessionIssuer") or {}
    issuer = invoked.get("arn") or identity.get("principalId") or ""
    if issuer.lower() in SKIP_PRINCIPALS or issuer.endswith(".amazonaws.com"):
        return ""
    return issuer


def _resource_ids(event: dict, cloud_event: dict) -> list[str]:
    ids: list[str] = []
    for item in event.get("resources") or []:
        rid = item.get("ARN") or item.get("resourceName") or ""
        if rid:
            ids.append(str(rid))
    req = event.get("requestParameters") or {}
    resp = event.get("responseElements") or {}
    for key in ("bucketName", "volumeId", "snapshotId", "dBInstanceIdentifier", "functionName", "groupId", "vpcId"):
        value = req.get(key) or resp.get(key)
        if value:
            ids.append(str(value))
    instances = ((resp.get("instancesSet") or {}).get("items")) or []
    for inst in instances:
        if inst.get("instanceId"):
            ids.append(inst["instanceId"])
    if cloud_event.get("EventName") == "CreateBucket" and req.get("bucketName"):
        ids.append(req["bucketName"])
    return list(dict.fromkeys(ids))


def _lookup(client, start_dt, end_dt, attribute_key: str, attribute_value: str) -> list[dict]:
    found: list[dict] = []
    token = None
    pages = 0
    while pages < 6:
        kwargs = {
            "LookupAttributes": [{"AttributeKey": attribute_key, "AttributeValue": attribute_value}],
            "StartTime": start_dt,
            "EndTime": end_dt,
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
                raise
            break
        for cloud_event in resp.get("Events") or []:
            name = str(cloud_event.get("EventName") or "")
            if not is_create_event(name):
                continue
            try:
                detail = json.loads(cloud_event.get("CloudTrailEvent") or "{}")
            except json.JSONDecodeError:
                detail = {}
            principal = _usable_principal(detail, cloud_event)
            if not principal:
                continue
            event_time = cloud_event.get("EventTime")
            for rid in _resource_ids(detail, cloud_event):
                found.append(
                    {
                        "resource_id": rid,
                        "event_name": name,
                        "event_time": event_time,
                        "principal": principal,
                        "raw_identity": principal,
                    }
                )
        token = resp.get("NextToken")
        pages += 1
        if not token:
            break
    return found


def lookup_creation_events(session, start: date, end: date) -> list[dict]:
    client = session.client("cloudtrail", config=_LOOKUP_CFG)
    start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    end_dt = datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc)
    found: list[dict] = []
    for name in CREATE_EVENT_NAMES:
        found.extend(_lookup(client, start_dt, end_dt, "EventName", name))
    return found
