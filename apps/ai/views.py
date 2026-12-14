from datetime import date, timedelta

from django.db.models import Count, Q, Sum
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from apps.accounts.permissions import HasOrg
from apps.costs.models import CostRecord
from apps.inventory.models import Resource, ScanJob
from apps.ownership.allocate import allocate_costs
from apps.ownership.models import ResourceOwnership
from apps.providers.models import CloudAccount
from apps.recommendations.models import Recommendation

from .bedrock import chat_answer


def _chat_context(org, account_id: str | None, question: str) -> dict:
    accounts = CloudAccount.objects.filter(organization=org).exclude(status=CloudAccount.Status.DISABLED)
    if account_id:
        accounts = accounts.filter(id=account_id)
    account = accounts.first()
    resources = Resource.objects.filter(account__in=accounts, deleted_at__isnull=True)
    q = (question or "").lower()
    tokens = [part for part in q.replace("/", " ").split() if len(part) > 2][:8]
    search = Q()
    for token in tokens:
        search |= Q(name__icontains=token) | Q(provider_resource_id__icontains=token) | Q(service__icontains=token)
    matched = resources.filter(search)[:8] if tokens else resources.none()
    recs = Recommendation.objects.filter(account__in=accounts, status=Recommendation.Status.OPEN)[:8]
    end = date.today()
    start = end - timedelta(days=90)
    costs = (
        CostRecord.objects.filter(account__in=accounts, date__gte=start, date__lte=end)
        .values("service", "record_type")
        .annotate(total=Sum("amount"))
        .order_by("-total")[:20]
    )
    latest = ScanJob.objects.filter(account__in=accounts).first()
    return {
        "accounts": [{"name": a.display_name, "provider": a.provider, "account_id": a.external_account_id} for a in accounts],
        "activity_counts": list(resources.values("activity").annotate(total=Count("id"))),
        "resources": [
            {
                "name": r.name or r.provider_resource_id,
                "service": r.service,
                "type": r.resource_type,
                "region": r.region,
                "state": r.state,
                "activity": r.activity,
                "monthly_cost": str(r.monthly_cost) if r.monthly_cost is not None else None,
            }
            for r in matched
        ],
        "recommendations": [
            {
                "title": rec.title,
                "savings": str(rec.estimated_monthly_savings),
                "why": rec.ai_explanation or (rec.evidence or {}).get("why"),
            }
            for rec in recs
        ],
        "costs": [{"service": row["service"], "record_type": row["record_type"], "total": str(row["total"])} for row in costs],
        "ownership": allocate_costs(accounts, start, end),
        "ownership_sample": list(
            ResourceOwnership.objects.filter(account__in=accounts)
            .values("owner", "team", "confidence", "source")[:20]
        ),
        "ai_summary": latest.ai_summary if latest else "",
        "service_summaries": latest.service_summaries if latest else {},
    }


@api_view(["POST"])
@permission_classes([HasOrg])
def chat(request):
    question = (request.data.get("message") or "").strip()
    if not question:
        return Response({"detail": "message is required."}, status=400)
    context = _chat_context(request.org, request.data.get("account_id"), question)
    try:
        answer = chat_answer(question, context)
    except Exception as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"answer": answer})
