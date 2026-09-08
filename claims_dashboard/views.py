import json

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from ownership_claims.models import Account, LandAllocationReference, Member, OwnershipClaim

from . import services
from .authoring_forms import ClaimAuthoringBundle, MemberAuthoringBundle
from .authoring_services import (
    claim_attachment_queryset,
    claim_attachment_rows,
    save_claim_bundle,
    save_member_bundle,
)
from .dashboard_services import build_dashboard
from .deletion_services import DeletionBlockedError, delete_claim_aggregate, delete_member_aggregate
from .lookup_forms import AccountManagementForm, AllocationReferenceManagementForm
from .lookup_services import (
    LookupDeletionBlockedError,
    delete_account,
    delete_allocation_reference,
    get_account,
    get_allocation_reference,
    list_accounts,
    list_allocation_references,
)
from .import_forms import ExcelImportUploadForm
from .import_services import (
    ImportCommitBlocked,
    ImportWorkflowError,
    commit_staged_import,
    preview_staged_import,
    report_file,
    stage_workbook,
)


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
            "dashboard": build_dashboard(request.GET),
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
@require_http_methods(["GET", "POST"])
def claim_create_page(request):
    initial_member = None
    member_pk = request.GET.get("member")
    if member_pk:
        initial_member = get_object_or_404(Member, pk=member_pk)

    bundle = ClaimAuthoringBundle(
        data=request.POST or None,
        files=request.FILES or None,
        initial_member=initial_member,
    )
    if request.method == "POST" and bundle.is_valid():
        claim = save_claim_bundle(bundle, request.user)
        messages.success(request, "پرونده و اطلاعات وابسته با موفقیت ثبت شد.")
        return redirect("claims_dashboard:claim_page", pk=claim.pk)

    return render(
        request,
        "claims_dashboard/pages/claim_form.html",
        {
            "bundle": bundle,
            "claim": None,
            "existing_attachments": [],
            "page_title": "ساخت پرونده جدید",
            "submit_label": "ثبت پرونده",
        },
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def claim_edit_page(request, pk):
    claim = get_object_or_404(
        OwnershipClaim.objects.select_related("member", "land_allocation_reference").prefetch_related("payments"),
        pk=pk,
    )
    attachments = claim_attachment_queryset(claim)
    bundle = ClaimAuthoringBundle(
        data=request.POST or None,
        files=request.FILES or None,
        instance=claim,
        attachment_queryset=attachments,
    )
    if request.method == "POST" and bundle.is_valid():
        claim = save_claim_bundle(bundle, request.user)
        messages.success(request, "پرونده و اطلاعات وابسته با موفقیت ویرایش شد.")
        return redirect("claims_dashboard:claim_page", pk=claim.pk)

    return render(
        request,
        "claims_dashboard/pages/claim_form.html",
        {
            "bundle": bundle,
            "claim": claim,
            "existing_attachments": claim_attachment_rows(claim, queryset=attachments),
            "page_title": f"ویرایش پرونده {claim.file_number}",
            "submit_label": "ذخیره تغییرات",
        },
    )


@staff_member_required
@require_http_methods(["POST"])
def claim_delete_page(request, pk):
    claim = get_object_or_404(OwnershipClaim.objects.select_related("member"), pk=pk)
    delete_member = request.POST.get("delete_member") == "1"
    try:
        result = delete_claim_aggregate(claim, delete_member=delete_member)
    except DeletionBlockedError as exc:
        messages.error(request, str(exc))
        return redirect("claims_dashboard:claim_page", pk=pk)

    if result["member_deleted"]:
        messages.success(request, "پرونده و عضو وابسته به‌طور کامل حذف شدند.")
    else:
        messages.success(request, "پرونده و تمام اطلاعات وابسته به آن حذف شدند؛ عضو حفظ شد.")
    return redirect("claims_dashboard:claims_page")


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
@require_http_methods(["GET", "POST"])
def member_create_page(request):
    bundle = MemberAuthoringBundle(data=request.POST or None, files=request.FILES or None)
    if request.method == "POST" and bundle.is_valid():
        member = save_member_bundle(bundle, request.user)
        messages.success(request, "عضو جدید با موفقیت ثبت شد.")
        return redirect("claims_dashboard:member_page", pk=member.pk)

    return render(
        request,
        "claims_dashboard/pages/member_form.html",
        {
            "bundle": bundle,
            "page_title": "ساخت عضو جدید",
        },
    )


@staff_member_required
@require_http_methods(["POST"])
def member_delete_page(request, pk):
    member = get_object_or_404(Member, pk=pk)
    try:
        delete_member_aggregate(member)
    except DeletionBlockedError as exc:
        messages.error(request, str(exc))
        return redirect("claims_dashboard:member_page", pk=pk)

    messages.success(request, "عضو، شماره‌های تماس و پیوست‌های وابسته به‌طور کامل حذف شدند.")
    return redirect("claims_dashboard:members_page")


@staff_member_required
@require_http_methods(["GET"])
def accounts_page(request):
    data = list_accounts(request.GET)
    return render(
        request,
        "claims_dashboard/pages/accounts_list.html",
        {
            "accounts": data["items"],
            "pagination": pagination_context(request, data["pagination"]),
            "account_types": Account.AccountType.choices,
        },
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def account_create_page(request):
    form = AccountManagementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        account = form.save()
        messages.success(request, "حساب مقصد جدید با موفقیت ثبت شد.")
        return redirect("claims_dashboard:account_edit_page", pk=account.pk)
    return render(
        request,
        "claims_dashboard/pages/lookup_form.html",
        {
            "form": form,
            "page_title": "ساخت حساب مقصد جدید",
            "page_icon": "ri-bank-line",
            "submit_label": "ثبت حساب",
            "cancel_url": reverse("claims_dashboard:accounts_page"),
        },
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def account_edit_page(request, pk):
    account = get_account(pk)
    form = AccountManagementForm(request.POST or None, instance=account)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "اطلاعات حساب مقصد با موفقیت ویرایش شد.")
        return redirect("claims_dashboard:account_edit_page", pk=account.pk)
    return render(
        request,
        "claims_dashboard/pages/lookup_form.html",
        {
            "form": form,
            "page_title": f"ویرایش حساب {account.account_name}",
            "page_icon": "ri-bank-line",
            "submit_label": "ذخیره تغییرات",
            "cancel_url": reverse("claims_dashboard:accounts_page"),
        },
    )


@staff_member_required
@require_http_methods(["POST"])
def account_delete_page(request, pk):
    account = get_account(pk)
    try:
        delete_account(account)
    except LookupDeletionBlockedError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "حساب مقصد با موفقیت حذف شد.")
    return redirect("claims_dashboard:accounts_page")


@staff_member_required
@require_http_methods(["GET"])
def allocation_references_page(request):
    data = list_allocation_references(request.GET)
    return render(
        request,
        "claims_dashboard/pages/allocation_references_list.html",
        {
            "references": data["items"],
            "pagination": pagination_context(request, data["pagination"]),
        },
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def allocation_reference_create_page(request):
    form = AllocationReferenceManagementForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        reference = form.save()
        messages.success(request, "شناسه تخصیص زمین جدید با موفقیت ثبت شد.")
        return redirect("claims_dashboard:allocation_reference_edit_page", pk=reference.pk)
    return render(
        request,
        "claims_dashboard/pages/lookup_form.html",
        {
            "form": form,
            "page_title": "ساخت شناسه تخصیص زمین",
            "page_icon": "ri-map-2-line",
            "submit_label": "ثبت شناسه تخصیص",
            "cancel_url": reverse("claims_dashboard:allocation_references_page"),
        },
    )


@staff_member_required
@require_http_methods(["GET", "POST"])
def allocation_reference_edit_page(request, pk):
    reference = get_allocation_reference(pk)
    form = AllocationReferenceManagementForm(request.POST or None, instance=reference)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "شناسه تخصیص زمین با موفقیت ویرایش شد.")
        return redirect("claims_dashboard:allocation_reference_edit_page", pk=reference.pk)
    return render(
        request,
        "claims_dashboard/pages/lookup_form.html",
        {
            "form": form,
            "page_title": f"ویرایش شناسه تخصیص {reference.code}",
            "page_icon": "ri-map-2-line",
            "submit_label": "ذخیره تغییرات",
            "cancel_url": reverse("claims_dashboard:allocation_references_page"),
        },
    )


@staff_member_required
@require_http_methods(["POST"])
def allocation_reference_delete_page(request, pk):
    reference = get_allocation_reference(pk)
    try:
        delete_allocation_reference(reference)
    except LookupDeletionBlockedError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "شناسه تخصیص زمین با موفقیت حذف شد.")
    return redirect("claims_dashboard:allocation_references_page")


