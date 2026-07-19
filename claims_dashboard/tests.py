import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from ownership_claims.models import (
    Account,
    LandAllocationReference,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)

from . import dashboard_services, services
from .templatetags.claims_format import persian_digits, persian_money, persian_value


class ClaimsFormatFilterTests(TestCase):
    def test_persian_digits_preserve_identifier_shape(self):
        self.assertEqual(persian_digits("00123/45"), "۰۰۱۲۳/۴۵")
        self.assertEqual(persian_digits("٠١٢٣"), "۰۱۲۳")

    def test_persian_value_removes_decimal_places(self):
        self.assertEqual(persian_value(Decimal("1140000.75")), "۱۱۴۰۰۰۱")

    def test_persian_money_groups_values_and_removes_decimals(self):
        self.assertEqual(persian_money(Decimal("1140000.00")), "۱,۱۴۰,۰۰۰")
        self.assertEqual(persian_money("-740000"), "-۷۴۰,۰۰۰")


class ClaimsDashboardServiceTests(TestCase):
    def setUp(self):
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.member = Member.objects.create(
            membership_number="M-1",
            first_name="Ahmad",
            last_name="Bahmanpour",
            father_name="Ali",
            national_id="0012345678",
            is_primary_member=True,
        )
        MemberPhone.objects.create(member=self.member, phone_number="09120000000")
        self.claim = OwnershipClaim.objects.create(
            file_number="C-1",
            member=self.member,
            land_allocation_reference=self.reference,
            allocated_area_sqm=Decimal("250"),
            status=OwnershipClaimStatus.NEEDS_REVIEW,
            expected_total_price=Decimal("1140000"),
        )
        self.account = Account.objects.create(account_name="حساب اصلی", bank_name="بانک ملت")
        self.empty_account = Account.objects.create(account_name="حساب بدون پرداخت", bank_name="بانک ملی")
        Payment.objects.create(
            claim=self.claim,
            amount=Decimal("400000"),
            receipt_number="R-1",
            paid_at=date(2024, 8, 2),
            destination_account=self.account,
        )
        UnionCard.objects.create(claim=self.claim, card_number="CARD-1")
        PowerOfAttorney.objects.create(
            claim=self.claim,
            principal_name="Union",
            attorney_name="Ahmad Bahmanpour",
            poa_number="97946",
            notary_city="تهران",
        )

    def test_claim_list_search_filter_sort_and_pagination(self):
        result = services.list_claims(
            {
                "q": "97946",
                "status": OwnershipClaimStatus.NEEDS_REVIEW,
                "has_card": "true",
                "page_size": "50",
                "sort": "-total_paid",
            }
        )

        self.assertEqual(result["pagination"]["total_items"], 1)
        row = result["results"][0]
        self.assertEqual(row["file_number"], "C-1")
        self.assertEqual(row["total_paid_amount"], Decimal("400000"))
        self.assertEqual(row["payment_balance"], Decimal("740000"))
        self.assertTrue(row["has_union_card"])

    def test_dashboard_summary_counts_missing_documents_and_payment_totals(self):
        summary = services.dashboard_summary()

        self.assertEqual(summary["total_claims"], 1)
        self.assertEqual(summary["total_members"], 1)
        self.assertEqual(summary["needs_review_claims"], 1)
        self.assertEqual(summary["claims_with_no_document"], 0)
        self.assertEqual(summary["claims_with_no_payment"], 0)
        self.assertEqual(summary["total_paid_amount"], Decimal("400000"))

    def test_duplicate_report_ignores_blank_and_reports_duplicate_values(self):
        second_member = Member.objects.create(
            membership_number="M-2",
            first_name="Ali",
            last_name="Duplicate",
            national_id="0012345679",
        )
        second_claim = OwnershipClaim.objects.create(file_number="C-2", member=second_member)
        PowerOfAttorney.objects.create(
            claim=second_claim,
            principal_name="Union",
            attorney_name="Ali Duplicate",
            poa_number="97946",
        )

        self.assertIn(
            {"field": "poa_number", "value": "97946", "count": 2},
            services.duplicate_report(),
        )

    def test_claim_list_searches_member_and_payment_fields(self):
        by_member = services.list_claims({"q": "Bahmanpour"})
        by_receipt = services.list_claims({"q": "R-1"})

        self.assertEqual(by_member["pagination"]["total_items"], 1)
        self.assertEqual(by_receipt["pagination"]["total_items"], 1)
        self.assertEqual(by_receipt["results"][0]["file_number"], "C-1")

    def test_claim_list_combined_filters_and_missing_document_filter(self):
        second_member = Member.objects.create(
            membership_number="M-2",
            first_name="No",
            last_name="Document",
            national_id="0012345679",
        )
        OwnershipClaim.objects.create(
            file_number="C-2",
            member=second_member,
            status=OwnershipClaimStatus.CLAIMED,
        )

        result = services.list_claims(
            {
                "missing_all_documents": "true",
                "has_payment": "false",
                "status": OwnershipClaimStatus.CLAIMED,
            }
        )

        self.assertEqual(result["pagination"]["total_items"], 1)
        self.assertEqual(result["results"][0]["file_number"], "C-2")

    def test_claim_list_sort_whitelist_and_page_size_fallback(self):
        result = services.list_claims(
            {
                "sort": "payments__amount;drop-table",
                "page_size": "9999",
            }
        )

        self.assertEqual(result["pagination"]["page_size"], services.DEFAULT_PAGE_SIZE)
        self.assertEqual(result["pagination"]["total_items"], 1)

    def test_detail_handles_missing_optional_documents(self):
        detail = services.get_claim_detail(self.claim.pk)

        self.assertIsNone(detail["documents"]["notarial-transfer-deed"])
        self.assertIsNone(detail["documents"]["registered-ownership-deed"])
        self.assertEqual(detail["payments"][0]["receipt_number"], "R-1")

    def test_duplicate_report_ignores_blank_document_values(self):
        second_member = Member.objects.create(
            membership_number="M-2",
            first_name="Blank",
            last_name="Card",
            national_id="0012345679",
        )
        second_claim = OwnershipClaim.objects.create(file_number="C-2", member=second_member)
        UnionCard.objects.create(claim=second_claim, card_number="")

        duplicate_values = services.duplicate_report()

        self.assertNotIn({"field": "card_number", "value": "", "count": 2}, duplicate_values)

    def test_status_distribution_returns_all_statuses(self):
        distribution = services.status_distribution()

        self.assertEqual(len(distribution), len(OwnershipClaimStatus.choices))
        self.assertIn(
            {"status": OwnershipClaimStatus.NEEDS_REVIEW, "label": OwnershipClaimStatus.NEEDS_REVIEW.label, "count": 1},
            distribution,
        )

    def test_dashboard_builds_all_chart_and_work_queue_contracts(self):
        dashboard = dashboard_services.build_dashboard({})

        self.assertEqual(dashboard["summary_cards"][0]["value"], 1)
        self.assertEqual(dashboard["summary_cards"][-1]["color"], "secondary")
        self.assertEqual(
            set(dashboard["charts"]),
            {
                "status",
                "documents",
                "combinations",
                "allocations",
                "allocation_evidence",
                "financial",
                "payments",
                "payment_accounts",
                "deed_chain",
                "attachments",
                "member_profile",
                "poa_cities",
            },
        )
        self.assertEqual(
            dashboard["charts"]["poa_cities"]["markers"],
            [{"name": "تهران", "count": 1, "coords": [35.6892, 51.389]}],
        )
        self.assertTrue(dashboard["allocation_table"])
        self.assertTrue(dashboard["priority_rows"])
        self.assertEqual(
            dashboard["charts"]["payment_accounts"]["categories"],
            ["بانک ملت - حساب اصلی", "بانک ملی - حساب بدون پرداخت"],
        )
        self.assertEqual(dashboard["charts"]["payment_accounts"]["totals"], [400000, 0])
        self.assertEqual(
            [series["values"] for series in dashboard["charts"]["allocation_evidence"]["series"]],
            [[1], [1], [0], [0]],
        )

    def test_dashboard_filters_every_component_from_claim_queryset(self):
        filtered = dashboard_services.build_dashboard({"status": OwnershipClaimStatus.ACCEPTED})

        self.assertEqual(filtered["summary_cards"][0]["value"], 0)
        self.assertEqual(filtered["active_filter_count"], 1)
        self.assertEqual(filtered["priority_rows"], [])

    def test_dashboard_allocation_charts_do_not_truncate_references(self):
        for index in range(2, 16):
            reference = LandAllocationReference.objects.create(code=f"REF-{index:02d}")
            OwnershipClaim.objects.create(
                file_number=f"C-{index}",
                member=self.member,
                land_allocation_reference=reference,
            )

        dashboard = dashboard_services.build_dashboard({})

        self.assertEqual(len(dashboard["charts"]["allocations"]["categories"]), 15)
        self.assertEqual(len(dashboard["charts"]["allocation_evidence"]["categories"]), 15)

    def test_member_list_search_by_phone_and_multiple_claim_filter(self):
        OwnershipClaim.objects.create(file_number="C-2", member=self.member)

        by_phone = services.list_members({"q": "09120000000"})
        multiple_claims = services.list_members({"has_multiple_claims": "true"})

        self.assertEqual(by_phone["pagination"]["total_items"], 1)
        self.assertEqual(multiple_claims["pagination"]["total_items"], 1)
        self.assertEqual(multiple_claims["results"][0]["membership_number"], "M-1")


class ClaimsDashboardEndpointTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user(username="staff", password="pass", is_staff=True)
        self.client.login(username="staff", password="pass")
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.member = Member.objects.create(
            membership_number="M-1",
            first_name="Ahmad",
            last_name="Bahmanpour",
            national_id="0012345678",
        )
        self.claim = OwnershipClaim.objects.create(
            file_number="C-1",
            member=self.member,
            land_allocation_reference=self.reference,
            expected_total_price=Decimal("1140000"),
        )

    def json_request(self, method, url, payload=None):
        return getattr(self.client, method)(
            url,
            data=json.dumps(payload or {}),
            content_type="application/json",
        )

    def test_claim_crud_endpoints(self):
        create_response = self.json_request(
            "post",
            reverse("claims_dashboard:claims_collection"),
            {
                "file_number": "C-2",
                "member": self.member.pk,
                "land_allocation_reference": self.reference.pk,
                "status": OwnershipClaimStatus.CLAIMED,
                "expected_total_price": "1140000",
            },
        )
        self.assertEqual(create_response.status_code, 201)
        claim_id = create_response.json()["id"]

        update_response = self.json_request(
            "patch",
            reverse("claims_dashboard:claim_detail", args=[claim_id]),
            {
                "file_number": "C-2",
                "member": self.member.pk,
                "land_allocation_reference": self.reference.pk,
                "status": OwnershipClaimStatus.NEEDS_REVIEW,
                "expected_total_price": "1140000",
            },
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(update_response.json()["status"], OwnershipClaimStatus.NEEDS_REVIEW)

        delete_response = self.client.delete(reverse("claims_dashboard:claim_detail", args=[claim_id]))
        self.assertEqual(delete_response.status_code, 204)
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim_id).exists())

    def test_member_list_and_detail_endpoints(self):
        response = self.client.get(reverse("claims_dashboard:members_collection"), {"q": "0012345678"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["pagination"]["total_items"], 1)

        detail_response = self.client.get(reverse("claims_dashboard:member_detail", args=[self.member.pk]))
        self.assertEqual(detail_response.status_code, 200)
        self.assertEqual(detail_response.json()["claim_count"], 1)
        self.assertEqual(detail_response.json()["claims"][0]["file_number"], "C-1")

    def test_payment_crud_endpoints(self):
        create_response = self.json_request(
            "post",
            reverse("claims_dashboard:claim_payments_collection", args=[self.claim.pk]),
            {"paid_at": "2024-08-02", "amount": "400000", "receipt_number": "R-1"},
        )
        self.assertEqual(create_response.status_code, 201)
        payment_id = create_response.json()["id"]

        update_response = self.json_request(
            "patch",
            reverse("claims_dashboard:payment_detail", args=[payment_id]),
            {"paid_at": "2024-08-02", "amount": "450000", "receipt_number": "R-1"},
        )
        self.assertEqual(update_response.status_code, 200)
        self.assertEqual(Decimal(update_response.json()["amount"]), Decimal("450000"))

        delete_response = self.client.delete(reverse("claims_dashboard:payment_detail", args=[payment_id]))
        self.assertEqual(delete_response.status_code, 204)

    def test_document_crud_endpoint(self):
        url = reverse("claims_dashboard:claim_document_detail", args=[self.claim.pk, "notarial-transfer-deed"])
        create_response = self.json_request(
            "post",
            url,
            {
                "transferor_name": "Union",
                "transferee_name": "Ahmad Bahmanpour",
                "deed_number": "49525",
                "deed_serial": "981825",
            },
        )
        self.assertEqual(create_response.status_code, 201)
        self.assertEqual(create_response.json()["deed_number"], "49525")

        get_response = self.client.get(url)
        self.assertEqual(get_response.status_code, 200)
        self.assertEqual(get_response.json()["document"]["deed_serial"], "981825")

        delete_response = self.client.delete(url)
        self.assertEqual(delete_response.status_code, 204)
        self.assertFalse(NotarialTransferDeed.objects.filter(claim=self.claim).exists())

    def test_duplicate_document_create_returns_conflict(self):
        url = reverse("claims_dashboard:claim_document_detail", args=[self.claim.pk, "union-card"])
        payload = {"card_number": "CARD-1"}

        first_response = self.json_request("post", url, payload)
        second_response = self.json_request("post", url, payload)

        self.assertEqual(first_response.status_code, 201)
        self.assertEqual(second_response.status_code, 409)

    def test_invalid_json_returns_validation_error(self):
        response = self.client.post(
            reverse("claims_dashboard:claims_collection"),
            data="{invalid",
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("json", response.json()["errors"])

    def test_non_staff_user_is_redirected_from_api(self):
        self.client.logout()
        get_user_model().objects.create_user(username="ordinary", password="pass", is_staff=False)
        self.client.login(username="ordinary", password="pass")

        response = self.client.get(reverse("claims_dashboard:dashboard_summary"))

        self.assertEqual(response.status_code, 302)


class ClaimsDashboardVelzonShellTests(TestCase):
    def setUp(self):
        get_user_model().objects.create_user(username="staff", password="pass", is_staff=True)
        self.client.login(username="staff", password="pass")
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.member = Member.objects.create(
            membership_number="M-1",
            first_name="Ahmad",
            last_name="Bahmanpour",
            national_id="0012345678",
        )
        self.claim = OwnershipClaim.objects.create(
            file_number="C-1",
            member=self.member,
            land_allocation_reference=self.reference,
            expected_total_price=Decimal("1140000"),
        )
        Payment.objects.create(claim=self.claim, amount=Decimal("400000"), receipt_number="R-1")

    def assert_velzon_shell(self, response):
        self.assertEqual(response.status_code, 200)
        content = response.content.decode("utf-8")
        self.assertIn('lang="fa"', content)
        self.assertIn('dir="rtl"', content)
        self.assertIn("velzon/css/bootstrap-rtl.min.css", content)
        self.assertIn("velzon/css/app-rtl.min.css", content)
        self.assertIn("claims_dashboard/css/fonts.css", content)
        self.assertIn("velzon/js/app.js", content)
        self.assertNotIn("https://cdn", content)

    def test_vazirmatn_assets_are_local_and_external_font_import_is_removed(self):
        font_path = finders.find("velzon/fonts/vazirmatn/Vazirmatn-Variable.woff2")
        app_css_path = finders.find("velzon/css/app-rtl.min.css")

        self.assertIsNotNone(font_path)
        self.assertGreater(Path(font_path).stat().st_size, 100_000)
        self.assertIsNotNone(app_css_path)
        self.assertNotIn("fonts.googleapis.com", Path(app_css_path).read_text(encoding="utf-8"))

    def test_dashboard_page_renders_velzon_rtl_shell(self):
        response = self.client.get(reverse("claims_dashboard:dashboard_page"))

        self.assert_velzon_shell(response)
        self.assertContains(response, "داشبورد")
        self.assertContains(response, "پرونده های ادعا")
        self.assertContains(response, "فیلتر سراسری داشبورد")
        self.assertContains(response, 'id="status-distribution-chart"')
        self.assertContains(response, 'id="allocation-evidence-chart"')
        self.assertContains(response, 'id="payment-accounts-chart"')
        self.assertContains(response, 'id="poa-city-map"')
        self.assertContains(response, 'id="priority-review"', count=1)
        self.assertContains(response, "velzon/libs/apexcharts/dist/apexcharts.min.js")
        self.assertContains(response, "velzon/libs/jsvectormap/dist/jsvectormap.min.js")
        self.assertContains(response, "velzon/libs/jsvectormap/dist/maps/world-merc.js")
        self.assertContains(response, "claims_dashboard/js/dashboard.js")
        self.assertContains(response, 'href="/claims/new/"')
        self.assertContains(response, 'href="/members/new/"')
        self.assertContains(response, "ساخت پرونده جدید")
        self.assertContains(response, "ساخت عضو جدید")
        self.assertContains(response, "btn btn-sm btn-soft-primary fs-12 w-100")
        self.assertContains(response, "btn btn-sm btn-soft-info fs-12 w-100")
        self.assertContains(response, "card-height-60 bg-primary-subtle")
        self.assertContains(response, "تعاونی مسکن برق تهران")
        self.assertContains(response, "سامانه داخلی بررسی ادعاهای مالکیت")
        self.assertContains(response, "۴۰۰,۰۰۰")
        self.assertContains(response, 'id="dashboard-summary"')
        self.assertContains(response, 'id="dashboard-global-filters" class="collapse show"')
        self.assertContains(response, 'data-bs-target="#dashboard-global-filters"')
        content = response.content.decode()
        self.assertLess(content.index('id="dashboard-summary"'), content.index('id="dashboard-global-filters"'))
        self.assertContains(response, "ri-file-search-line")
        self.assertNotContains(response, "ri-folder-search-line")

    def test_claims_page_renders_table_shell(self):
        response = self.client.get(reverse("claims_dashboard:claims_page"))

        self.assert_velzon_shell(response)
        self.assertContains(response, "C-۱")
        self.assertContains(response, "Bahmanpour")
        self.assertContains(response, "مجموع پرداختی (تومان)")
        self.assertContains(response, "مانده بدهی (تومان)")
        self.assertNotContains(response, "0012345678")
        self.assertContains(response, "۴۰۰,۰۰۰")
        self.assertContains(response, "۷۴۰,۰۰۰")
        content = response.content.decode("utf-8")
        self.assertLess(content.index('id="claim-search"'), content.index('id="claim-status"'))
        self.assertIn('<th class="text-center">مدارک</th>', content)

    def test_claim_detail_page_renders_without_all_documents(self):
        response = self.client.get(reverse("claims_dashboard:claim_page", args=[self.claim.pk]))

        self.assert_velzon_shell(response)
        self.assertContains(response, "جزئیات پرونده")
        self.assertContains(response, "ثبت نشده")
        self.assertContains(response, "شماره شناسنامه")
        self.assertContains(response, "منشاء اصلی ادعا")
        self.assertContains(response, "حساب مقصد")
        self.assertContains(response, "کارت تعاونی")
        self.assertContains(response, "پیوست ها")
        self.assertContains(response, "۱,۱۴۰,۰۰۰")
        self.assertContains(response, "۴۰۰,۰۰۰")
        self.assertContains(response, "۷۴۰,۰۰۰")
        self.assertContains(response, "R-۱")
        self.assertNotContains(response, "1140000.00")

    def test_members_page_and_member_detail_render(self):
        members_response = self.client.get(reverse("claims_dashboard:members_page"))
        detail_response = self.client.get(reverse("claims_dashboard:member_page", args=[self.member.pk]))

        self.assert_velzon_shell(members_response)
        self.assert_velzon_shell(detail_response)
        self.assertContains(members_response, "M-۱")
        self.assertContains(members_response, "۰۰۱۲۳۴۵۶۷۸")
        self.assertContains(members_response, "۴۰۰,۰۰۰")
        self.assertContains(detail_response, "M-۱")
        self.assertContains(detail_response, "۴۰۰,۰۰۰")
        self.assertContains(detail_response, "پرونده های عضو")

    def test_reports_page_renders_prepared_cards(self):
        response = self.client.get(reverse("claims_dashboard:reports_page"))

        self.assert_velzon_shell(response)
        self.assertContains(response, "شناسه های تکراری")

    def test_non_staff_user_is_redirected_from_shell_page(self):
        self.client.logout()
        get_user_model().objects.create_user(username="ordinary", password="pass", is_staff=False)
        self.client.login(username="ordinary", password="pass")

        response = self.client.get(reverse("claims_dashboard:dashboard_page"))

        self.assertEqual(response.status_code, 302)

    def test_dashboard_and_report_endpoints(self):
        RegisteredOwnershipDeed.objects.create(
            claim=self.claim,
            registered_reference="316/1447",
            registered_owner_name="Ahmad Bahmanpour",
        )

        summary_response = self.client.get(reverse("claims_dashboard:dashboard_summary"))
        coverage_response = self.client.get(reverse("claims_dashboard:dashboard_document_coverage"))
        missing_response = self.client.get(reverse("claims_dashboard:missing_payments_report"))

        self.assertEqual(summary_response.status_code, 200)
        self.assertEqual(summary_response.json()["summary"]["total_claims"], 1)
        self.assertEqual(coverage_response.json()["coverage"]["registered_ownership_deed"], 1)
        self.assertEqual(len(missing_response.json()["results"]), 0)
