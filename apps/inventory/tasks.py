import threading
from datetime import date, timedelta

from celery import shared_task
from django.conf import settings
from django.db import close_old_connections
from django.utils import timezone

from django.db.models import Count

from apps.ai.bedrock import explain_account_summary, explain_findings, explain_service_groups
from apps.costs.models import CostRecord
from apps.providers.models import CloudAccount
from cloud.registry import build_provider

from .models import Resource, ScanJob
from .services import (
    ScanCancelled,
    apply_owners,
    apply_spend_signals,
    classify_activity,
    inventory_summary,
    run_rules_for_account,
    store_metrics,
    sync_costs,
    update_progress,
    upsert_resource,
)


def enqueue_scan(scan_id: str, start: str | None = None, end: str | None = None) -> None:
    if getattr(settings, "RUN_SCANS_IN_WEB", False):
        def _run():
            close_old_connections()
            try:
                run_full_scan.run(scan_id, start, end)
            finally:
                close_old_connections()

        threading.Thread(target=_run, daemon=True, name=f"scan-{scan_id}").start()
        return
    run_full_scan.delay(scan_id, start, end)


def _scan_window(start: str | None, end: str | None, today: date) -> tuple[date, date]:
    end_d = date.fromisoformat(end) if end else today
    start_d = date.fromisoformat(start) if start else end_d - timedelta(days=90)
    if start_d > end_d:
        start_d, end_d = end_d, start_d
    return start_d, end_d


