from django.db.models import Sum
from fpdf import FPDF

from apps.costs.models import CostRecord
from apps.recommendations.models import Recommendation

from .models import Resource
from .services import health_snapshot


class ReportPDF(FPDF):
    def footer(self):
        self.set_y(-15)
        self.set_font("Helvetica", size=8)
        self.set_text_color(120, 120, 120)
        self.cell(0, 10, f"MultiCloudOps  |  page {self.page_no()}", align="C")


def _safe(text) -> str:
    return str(text or "").encode("latin-1", "replace").decode("latin-1")


def build_account_report(account) -> bytes:
    health = health_snapshot(account)
    pdf = ReportPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "MultiCloudOps report", ln=True)
    pdf.set_font("Helvetica", size=11)
    pdf.cell(0, 7, _safe(f"{account.display_name}  ({account.provider})  {account.external_account_id}"), ln=True)
    pdf.cell(
        0,
        7,
        _safe(
            f"Spend {health['current_cost']} /mo now, {health['optimized_cost']} /mo after resize "
            f"({health['savings_pct']}% less)"
        ),
        ln=True,
    )
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Why this score", ln=True)
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(
        0,
        6,
        _safe(
            f"{health['resources']} resources: {health['active']} active, {health['idle']} idle, "
            f"{health['underutilized']} underutilized, {health['orphaned']} orphaned, "
            f"{health['stopped']} stopped, {health['unknown']} unknown. "
            f"{health['open_recommendations']} open recommendations, "
            f"estimated monthly savings {health['estimated_monthly_savings']}."
        ),
    )
    pdf.ln(2)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Services in use (Cost Explorer)", ln=True)
    pdf.set_font("Helvetica", size=10)
    if not health["used_services"]:
        pdf.cell(0, 6, "No usage records for this period.", ln=True)
    for row in health["used_services"]:
        pdf.cell(0, 6, _safe(f"- {row['service']}: {row['amount']}"), ln=True)

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Findings (why)", ln=True)
    pdf.set_font("Helvetica", size=10)
    recs = Recommendation.objects.filter(account=account, status=Recommendation.Status.OPEN)
    if not recs:
        pdf.cell(0, 6, "No open findings. Inventory may still list resources below.", ln=True)
    for rec in recs:
        pdf.set_font("Helvetica", "B", 10)
        pdf.multi_cell(0, 6, _safe(rec.title))
        pdf.set_font("Helvetica", size=10)
        why = rec.ai_explanation or (rec.evidence or {}).get("why") or "Deterministic rule matched stored metrics."
        pdf.multi_cell(0, 5, _safe(f"Why: {why}"))
        pdf.multi_cell(0, 5, _safe(f"Est. monthly savings: {rec.estimated_monthly_savings}"))
        pdf.ln(1)

    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Inventory", ln=True)
    pdf.set_font("Helvetica", size=9)
    for resource in Resource.objects.filter(account=account, deleted_at__isnull=True)[:80]:
        pdf.cell(
            0,
            5,
            _safe(
                f"{resource.service}  {resource.name or resource.provider_resource_id}  "
                f"{resource.resource_type}  {resource.region}  {resource.activity}"
            ),
            ln=True,
        )

    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, "Credits vs usage", ln=True)
    pdf.set_font("Helvetica", size=10)
    costs = CostRecord.objects.filter(account=account)
    usage = costs.filter(record_type="Usage").aggregate(t=Sum("amount"))["t"] or 0
    credits = costs.filter(record_type="Credit").aggregate(t=Sum("amount"))["t"] or 0
    pdf.cell(0, 6, _safe(f"Usage: {usage}"), ln=True)
    pdf.cell(0, 6, _safe(f"Credits applied: {abs(credits)}"), ln=True)

    return bytes(pdf.output())


def build_central_report(accounts) -> bytes:
    accounts = list(accounts)
    if len(accounts) == 1:
        return build_account_report(accounts[0])
    pdf = ReportPDF()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 10, "MultiCloudOps - Central report", ln=True)
    pdf.set_font("Helvetica", size=11)
    pdf.cell(0, 7, _safe(f"{len(accounts)} connected accounts"), ln=True)
    pdf.ln(3)
    for account in accounts:
        health = health_snapshot(account)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(
            0,
            8,
            _safe(
                f"{account.display_name}  now {health['current_cost']}/mo → "
                f"{health['optimized_cost']}/mo after resize"
            ),
            ln=True,
        )
        pdf.set_font("Helvetica", size=10)
        pdf.multi_cell(
            0,
            5,
            _safe(
                f"{health['resources']} resources ({health['active']} active, {health['idle']} idle, "
                f"{health['underutilized']} underutilized, {health['orphaned']} orphaned, "
                f"{health['stopped']} stopped, {health['unknown']} unknown). "
                f"{health['open_recommendations']} findings, savings {health['estimated_monthly_savings']}"
            ),
        )
        recs = Recommendation.objects.filter(account=account, status=Recommendation.Status.OPEN)[:8]
        for rec in recs:
            pdf.multi_cell(0, 5, _safe(f"- {rec.title} ({rec.estimated_monthly_savings}/mo)"))
        pdf.ln(2)
    return bytes(pdf.output())
