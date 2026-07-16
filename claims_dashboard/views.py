import json

from django.contrib.admin.views.decorators import staff_member_required
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods

from . import services


def pagination_context(request, pagination):
    def page_url(page_number):
        params = request.GET.copy()
        params["page"] = page_number
        return f"?{params.urlencode()}"

    current_page = pagination["page"]
    total_pages = pagination["total_pages"]
    first_page = max(1, current_page - 2)
    last_page = min(total_pages, current_page + 2)
    pagination["pages"] = [
        {
            "number": number,
            "url": page_url(number),
            "active": number == current_page,
        }
        for number in range(first_page, last_page + 1)
    ]
    pagination["previous_url"] = page_url(current_page - 1) if pagination["has_previous"] else None
    pagination["next_url"] = page_url(current_page + 1) if pagination["has_next"] else None
    return pagination


@staff_member_required
@require_http_methods(["GET"])
def dashboard_page(request):
    return render(
        request,
        "claims_dashboard/pages/dashboard.html",
        {
            "summary": services.dashboard_summary(),
            "document_coverage": services.document_coverage(),
            "status_distribution": services.status_distribution(),
        },
    )


@staff_member_required
@require_http_methods(["GET"])
def claims_page(request):
    data = services.list_claims(request.GET)
    return render(
        request,
        "claims_dashboard/pages/claims_list.html",
        {
            "claims": data["results"],
            "pagination": pagination_context(request, data["pagination"]),
            "filter_options": services.claim_filter_options(),
        },
    )


@staff_member_required
@require_http_methods(["GET"])
def claim_page(request, pk):
    return render(
        request,
        "claims_dashboard/pages/claim_detail.html",
        {
            "claim": services.get_claim_detail(pk),
        },
    )


@staff_member_required
@require_http_methods(["GET"])
def members_page(request):
    data = services.list_members(request.GET)
    return render(
        request,
        "claims_dashboard/pages/members_list.html",
        {
            "members": data["results"],
            "pagination": data["pagination"],
        },
    )


@staff_member_required
@require_http_methods(["GET"])
def member_page(request, pk):
    return render(
        request,
        "claims_dashboard/pages/member_detail.html",
        {
            "member": services.get_member_detail(pk),
        },
    )


@staff_member_required
@require_http_methods(["GET"])
def reports_page(request):
    return render(request, "claims_dashboard/pages/reports_index.html")


def json_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise services.ServiceValidationError({"json": ["Invalid JSON body."]}) from exc


def ok(data=None, status=200):
    return JsonResponse(data or {}, status=status)


def service_error(exc):
    return JsonResponse({"errors": exc.errors}, status=exc.status_code)


def handle_service_call(callback, *args, status=200, **kwargs):
    try:
        return ok(callback(*args, **kwargs), status=status)
    except services.ServiceValidationError as exc:
        return service_error(exc)


def handle_json_service_call(request, callback, *args, status=200, **kwargs):
    try:
        body = json_body(request)
        return ok(callback(*args, body, **kwargs), status=status)
    except services.ServiceValidationError as exc:
        return service_error(exc)


@staff_member_required
@require_http_methods(["GET"])
def dashboard_summary(request):
    return ok({"summary": services.dashboard_summary()})


@staff_member_required
@require_http_methods(["GET"])
def dashboard_status_distribution(request):
    return ok({"results": services.status_distribution()})


@staff_member_required
@require_http_methods(["GET"])
def dashboard_document_coverage(request):
    return ok({"coverage": services.document_coverage()})


@staff_member_required
@require_http_methods(["GET"])
def dashboard_allocation_reference(request):
    return ok({"results": services.allocation_reference_distribution()})


@staff_member_required
@require_http_methods(["GET"])
def dashboard_payment_timeline(request):
    return ok({"results": services.payment_timeline()})


@staff_member_required
@require_http_methods(["GET", "POST"])
def claims_collection(request):
    if request.method == "GET":
        return ok(services.list_claims(request.GET))
    return handle_json_service_call(request, services.create_claim, status=201)


@staff_member_required
@require_http_methods(["GET", "PUT", "PATCH", "DELETE"])
def claim_detail(request, pk):
    if request.method == "GET":
        return handle_service_call(services.get_claim_detail, pk)
    if request.method in {"PUT", "PATCH"}:
        return handle_json_service_call(request, services.update_claim, pk)
    return handle_service_call(lambda claim_pk: (services.delete_claim(claim_pk) or {}), pk, status=204)


@staff_member_required
@require_http_methods(["GET", "POST"])
def members_collection(request):
    if request.method == "GET":
        return ok(services.list_members(request.GET))
    return handle_json_service_call(request, services.create_member, status=201)


@staff_member_required
@require_http_methods(["GET", "PUT", "PATCH", "DELETE"])
def member_detail(request, pk):
    if request.method == "GET":
        return handle_service_call(services.get_member_detail, pk)
    if request.method in {"PUT", "PATCH"}:
        return handle_json_service_call(request, services.update_member, pk)
    return handle_service_call(lambda member_pk: (services.delete_member(member_pk) or {}), pk, status=204)


@staff_member_required
@require_http_methods(["GET", "POST"])
def claim_payments_collection(request, claim_pk):
    if request.method == "GET":
        return handle_service_call(lambda pk: {"results": services.list_claim_payments(pk)}, claim_pk)
    return handle_json_service_call(request, services.create_payment, claim_pk, status=201)


@staff_member_required
@require_http_methods(["GET", "PUT", "PATCH", "DELETE"])
def payment_detail(request, pk):
    if request.method == "GET":
        return handle_service_call(services.get_payment_detail, pk)
    if request.method in {"PUT", "PATCH"}:
        return handle_json_service_call(request, services.update_payment, pk)
    return handle_service_call(lambda payment_pk: (services.delete_payment(payment_pk) or {}), pk, status=204)


@staff_member_required
@require_http_methods(["GET", "POST", "PUT", "PATCH", "DELETE"])
def claim_document_detail(request, claim_pk, document_type):
    if request.method == "GET":
        return handle_service_call(
            lambda pk, doc_type: {"document": services.get_claim_document(pk, doc_type)},
            claim_pk,
            document_type,
        )
    if request.method == "POST":
        return handle_json_service_call(
            request,
            services.create_claim_document,
            claim_pk,
            document_type,
            status=201,
        )
    if request.method in {"PUT", "PATCH"}:
        return handle_json_service_call(request, services.update_claim_document, claim_pk, document_type)
    return handle_service_call(
        lambda pk, doc_type: (services.delete_claim_document(pk, doc_type) or {}),
        claim_pk,
        document_type,
        status=204,
    )


@staff_member_required
@require_http_methods(["GET"])
def duplicate_report(request):
    return ok({"results": services.duplicate_report()})


@staff_member_required
@require_http_methods(["GET"])
def missing_documents_report(request):
    return ok({"results": services.missing_documents_report()})


@staff_member_required
@require_http_methods(["GET"])
def missing_payments_report(request):
    return ok({"results": services.missing_payments_report()})
