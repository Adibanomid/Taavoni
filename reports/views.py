from django.contrib.admin.views.decorators import staff_member_required
from django.shortcuts import render, get_object_or_404

from contracts.models import Member

from .services import (
    dashboard_stats,
    build_overall_report,
    build_member_report,
    document_distribution,
    document_amounts,
    recent_payments,
    top_debtors,
)


@staff_member_required
def dashboard_report(request):

    return render(
        request,
        "reports/dashboard_report.html",
        {
            "stats": dashboard_stats(),
            "report_rows": build_overall_report(),
        }
    )

@staff_member_required
def dashboard(request):

    return render(
        request,
        "reports/dashboard.html",
        {
            "stats": dashboard_stats(),
            "distribution": document_distribution(),
            "amounts": document_amounts(),
            "recent_payments": recent_payments(),
            "top_debtors": top_debtors(),
        }
    )


@staff_member_required
def member_report(request):

    selected_member = None
    report_rows = []

    member_id = request.GET.get("member")

    if member_id:

        selected_member = get_object_or_404(
            Member,
            pk=member_id
        )

        report_rows = build_member_report(
            selected_member
        )

    return render(
        request,
        "reports/member_report.html",
        {
            "members": Member.objects.all(),
            "selected_member": selected_member,
            "report_rows": report_rows,
        }
    )