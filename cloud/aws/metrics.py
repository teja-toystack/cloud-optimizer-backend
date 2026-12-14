from datetime import datetime, timedelta, timezone
from statistics import mean

from cloud.base import DiscoveredResource, MetricStats


def _percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((p / 100) * (len(ordered) - 1))))
    return ordered[index]


def _stats(metric: str, unit: str, values: list[float]) -> MetricStats:
    return MetricStats(
        metric=metric,
        unit=unit,
        avg=mean(values) if values else None,
        p95=_percentile(values, 95),
        p99=_percentile(values, 99),
        max=max(values) if values else None,
        datapoints=len(values),
    )


def _values(resp, query_id: str) -> list[float]:
    for item in resp.get("MetricDataResults", []):
        if item.get("Id") == query_id:
            return [float(v) for v in item.get("Values", [])]
    return []


def _get(cw, start, end, queries: list[dict]) -> dict:
    if not queries:
        return {"MetricDataResults": []}
    return cw.get_metric_data(MetricDataQueries=queries, StartTime=start, EndTime=end)


def collect_metrics(session, resource: DiscoveredResource, days: int) -> list[MetricStats]:
    region = resource.region or "us-east-1"
    cw = session.client("cloudwatch", region_name=region)
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    period = 3600
    service = resource.service
    rid = resource.provider_resource_id
    results: list[MetricStats] = []

    if service == "ec2":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "cpu",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/EC2",
                            "MetricName": "CPUUtilization",
                            "Dimensions": [{"Name": "InstanceId", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "mem",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "CWAgent",
                            "MetricName": "mem_used_percent",
                            "Dimensions": [{"Name": "InstanceId", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
            ],
        )
        results.append(_stats("cpu", "Percent", _values(resp, "cpu")))
        mem_vals = _values(resp, "mem")
        if mem_vals:
            results.append(_stats("memory", "Percent", mem_vals))
        return results

    if service == "rds":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "cpu",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/RDS",
                            "MetricName": "CPUUtilization",
                            "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "free",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/RDS",
                            "MetricName": "FreeStorageSpace",
                            "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Average",
                    },
                    "ReturnData": True,
                },
            ],
        )
        results.append(_stats("cpu", "Percent", _values(resp, "cpu")))
        free = _values(resp, "free")
        if free:
            results.append(_stats("storage_free_bytes", "Bytes", free))
        return results

    if service == "ebs":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "read",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/EBS",
                            "MetricName": "VolumeReadOps",
                            "Dimensions": [{"Name": "VolumeId", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "write",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/EBS",
                            "MetricName": "VolumeWriteOps",
                            "Dimensions": [{"Name": "VolumeId", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
            ],
        )
        ops = [a + b for a, b in zip(_values(resp, "read"), _values(resp, "write"))]
        if not ops:
            ops = _values(resp, "read") or _values(resp, "write")
        results.append(_stats("iops", "Count", ops))
        return results

    if service == "lambda":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "inv",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/Lambda",
                            "MetricName": "Invocations",
                            "Dimensions": [{"Name": "FunctionName", "Value": resource.name or rid}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                }
            ],
        )
        results.append(_stats("requests", "Count", _values(resp, "inv")))
        return results

    if service == "dynamodb":
        table = resource.name or rid.rsplit("/", 1)[-1]
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "reads",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/DynamoDB",
                            "MetricName": "ConsumedReadCapacityUnits",
                            "Dimensions": [{"Name": "TableName", "Value": table}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
                {
                    "Id": "writes",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/DynamoDB",
                            "MetricName": "ConsumedWriteCapacityUnits",
                            "Dimensions": [{"Name": "TableName", "Value": table}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                },
            ],
        )
        ops = [a + b for a, b in zip(_values(resp, "reads"), _values(resp, "writes"))]
        if not ops:
            ops = _values(resp, "reads") or _values(resp, "writes")
        results.append(_stats("requests", "Count", ops))
        return results

    if service == "nat":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "bytes",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/NATGateway",
                            "MetricName": "BytesOutToDestination",
                            "Dimensions": [{"Name": "NatGatewayId", "Value": rid}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                }
            ],
        )
        results.append(_stats("requests", "Count", _values(resp, "bytes")))
        return results

    if service == "elb":
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "req",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/ApplicationELB",
                            "MetricName": "RequestCount",
                            "Dimensions": [{"Name": "LoadBalancer", "Value": rid.split(":loadbalancer/")[-1] if ":loadbalancer/" in rid else rid}],
                        },
                        "Period": period,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                }
            ],
        )
        results.append(_stats("requests", "Count", _values(resp, "req")))
        return results

    if service == "cloudfront":
        cw = session.client("cloudwatch", region_name="us-east-1")
        resp = _get(
            cw,
            start,
            end,
            [
                {
                    "Id": "req",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/CloudFront",
                            "MetricName": "Requests",
                            "Dimensions": [
                                {"Name": "DistributionId", "Value": rid},
                                {"Name": "Region", "Value": "Global"},
                            ],
                        },
                        "Period": 86400,
                        "Stat": "Sum",
                    },
                    "ReturnData": True,
                }
            ],
        )
        results.append(_stats("requests", "Count", _values(resp, "req")))
        return results

    return []
