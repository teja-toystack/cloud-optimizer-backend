from datetime import date, datetime, timedelta, timezone
import gzip
import json

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError

from .creators import _usable_principal

TRAIL_CFG = Config(connect_timeout=3, read_timeout=10, retries={"max_attempts": 1, "mode": "standard"})
_SKIP_REGION = (ConnectTimeoutError, EndpointConnectionError, ReadTimeoutError)

INVOKE_EVENT_NAMES = frozenset(
    {
        "InvokeModel",
        "InvokeModelWithResponseStream",
        "Converse",
        "ConverseStream",
        "InvokeAgent",
        "InvokeFlow",
        "RetrieveAndGenerate",
        "InvokeInlineAgent",
    }
)

MAX_TRAIL_FILES = 160
TRAIL_DAY_CAP = 30


def lookup_bedrock_usage(session, start: date, end: date, regions: list[str]) -> list[dict]:
    """Bedrock Invoke/Converse are CloudTrail *data* events — LookupEvents cannot see them.

    Read gzip logs from the trail S3 bucket (multicloudops-trail), then fall back to
    LookupEvents for anything that did land in event history.
    """
    tallies: dict[tuple[str, str], dict] = {}
    s3_error = None
    try:
        _ingest_trail_logs(session, start, end, regions, tallies)
    except ClientError as exc:
        s3_error = exc
    except BotoCoreError:
        s3_error = None
    if not tallies:
        try:
            _ingest_lookup_events(session, start, end, regions, tallies)
        except (ClientError, BotoCoreError):
            pass
    if not tallies and s3_error is not None:
        code = (s3_error.response or {}).get("Error", {}).get("Code", "")
        if code in {"AccessDeniedException", "AccessDenied", "UnauthorizedOperation"}:
            raise ClientError(
                {
                    "Error": {
                        "Code": "AccessDenied",
                        "Message": (
                            "Bedrock data events are in the CloudTrail S3 bucket. Update the "
                            "CloudOptimizerReadOnly stack so the role can s3:ListBucket/s3:GetObject "
                            "on aws-cloudtrail-logs-*, then Optimize again."
                        ),
                    }
                },
                "GetObject",
            ) from s3_error
    return list(tallies.values())


def usage_from_records(records: list[dict]) -> list[dict]:
    tallies: dict[tuple[str, str], dict] = {}
    for record in records:
        _add_record(record, tallies)
    return list(tallies.values())


def _add_record(record: dict, tallies: dict[tuple[str, str], dict]) -> None:
    source = str(record.get("eventSource") or "")
    name = str(record.get("eventName") or "")
    if source != "bedrock.amazonaws.com" or name not in INVOKE_EVENT_NAMES:
        return
    principal = _usable_principal(record, {"Username": (record.get("userIdentity") or {}).get("userName")})
    if not principal:
        return
    region = str(record.get("awsRegion") or "unknown")
    event_time = _parse_time(record.get("eventTime"))
    _bump(tallies, region, principal, event_time)


def _bump(tallies: dict[tuple[str, str], dict], region: str, principal: str, event_time) -> None:
    key = (region, principal)
    row = tallies.setdefault(
        key,
        {"region": region, "principal": principal, "invocations": 0, "event_time": event_time},
    )
    row["invocations"] += 1
    if event_time and (not row.get("event_time") or event_time > row["event_time"]):
        row["event_time"] = event_time


def _parse_time(value):
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _ingest_trail_logs(session, start: date, end: date, regions: list[str], tallies) -> None:
    trails = _trails(session)
    if not trails:
        return
    account = _account_id(session)
    s3 = session.client("s3")
    files = 0
    for trail in trails:
        bucket = trail.get("S3BucketName") or ""
        prefix_root = (trail.get("S3KeyPrefix") or "").strip("/")
        if not bucket:
            continue
        for region in _clean_regions(regions):
            for day in _day_range(start, end):
                prefix = _object_prefix(prefix_root, account, region, day)
                try:
                    keys = _list_keys(s3, bucket, prefix)
                except _SKIP_REGION:
                    continue
                except ClientError:
                    raise
                for key in keys:
                    if files >= MAX_TRAIL_FILES:
                        return
                    if not key.endswith(".json.gz") or "CloudTrail-Digest" in key:
                        continue
                    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
                    payload = json.loads(gzip.decompress(body))
                    for record in payload.get("Records") or []:
                        _add_record(record, tallies)
                    files += 1


