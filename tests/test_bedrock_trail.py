from datetime import date

from cloud.aws.bedrock_usage import _object_prefix, usage_from_records


def test_trail_record_maps_iam_user_invoke():
    rows = usage_from_records(
        [
            {
                "eventSource": "bedrock.amazonaws.com",
                "eventName": "InvokeModel",
                "eventTime": "2026-10-28T10:00:00Z",
                "awsRegion": "ap-south-1",
                "userIdentity": {
                    "type": "IAMUser",
                    "userName": "hussain",
                    "arn": "arn:aws:iam::058264509891:user/hussain",
                    "accessKeyId": "AKIAEXAMPLE",
                },
            },
            {
                "eventSource": "bedrock.amazonaws.com",
                "eventName": "Converse",
                "eventTime": "2026-10-28T10:01:00Z",
                "awsRegion": "ap-south-1",
                "userIdentity": {
                    "type": "IAMUser",
                    "userName": "hussain",
                    "arn": "arn:aws:iam::058264509891:user/hussain",
                },
            },
        ]
    )
    assert len(rows) == 1
    assert rows[0]["principal"] == "hussain"
    assert rows[0]["region"] == "ap-south-1"
    assert rows[0]["invocations"] == 2


def test_trail_skips_non_invoke_bedrock_events():
    rows = usage_from_records(
        [
            {
                "eventSource": "bedrock.amazonaws.com",
                "eventName": "GetFoundationModel",
                "awsRegion": "ap-south-1",
                "userIdentity": {"type": "IAMUser", "userName": "hussain"},
            }
        ]
    )
    assert rows == []


def test_trail_s3_prefix_for_multicloudops_bucket():
    prefix = _object_prefix("", "058264509891", "ap-south-1", date(2026, 10, 28))
    assert prefix == "AWSLogs/058264509891/CloudTrail/ap-south-1/2026/10/28/"
