from types import SimpleNamespace

from apps.inventory.models import Resource
from apps.inventory.services import classify_activity


def test_s3_empty_bucket_is_idle():
    resource = SimpleNamespace(service="s3", state="active")
    storage = SimpleNamespace(datapoints=14, avg=0, max=0)
    objects = SimpleNamespace(datapoints=14, avg=0, max=0)
    assert classify_activity(resource, {"storage": storage, "objects": objects}) == Resource.Activity.IDLE


def test_s3_with_requests_is_active():
    resource = SimpleNamespace(service="s3", state="active")
    requests = SimpleNamespace(datapoints=14, avg=20, max=80)
    storage = SimpleNamespace(datapoints=14, avg=5_000_000, max=5_000_000)
    assert classify_activity(resource, {"requests": requests, "storage": storage}) == Resource.Activity.ACTIVE


def test_s3_with_size_but_no_request_metrics_is_unknown():
    resource = SimpleNamespace(service="s3", state="active")
    storage = SimpleNamespace(datapoints=14, avg=8_000_000_000, max=8_000_000_000)
    objects = SimpleNamespace(datapoints=14, avg=1200, max=1200)
    assert classify_activity(resource, {"storage": storage, "objects": objects}) == Resource.Activity.UNKNOWN


def test_s3_with_cloudfront_requests_is_active():
    resource = SimpleNamespace(
        service="s3",
        state="active",
        attributes={"delivery": "s3_with_cloudfront", "cloudfront_requests": 1200},
    )
    storage = SimpleNamespace(datapoints=14, avg=8_000_000_000, max=8_000_000_000)
    assert classify_activity(resource, {"storage": storage}) == Resource.Activity.ACTIVE


def test_s3_with_cloudfront_but_no_traffic_is_idle():
    resource = SimpleNamespace(
        service="s3",
        state="active",
        attributes={"delivery": "s3_with_cloudfront", "cloudfront_requests": 0},
    )
    storage = SimpleNamespace(datapoints=14, avg=8_000_000_000, max=8_000_000_000)
    assert classify_activity(resource, {"storage": storage}) == Resource.Activity.IDLE


def test_s3_cloudtrail_recent_event_is_active():
    from datetime import datetime, timezone

    resource = SimpleNamespace(
        service="s3",
        state="active",
        attributes={
            "delivery": "s3_alone",
            "last_trail_at": datetime.now(timezone.utc).isoformat(),
            "last_trail_event": "PutObject",
        },
    )
    storage = SimpleNamespace(datapoints=14, avg=8_000_000_000, max=8_000_000_000)
    assert classify_activity(resource, {"storage": storage}) == Resource.Activity.ACTIVE


def test_cloudfront_requests_active():
    resource = SimpleNamespace(service="cloudfront", state="enabled", attributes={})
    requests = SimpleNamespace(datapoints=10, avg=40, max=90)
    assert classify_activity(resource, {"requests": requests}) == Resource.Activity.ACTIVE


def test_s3_alone_recently_modified_is_active():
    from datetime import datetime, timezone

    resource = SimpleNamespace(
        service="s3",
        state="active",
        attributes={
            "delivery": "s3_alone",
            "last_modified_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    storage = SimpleNamespace(datapoints=14, avg=8_000_000_000, max=8_000_000_000)
    assert classify_activity(resource, {"storage": storage}) == Resource.Activity.ACTIVE
