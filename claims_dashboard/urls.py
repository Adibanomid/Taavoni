from django.urls import path

from . import views

app_name = "claims_dashboard"

urlpatterns = [
    path("", views.dashboard_page, name="home"),
    path("dashboard/", views.dashboard_page, name="dashboard_page"),
    path("claims/", views.claims_page, name="claims_page"),
    path("claims/<int:pk>/", views.claim_page, name="claim_page"),
    path("members/", views.members_page, name="members_page"),
    path("members/<int:pk>/", views.member_page, name="member_page"),
    path("reports/", views.reports_page, name="reports_page"),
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