def _trails(session) -> list[dict]:
    try:
        client = session.client("cloudtrail", region_name="us-east-1", config=TRAIL_CFG)
        resp = client.describe_trails(includeShadowTrails=True)
    except (ClientError, BotoCoreError):
        return []
    return [trail for trail in resp.get("trailList") or [] if trail.get("S3BucketName")]


def _account_id(session) -> str:
    return session.client("sts").get_caller_identity()["Account"]


def _object_prefix(s3_key_prefix: str, account: str, region: str, day: date) -> str:
    base = f"AWSLogs/{account}/CloudTrail/{region}/{day:%Y}/{day:%m}/{day:%d}/"
    if s3_key_prefix:
        return f"{s3_key_prefix}/{base}"
    return base


def _list_keys(s3, bucket: str, prefix: str) -> list[str]:
    keys: list[str] = []
    token = None
    pages = 0
    while pages < 3:
        kwargs = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": 50}
        if token:
            kwargs["ContinuationToken"] = token
        resp = s3.list_objects_v2(**kwargs)
        for item in resp.get("Contents") or []:
            keys.append(item["Key"])
        token = resp.get("NextContinuationToken")
        pages += 1
        if not token:
            break
    return keys


def _clean_regions(regions: list[str]) -> list[str]:
    seen: list[str] = []
    for region in regions:
        region = (region or "").strip()
        if not region or region in seen or region.lower() in {"global", "noregion", "novalue"}:
            continue
        seen.append(region)
        if len(seen) >= 10:
            break
    return seen


def _day_range(start: date, end: date):
    if start > end:
        start, end = end, start
    if (end - start).days > TRAIL_DAY_CAP:
        start = end - timedelta(days=TRAIL_DAY_CAP)
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def _ingest_lookup_events(session, start: date, end: date, regions: list[str], tallies) -> None:
    start_dt = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
    end_dt = datetime(end.year, end.month, end.day, 23, 59, 59, tzinfo=timezone.utc)
    for region in _clean_regions(regions)[:4]:
        try:
            client = session.client("cloudtrail", region_name=region, config=TRAIL_CFG)
            for event in _lookup_invokes(client, start_dt, end_dt):
                _bump(tallies, region, event["principal"], event.get("event_time"))
        except _SKIP_REGION:
            continue


def _lookup_invokes(client, start_dt, end_dt) -> list[dict]:
    found: list[dict] = []
    token = None
    pages = 0
    while pages < 4:
        kwargs = {
            "LookupAttributes": [{"AttributeKey": "EventSource", "AttributeValue": "bedrock.amazonaws.com"}],
            "StartTime": start_dt,
            "EndTime": end_dt,
            "MaxResults": 50,
        }
        if token:
            kwargs["NextToken"] = token
        try:
            resp = client.lookup_events(**kwargs)
        except _SKIP_REGION:
            break
        except ClientError as exc:
            code = (exc.response or {}).get("Error", {}).get("Code", "")
            if code in {"AccessDeniedException", "AccessDenied", "UnauthorizedOperation"}:
                raise
            break
        for cloud_event in resp.get("Events") or []:
            name = str(cloud_event.get("EventName") or "")
            if name not in INVOKE_EVENT_NAMES:
                continue
            try:
                detail = json.loads(cloud_event.get("CloudTrailEvent") or "{}")
            except json.JSONDecodeError:
                detail = {}
            principal = _usable_principal(detail, cloud_event)
            if not principal:
                continue
            found.append({"principal": principal, "event_time": cloud_event.get("EventTime")})
        token = resp.get("NextToken")
        pages += 1
        if not token:
            break
    return found
