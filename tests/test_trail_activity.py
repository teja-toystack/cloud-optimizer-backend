from datetime import datetime, timezone
from types import SimpleNamespace

from cloud.aws.trail_activity import apply_activity, _best_match, _matches


def test_matches_arn_and_short_id():
    assert _matches("i-1", ["arn:aws:ec2:ap-south-1:1:instance/i-1"])
    assert _matches("payments", ["arn:aws:s3:::payments"])
    assert not _matches("i-2", ["arn:aws:ec2:ap-south-1:1:instance/i-1"])


def test_apply_activity_indexes_without_missing_hits():
    by_arn = SimpleNamespace(
        provider_resource_id="arn:aws:ec2:ap-south-1:1:instance/i-9",
        name="web",
        attributes={"description": "EC2"},
    )
    by_id = SimpleNamespace(provider_resource_id="i-9", name="web", attributes={})
    older = datetime(2026, 10, 1, tzinfo=timezone.utc)
    newer = datetime(2026, 10, 20, tzinfo=timezone.utc)
    events = [
        {"resource_ids": ["i-other"], "event_name": "RebootInstances", "event_time": newer, "principal": "x"},
        {
            "resource_ids": ["arn:aws:ec2:ap-south-1:1:instance/i-9"],
            "event_name": "StopInstances",
            "event_time": older,
            "principal": "ops",
        },
        {"resource_ids": ["i-9"], "event_name": "StartInstances", "event_time": newer, "principal": "ops"},
    ]
    assert apply_activity([by_arn, by_id], events) == 2
    assert by_arn.attributes["last_trail_event"] == "StopInstances"
    assert by_id.attributes["last_trail_event"] == "StartInstances"
    assert _best_match(by_arn, events)["event_name"] == "StopInstances"
