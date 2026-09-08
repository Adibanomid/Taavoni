from django.urls import path

from . import views

app_name = "claims_dashboard"

urlpatterns = [
    path("", views.dashboard_page, name="home"),
    path("dashboard/", views.dashboard_page, name="dashboard_page"),
    path("claims/", views.claims_page, name="claims_page"),
    path("claims/new/", views.claim_create_page, name="claim_create_page"),
    path("claims/<int:pk>/edit/", views.claim_edit_page, name="claim_edit_page"),
    path("claims/<int:pk>/delete/", views.claim_delete_page, name="claim_delete_page"),
    path("claims/<int:pk>/", views.claim_page, name="claim_page"),
    path("members/", views.members_page, name="members_page"),
    path("members/new/", views.member_create_page, name="member_create_page"),
    path("members/<int:pk>/delete/", views.member_delete_page, name="member_delete_page"),
    path("members/<int:pk>/", views.member_page, name="member_page"),
    path("accounts/", views.accounts_page, name="accounts_page"),
    path("accounts/new/", views.account_create_page, name="account_create_page"),
    path("accounts/<int:pk>/edit/", views.account_edit_page, name="account_edit_page"),
    path("accounts/<int:pk>/delete/", views.account_delete_page, name="account_delete_page"),
    path("allocation-references/", views.allocation_references_page, name="allocation_references_page"),
    path(
        "allocation-references/new/",
        views.allocation_reference_create_page,
        name="allocation_reference_create_page",
    ),
    path(
        "allocation-references/<int:pk>/edit/",
        views.allocation_reference_edit_page,
        name="allocation_reference_edit_page",
    ),
    path(
        "allocation-references/<int:pk>/delete/",
        views.allocation_reference_delete_page,
        name="allocation_reference_delete_page",
    ),
    path("reports/", views.reports_page, name="reports_page"),
    path("imports/excel/", views.excel_import_page, name="excel_import_page"),
    path("imports/excel/commit/", views.excel_import_commit, name="excel_import_commit"),
    path("imports/excel/report/", views.excel_import_report, name="excel_import_report"),
    path("api/dashboard/summary/", views.dashboard_summary, name="dashboard_summary"),
    path(
        "api/dashboard/charts/status-distribution/",
        views.dashboard_status_distribution,
        name="dashboard_status_distribution",
    ),
    path(
        "api/dashboard/charts/document-coverage/",
        views.dashboard_document_coverage,
        name="dashboard_document_coverage",
    ),
    path(
        "api/dashboard/charts/allocation-reference/",
        views.dashboard_allocation_reference,
        name="dashboard_allocation_reference",
    ),
    path(
        "api/dashboard/charts/payment-timeline/",
        views.dashboard_payment_timeline,
        name="dashboard_payment_timeline",
    ),
    path("api/claims/", views.claims_collection, name="claims_collection"),
    path("api/claims/<int:pk>/", views.claim_detail, name="claim_detail"),
    path(
        "api/claims/<int:claim_pk>/payments/",
        views.claim_payments_collection,
        name="claim_payments_collection",
    ),
    path(
        "api/claims/<int:claim_pk>/documents/<slug:document_type>/",
        views.claim_document_detail,
        name="claim_document_detail",
    ),
    path("api/payments/<int:pk>/", views.payment_detail, name="payment_detail"),
    path("api/members/", views.members_collection, name="members_collection"),
    path("api/members/<int:pk>/", views.member_detail, name="member_detail"),
    path("api/reports/duplicates/", views.duplicate_report, name="duplicate_report"),
    path("api/reports/missing-documents/", views.missing_documents_report, name="missing_documents_report"),
    path("api/reports/missing-payments/", views.missing_payments_report, name="missing_payments_report"),
]