@staff_member_required
@require_http_methods(["GET"])
def reports_page(request):
    return render(request, "claims_dashboard/pages/reports_index.html")


@staff_member_required
@require_http_methods(["GET", "POST"])
def excel_import_page(request):
    form = ExcelImportUploadForm(request.POST or None, request.FILES or None)
    import_data = None
    if request.method == "POST" and form.is_valid():
        try:
            token = stage_workbook(form.cleaned_data["workbook"], form.importer_options())
            import_data = preview_staged_import(token)
        except (ImportWorkflowError, ValueError, OSError) as exc:
            form.add_error(None, str(exc))
    return render(
        request,
        "claims_dashboard/pages/excel_import.html",
        {"form": form, "import_data": import_data},
    )


@staff_member_required
@require_http_methods(["POST"])
def excel_import_commit(request):
    token = request.POST.get("token", "")
    form = ExcelImportUploadForm()
    try:
        import_data = commit_staged_import(token)
    except ImportCommitBlocked as exc:
        import_data = exc.page_data
        messages.error(request, str(exc))
    except (ImportWorkflowError, ValueError, OSError) as exc:
        messages.error(request, str(exc))
        return redirect("claims_dashboard:excel_import_page")
    else:
        messages.success(request, "ورود اطلاعات با موفقیت انجام و گزارش تطبیق نهایی ساخته شد.")
    return render(
        request,
        "claims_dashboard/pages/excel_import.html",
        {"form": form, "import_data": import_data},
    )


@staff_member_required
@require_http_methods(["GET"])
def excel_import_report(request):
    try:
        path = report_file(request.GET.get("token", ""), request.GET.get("format", ""))
    except ImportWorkflowError as exc:
        raise Http404(str(exc)) from exc
    content_types = {
        ".json": "application/json",
        ".csv": "text/csv",
        ".md": "text/markdown",
    }
    return FileResponse(
        path.open("rb"),
        as_attachment=True,
        filename=path.name,
        content_type=content_types.get(path.suffix, "application/octet-stream"),
    )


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
