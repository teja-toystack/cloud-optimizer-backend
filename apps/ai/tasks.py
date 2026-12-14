from celery import shared_task

from apps.inventory.models import ScanJob
from apps.inventory.services import inventory_summary
from apps.recommendations.models import Recommendation

from .bedrock import explain_account_summary, explain_findings


@shared_task
def explain_open_recommendations(scan_id: str):
    scan = ScanJob.objects.select_related("account").get(id=scan_id)
    recs = list(Recommendation.objects.filter(account=scan.account, status=Recommendation.Status.OPEN))
    payload = [
        {
            "finding_id": str(rec.id),
            "title": rec.title,
            "estimated_monthly_savings": float(rec.estimated_monthly_savings),
            "evidence": rec.evidence,
        }
        for rec in recs
    ]
    explanations = explain_findings(payload)
    by_id = {item["finding_id"]: item for item in explanations}
    for rec in recs:
        item = by_id.get(str(rec.id))
        if item:
            rec.ai_explanation = item.get("explanation") or ""
            rec.ai_risks = item.get("risks") or ""
            rec.ai_steps = item.get("steps") or []
            rec.save(update_fields=["ai_explanation", "ai_risks", "ai_steps"])
    scan.ai_summary = explain_account_summary(inventory_summary(scan.account))
    scan.save(update_fields=["ai_summary"])
