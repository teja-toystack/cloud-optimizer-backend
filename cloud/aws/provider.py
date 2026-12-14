from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from botocore.exceptions import ClientError
from django.conf import settings

from cloud.base import (
    CloudProvider,
    ConnectionTestResult,
    CostLine,
    DiscoveredResource,
    MetricStats,
)

from . import footprint as aws_footprint
from . import inventory as aws_inventory
from .pricing import AWSPricing
from .session import assumed_session


class AWSProvider(CloudProvider):
    key = "aws"
    display_name = "Amazon Web Services"
    capabilities = {
        "has_memory_metrics": True,
        "has_resource_level_costs": False,
        "has_native_recommendations": True,
    }

    def __init__(self, account_config: dict, secret: dict | None):
        super().__init__(account_config, secret)
        self._session = None
        self._pricing = AWSPricing(self.config.get("region") or settings.AWS_REGION)
        self._s3_metrics: dict[int, dict] = {}
        self._s3_buckets: list[DiscoveredResource] | None = None

    @classmethod
    def onboarding_schema(cls) -> dict:
        return {
            "type": "object",
            "required": ["display_name"],
            "properties": {
                "display_name": {"type": "string", "title": "Display name"},
                "role_arn": {
                    "type": "string",
                    "title": "IAM Role ARN",
                    "description": "Paste after the CloudFormation stack finishes",
                },
                "regions": {
                    "type": "array",
                    "title": "Regions",
                    "description": "Leave empty to scan every enabled region",
                    "items": {"type": "string"},
                },
            },
        }

    @classmethod
    def onboarding_instructions(cls, context: dict) -> dict:
        external_id = context.get("external_id", "")
        platform_account = settings.PLATFORM_AWS_ACCOUNT_ID
        template_url = f"{settings.BACKEND_PUBLIC_URL.rstrip('/')}/api/public/aws/readonly-role.yaml"
        s3_hosted = "amazonaws.com" in template_url or template_url.startswith("s3://")
        quick_create = ""
        if s3_hosted:
            quick_create = (
                "https://console.aws.amazon.com/cloudformation/home#/stacks/quickcreate"
                f"?templateURL={quote(template_url, safe='')}"
                "&stackName=CloudOptimizerReadOnly"
                f"&param_PlatformAccountId={platform_account}"
                f"&param_ExternalId={quote(external_id)}"
            )
        return {
            "steps": [
                "Sign in to the AWS account you want to add (any account).",
                "Download the CloudFormation template, then open CloudFormation → Create stack → With new resources.",
                "Choose Upload a template file, select the downloaded YAML, and next.",
                f"Set PlatformAccountId to {platform_account} and ExternalId to the value shown below.",
                "When the stack is CREATE_COMPLETE, open Outputs, copy RoleArn, and paste it here.",
            ],
            "cloudformation_quick_create_url": quick_create,
            "cloudformation_console_url": "https://console.aws.amazon.com/cloudformation/home#/stacks/create/template",
            "template_url": template_url,
            "platform_account_id": platform_account,
            "external_id": external_id,
        }

    def _session_or_raise(self):
        if self._session is None:
            role_arn = self.config.get("role_arn")
            external_id = self.config.get("external_id")
            if not role_arn or not external_id:
                raise RuntimeError("AWS role_arn and external_id are required")
            self._session = assumed_session(role_arn, external_id)
        return self._session

    def test_connection(self) -> ConnectionTestResult:
        try:
            session = self._session_or_raise()
            ident = session.client("sts").get_caller_identity()
        except ClientError as exc:
            return ConnectionTestResult(ok=False, message=str(exc))
        except Exception as exc:
            return ConnectionTestResult(ok=False, message=str(exc))

        missing = []
        yesterday = (datetime.now(timezone.utc) - timedelta(days=2)).date().isoformat()
        today = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
        probes = {
            "ec2:DescribeInstances": lambda: session.client("ec2", region_name="us-east-1").describe_instances(
                MaxResults=5
            ),
            "ce:GetCostAndUsage": lambda: session.client("ce", region_name="us-east-1").get_cost_and_usage(
                TimePeriod={"Start": yesterday, "End": today},
                Granularity="DAILY",
                Metrics=["UnblendedCost"],
            ),
            "cloudwatch:GetMetricData": lambda: session.client("cloudwatch", region_name="us-east-1").list_metrics(),
        }
        for perm, call in probes.items():
            try:
                call()
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation"}:
                    missing.append(perm)
        return ConnectionTestResult(
            ok=not missing,
            account_id=ident["Account"],
            message="Connected" if not missing else "Missing permissions",
            missing_permissions=missing,
        )

    def default_scanners(self) -> set[str]:
        return {"ec2", "ebs", "eip", "s3"}

    def scanners_by_region(self, rows: list[dict]) -> dict[str, set[str]]:
        return aws_footprint.scanners_by_region(rows)

    def list_regions(self) -> list[str]:
        configured = self.config.get("regions") or []
        if configured:
            return configured
        session = self._session_or_raise()
        resp = session.client("ec2", region_name="us-east-1").describe_regions(AllRegions=False)
        return [r["RegionName"] for r in resp.get("Regions", [])]

    def discover(self, region: str, services: set[str] | None = None) -> list[DiscoveredResource]:
        session = self._session_or_raise()
        wanted = services or {"ec2"}
        resources: list[DiscoveredResource] = []
        for key, fn in aws_inventory.SCANNERS.items():
            if key not in wanted:
                continue
            resources.extend(fn(session, region))
        return resources

    def discover_global(self, services: set[str] | None = None) -> list[DiscoveredResource]:
        wanted = services or {"s3", "cloudfront"}
        session = self._session_or_raise()
        found: list[DiscoveredResource] = []
        if "s3" in wanted:
            self._s3_buckets = aws_inventory.discover_s3(session)
            try:
                from .s3_delivery import enrich_s3_buckets

                enrich_s3_buckets(session, self._s3_buckets)
            except Exception:
                pass
            found.extend(self._s3_buckets)
        if "cloudfront" in wanted:
            try:
                from .s3_delivery import _cloudfront_requests

                dists = aws_inventory.discover_cloudfront(session)
                requests = _cloudfront_requests(session, [item.provider_resource_id for item in dists])
                for item in dists:
                    count = requests.get(item.provider_resource_id, 0.0)
                    item.attributes = {
                        **(item.attributes or {}),
                        "cloudfront_requests": count,
                        "description": " · ".join(
                            part
                            for part in (
                                item.attributes.get("domain"),
                                f"{int(count):,} requests (30d)" if count else "no CloudFront requests (30d)",
                                ", ".join((item.attributes.get("origins") or [])[:3]),
                            )
                            if part
                        ),
                    }
                found.extend(dists)
            except Exception:
                pass
        return found

    def get_metrics(self, resource: DiscoveredResource, days: int) -> list[MetricStats]:
        from .metrics import collect_metrics
        from .s3_metrics import collect_s3_for_buckets

        if resource.service == "s3":
            cached = self._s3_metrics.get(days)
            if cached is None:
                buckets = self._s3_buckets or aws_inventory.discover_s3(self._session_or_raise())
                self._s3_buckets = buckets
                cached = collect_s3_for_buckets(self._session_or_raise(), buckets, max(days, 90))
                self._s3_metrics[days] = cached
            name = resource.name or resource.provider_resource_id
            stats, extra = cached.get(name, ([], {}))
            if extra:
                resource.attributes.update(extra)
            return stats
        return collect_metrics(self._session_or_raise(), resource, days)

    def get_creation_events(self, start: date, end: date) -> list[dict]:
        from .creators import lookup_creation_events

        return lookup_creation_events(self._session_or_raise(), start, end)

    def get_bedrock_usage(self, start: date, end: date, regions: list[str]) -> list[dict]:
        from .bedrock_usage import lookup_bedrock_usage

        return lookup_bedrock_usage(self._session_or_raise(), start, end, regions)

    def get_costs(self, start: date, end: date) -> list[CostLine]:
        session = self._session_or_raise()
        ce = session.client("ce", region_name="us-east-1")
        try:
            usage = self._cost_explorer_lines(
                ce,
                start,
                end,
                group_by=[
                    {"Type": "DIMENSION", "Key": "RESOURCE_ID"},
                    {"Type": "DIMENSION", "Key": "SERVICE"},
                ],
                key_map=("resource_id", "service"),
                record_types=["Usage"],
            )
        except ClientError:
            usage = []
        if usage and not any((line.resource_id or "").strip() for line in usage):
            usage = []
        if not usage:
            usage = self._cost_explorer_lines(
                ce,
                start,
                end,
                group_by=[
                    {"Type": "DIMENSION", "Key": "SERVICE"},
                    {"Type": "DIMENSION", "Key": "REGION"},
                ],
                key_map=("service", "region"),
                record_types=["Usage"],
            )
        other = self._cost_explorer_lines(
            ce,
            start,
            end,
            group_by=[
                {"Type": "DIMENSION", "Key": "RECORD_TYPE"},
                {"Type": "DIMENSION", "Key": "SERVICE"},
            ],
            key_map=("record_type", "service"),
            record_types=["Credit", "Refund", "Tax"],
        )
        return usage + other

    def _cost_explorer_lines(
        self,
        ce,
        start: date,
        end: date,
        group_by: list[dict],
        key_map: tuple[str, str],
        record_types: list[str] | None = None,
    ) -> list[CostLine]:
        lines: list[CostLine] = []
        token = None
        while True:
            kwargs: dict = {
                "TimePeriod": {"Start": start.isoformat(), "End": end.isoformat()},
                "Granularity": "DAILY",
                "Metrics": ["UnblendedCost"],
                "GroupBy": group_by,
            }
            if record_types:
                kwargs["Filter"] = {"Dimensions": {"Key": "RECORD_TYPE", "Values": record_types}}
            if token:
                kwargs["NextPageToken"] = token
            resp = ce.get_cost_and_usage(**kwargs)
            for day in resp.get("ResultsByTime", []):
                day_date = date.fromisoformat(day["TimePeriod"]["Start"])
                for group in day.get("Groups", []):
                    keys = group.get("Keys", ["", ""])
                    amount = float(group["Metrics"]["UnblendedCost"]["Amount"])
                    if amount == 0:
                        continue
                    currency = group["Metrics"]["UnblendedCost"]["Unit"]
                    raw_id = keys[0] if keys else ""
                    if str(raw_id).lower() in {"noresourceid", "novalue", "noregion"}:
                        raw_id = ""
                    fields = {
                        key_map[0]: raw_id if key_map[0] == "resource_id" else (keys[0] if keys else ""),
                        key_map[1]: keys[1] if len(keys) > 1 else "",
                    }
                    if key_map[0] == "resource_id":
                        fields["resource_id"] = raw_id
                    lines.append(
                        CostLine(
                            date=day_date,
                            service=fields.get("service", ""),
                            region=fields.get("region", ""),
                            resource_id=fields.get("resource_id", ""),
                            amount=amount,
                            currency=currency,
                            record_type=fields.get("record_type") or "Usage",
                            owner=fields.get("owner", ""),
                        )
                    )
            token = resp.get("NextPageToken")
            if not token:
                break
        return lines

    def monthly_price(self, service: str, resource_type: str, region: str, **kw) -> float | None:
        if service == "ec2":
            return self._pricing.ec2_monthly(resource_type, region, kw.get("platform") or "Linux")
        if service == "ebs":
            size = float(kw.get("size_gb") or 0)
            rates = {"gp3": 0.08, "gp2": 0.10, "io1": 0.125, "io2": 0.125, "st1": 0.045, "sc1": 0.015, "standard": 0.05}
            return round(size * rates.get((resource_type or "gp3").lower(), 0.08), 4) if size else None
        if service == "nat":
            return 32.85
        return None

    def pricing(self) -> AWSPricing:
        return self._pricing