@shared_task(bind=True, max_retries=2, autoretry_for=(Exception,), retry_backoff=True)
def run_full_scan(self, scan_id: str, start: str | None = None, end: str | None = None):
    scan = ScanJob.objects.select_related("account", "account__organization").get(id=scan_id)
    account = scan.account
    if scan.status == ScanJob.Status.CANCELLED:
        return
    now = timezone.now()
    scan.status = ScanJob.Status.RUNNING
    scan.started_at = now
    scan.errors = []
    scan.save(update_fields=["status", "started_at", "errors"])
    cost_start, cost_end = _scan_window(start, end, now.date())
    window_days = min(30, max(1, (cost_end - cost_start).days))

    try:
        update_progress(scan, 5, "Connecting and listing regions")
        provider = build_provider(account)
        regions = provider.list_regions()
        seen_ids: list = []

        update_progress(
            scan,
            12,
            f"Reading cost data {cost_start.isoformat()} to {cost_end.isoformat()}",
        )
        try:
            sync_costs(account, provider, cost_start, cost_end)
        except Exception as exc:
            scan.errors.append({"stage": "costs", "error": str(exc)})

        usage_rows = list(
            CostRecord.objects.filter(account=account, record_type="Usage").values("service", "region")
        )
        by_region = provider.scanners_by_region(usage_rows)
        if not by_region:
            by_region = {region: set(provider.default_scanners()) for region in regions}

        update_progress(scan, 20, f"Discovering used services in {len(regions)} region(s)")
        for index, region in enumerate(regions):
            try:
                services = set(by_region.get(region) or ()) - {"s3"}
                if not services:
                    discovered = []
                else:
                    discovered = provider.discover(region, services)
                for item in discovered:
                    try:
                        resource = upsert_resource(account, item, now)
                        seen_ids.append(resource.id)
                        try:
                            stats = provider.get_metrics(item, window_days)
                            metrics = store_metrics(resource, stats, window_days, now)
                            if item.attributes:
                                resource.attributes = {**(resource.attributes or {}), **item.attributes}
                        except Exception as exc:
                            scan.errors.append(
                                {
                                    "region": region,
                                    "stage": "metrics",
                                    "resource": item.provider_resource_id,
                                    "error": str(exc),
                                }
                            )
                            metrics = {m.metric: m for m in resource.metrics.all()}
                        resource.activity = classify_activity(resource, metrics)
                        price = provider.monthly_price(
                            resource.service,
                            resource.resource_type,
                            resource.region,
                            **{
                                key: value
                                for key, value in (resource.attributes or {}).items()
                                if key in {"platform", "size_gb", "size_bytes", "storage_gb"}
                            },
                        )
                        if price is not None:
                            resource.monthly_cost = price
                        resource.save(update_fields=["activity", "monthly_cost", "attributes"])
                    except Exception as exc:
                        scan.errors.append(
                            {
                                "region": region,
                                "stage": "discover",
                                "resource": item.provider_resource_id,
                                "error": str(exc),
                            }
                        )
            except Exception as exc:
                scan.errors.append({"region": region, "stage": "discover", "error": str(exc)})
            update_progress(
                scan,
                20 + int(45 * (index + 1) / max(len(regions), 1)),
                f"Finished region {region}",
            )

        if account.provider == "aws" and hasattr(provider, "discover_global"):
            update_progress(scan, 68, "Discovering S3 and CloudFront")
            try:
                s3_days = max(window_days, 90)
                for item in provider.discover_global({"s3", "cloudfront"}):
                    resource = upsert_resource(account, item, now)
                    seen_ids.append(resource.id)
                    try:
                        stats = provider.get_metrics(item, s3_days if item.service == "s3" else window_days)
                        metrics = store_metrics(resource, stats, s3_days if item.service == "s3" else window_days, now)
                        if item.attributes:
                            resource.attributes = {**(resource.attributes or {}), **item.attributes}
                    except Exception as exc:
                        scan.errors.append(
                            {
                                "stage": "metrics",
                                "service": item.service,
                                "resource": item.provider_resource_id,
                                "error": str(exc),
                            }
                        )
                        metrics = {m.metric: m for m in resource.metrics.all()}
                    resource.activity = classify_activity(resource, metrics)
                    resource.save(update_fields=["activity", "attributes"])
            except Exception as exc:
                scan.errors.append({"stage": "discover", "service": "s3", "error": str(exc)})

        if account.provider == "aws":
            update_progress(scan, 74, "Reading CloudTrail activity")
            try:
                from cloud.aws.trail_activity import apply_activity, lookup_recent_activity

                events = lookup_recent_activity(provider._session_or_raise(), days=max(window_days, 30))
                rows = list(Resource.objects.filter(account=account, id__in=seen_ids).prefetch_related("metrics"))
                apply_activity(rows, events)
                for resource in rows:
                    metrics = {m.metric: m for m in resource.metrics.all()}
                    resource.activity = classify_activity(resource, metrics)
                if rows:
                    Resource.objects.bulk_update(rows, ["activity", "attributes"], batch_size=200)
            except Exception as exc:
                scan.errors.append({"stage": "cloudtrail", "error": str(exc)})

        Resource.objects.filter(account=account, deleted_at__isnull=True).exclude(id__in=seen_ids).update(
            deleted_at=now
        )

        update_progress(scan, 77, "Reading who created resources (last 90 days)")
        try:
            from apps.ownership.collect import default_creator_window, seed_identity_maps, sync_creation_events

            seed_identity_maps(account.organization)
            creator_start, creator_end = default_creator_window(cost_end)
            sync_creation_events(account, provider, creator_start, creator_end)
        except Exception as exc:
            scan.errors.append({"stage": "creators", "error": str(exc)})

        update_progress(scan, 78, "Reading Bedrock use by IAM user")
        try:
            from apps.ownership.collect import default_creator_window, sync_bedrock_usage

            creator_start, creator_end = default_creator_window(cost_end)
            sync_bedrock_usage(account, provider, creator_start, creator_end, now)
        except Exception as exc:
            scan.errors.append({"stage": "bedrock", "error": str(exc)})

        update_progress(scan, 79, "Applying Cost Management spend as a utilization signal")
        try:
            apply_spend_signals(account)
        except Exception as exc:
            scan.errors.append({"stage": "costs", "error": f"spend signals: {exc}"})

        update_progress(scan, 80, "Resolving resource owners")
        try:
            from apps.ownership.models import CreationEvent, ResourceOwnership

            apply_owners(account)
            named = ResourceOwnership.objects.filter(account=account).exclude(owner="").count()
            events = CreationEvent.objects.filter(account=account).count()
            if named == 0:
                scan.errors.append(
                    {
                        "stage": "owners",
                        "error": (
                            f"{events} CloudTrail/Activity create events stored, but no named owners. "
                            "An admin can assign names on Cost optimization, or tag resources with Owner."
                        ),
                    }
                )
        except Exception as exc:
            scan.errors.append({"stage": "owners", "error": str(exc)})

        update_progress(scan, 82, "Running optimization rules")
        recs = run_rules_for_account(account, provider)

        update_progress(scan, 90, "Generating AI explanations")
        try:
            payload = [
                {
                    "finding_id": str(rec.id),
                    "title": rec.title,
                    "current_monthly_cost": float(rec.current_monthly_cost),
                    "estimated_monthly_cost": float(rec.estimated_monthly_cost),
                    "estimated_monthly_savings": float(rec.estimated_monthly_savings),
                    "evidence": rec.evidence,
                    "current_config": rec.current_config,
                    "suggested_config": rec.suggested_config,
                }
                for rec in recs
            ]
            explanations = explain_findings(payload)
            by_id = {item["finding_id"]: item for item in explanations}
            for rec in recs:
                item = by_id.get(str(rec.id))
                if not item:
                    rec.ai_explanation = (
                        f"{rec.title}. Estimated monthly savings "
                        f"{rec.estimated_monthly_savings} based on stored metrics."
                    )
                else:
                    rec.ai_explanation = item.get("explanation") or ""
                    rec.ai_risks = item.get("risks") or ""
                    rec.ai_steps = item.get("steps") or []
                rec.ai_model = provider_model_id()
                rec.save(update_fields=["ai_explanation", "ai_risks", "ai_steps", "ai_model"])
            summary = inventory_summary(account)
            by_act_rows = (
                Resource.objects.filter(account=account, deleted_at__isnull=True)
                .values("service", "activity")
                .annotate(count=Count("id"))
            )
            by_svc: dict[str, dict[str, int]] = {}
            for row in by_act_rows:
                by_svc.setdefault(row["service"], {})[row["activity"]] = row["count"]
            groups = []
            for row in summary.get("by_service") or []:
                svc = row["service"]
                groups.append({"service": svc, "count": row["count"], "by_activity": by_svc.get(svc, {})})
            scan.ai_summary = explain_account_summary(summary)
            scan.service_summaries = explain_service_groups(groups)
            scan.save(update_fields=["ai_summary", "service_summaries"])
        except Exception as exc:
            scan.errors.append({"stage": "ai", "error": str(exc)})

        account.last_scan_at = timezone.now()
        account.save(update_fields=["last_scan_at"])
        scan.status = ScanJob.Status.PARTIAL if scan.errors else ScanJob.Status.SUCCEEDED
        scan.finished_at = timezone.now()
        scan.progress = 100
        scan.progress_message = "Scan complete"
        scan.save(update_fields=["status", "finished_at", "progress", "progress_message", "errors"])
    except ScanCancelled:
        scan.status = ScanJob.Status.CANCELLED
        scan.finished_at = timezone.now()
        scan.progress_message = "Stopped"
        scan.save(update_fields=["status", "finished_at", "progress_message"])
        return
    except Exception as exc:
        scan.status = ScanJob.Status.FAILED
        scan.finished_at = timezone.now()
        scan.progress_message = str(exc)
        scan.errors.append({"stage": "scan", "error": str(exc)})
        scan.save(update_fields=["status", "finished_at", "progress_message", "errors"])
        account.status = CloudAccount.Status.ERROR
        account.last_error = str(exc)
        account.save(update_fields=["status", "last_error"])
        raise


def provider_model_id() -> str:
    from django.conf import settings

    return settings.BEDROCK_MODEL_ID
