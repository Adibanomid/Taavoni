import tempfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from ownership_claims.models import Region, Account, ClaimMembership, LandAllocationReference, Member, OwnershipClaim, Payment
from ownership_claims.test_excel_import import HEADERS, sample_row


class ExcelImportPageTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="import-admin",
            password="test-password",
            is_staff=True,
        )
        self.client.force_login(self.user)
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.account = Account.objects.create(
            account_name="حساب تست تعاونی",
            account_number="IMPORT-UI-TEST",
            account_type=Account.AccountType.UNION,
        )
        self.temp_dir = tempfile.TemporaryDirectory(prefix="taavoni-import-ui-")
        self.addCleanup(self.temp_dir.cleanup)
        self.staging_patch = patch(
            "claims_dashboard.import_services.STAGING_ROOT",
            Path(self.temp_dir.name) / "staging",
        )
        self.staging_patch.start()
        self.addCleanup(self.staging_patch.stop)

    @staticmethod
    def workbook_upload(*rows, name="claims.xlsx"):
        output = BytesIO()
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Sheet1"
        worksheet.append(HEADERS)
        for row in rows or (sample_row(),):
            worksheet.append(row)
        workbook.save(output)
        return SimpleUploadedFile(
            name,
            output.getvalue(),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def preview(self, *rows, **extra):
        data = {
            "workbook": self.workbook_upload(*rows),
            "source_key": "UI-TEST",
            "default_account": str(self.account.pk),
        }
        data.update(extra)
        return self.client.post(reverse("claims_dashboard:excel_import_page"), data)

    def test_page_is_staff_only_and_linked_from_sidebar(self):
        url = reverse("claims_dashboard:excel_import_page")
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "ورود اطلاعات از اکسل")
        self.assertContains(response, url)

        self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)

    def test_non_xlsx_file_is_rejected(self):
        response = self.client.post(
            reverse("claims_dashboard:excel_import_page"),
            {"workbook": SimpleUploadedFile("claims.csv", b"id,name", content_type="text/csv")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "فایل ورودی باید با فرمت XLSX باشد")
        self.assertIsNone(response.context["import_data"])

    def test_renamed_invalid_xlsx_is_reported_without_server_error(self):
        response = self.client.post(
            reverse("claims_dashboard:excel_import_page"),
            {"workbook": SimpleUploadedFile("claims.xlsx", b"not-a-workbook")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "فایل XLSX قابل خواندن نیست")
        self.assertIsNone(response.context["import_data"])

    def test_clean_preview_shows_summary_and_never_writes_database(self):
        response = self.preview()

        self.assertEqual(response.status_code, 200)
        import_data = response.context["import_data"]
        self.assertEqual(import_data["summary"]["source_rows"], 1)
        self.assertEqual(import_data["summary"]["blocked_rows"], 0)
        self.assertTrue(import_data["commit_ready"])
        self.assertContains(response, "ثبت نهایی اطلاعات")
        self.assertNotContains(response, 'data-testid="disabled-import-commit"')
        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    def test_original_filename_is_used_as_default_source_key(self):
        response = self.client.post(
            reverse("claims_dashboard:excel_import_page"),
            {
                "workbook": self.workbook_upload(name="Book1.xlsx"),
                "default_account": str(self.account.pk),
            },
        )

        self.assertEqual(response.context["import_data"]["preview"].source_key, "BOOK1")
        self.assertContains(response, "1001")

    def test_blocked_preview_hides_commit_action(self):
        response = self.preview(sample_row(**{"جمع کل واریزی عضو واریزی": 1}))

        import_data = response.context["import_data"]
        self.assertGreater(import_data["summary"]["blocking_issues"], 0)
        self.assertFalse(import_data["commit_ready"])
        self.assertContains(response, "ثبت نهایی اطلاعات")
        self.assertContains(response, 'data-testid="disabled-import-commit"')
        self.assertContains(response, "ثبت نهایی فعلاً غیرفعال است")
        self.assertContains(response, "جمع واریزی اعلام‌شده با مجموع اقساط برابر نیست")

    def test_demo_data_blocks_import_without_presentation_mode(self):
        demo_member = Member.objects.create(
            membership_number="DEMO-M-9999",
            first_name="نمونه",
            last_name="ساختگی",
        )
        demo_claim = OwnershipClaim.objects.create(file_number=824762841, region=Region.objects.get_or_create(name="DEMO")[0])
        ClaimMembership.objects.create(claim=demo_claim, member=demo_member, share=1)

        response = self.preview()

        import_data = response.context["import_data"]
        self.assertGreater(import_data["summary"]["blocking_issues"], 0)
        self.assertFalse(import_data["commit_ready"])
        self.assertContains(response, "عضویت ساختگی موجود است")
        self.assertContains(response, "ثبت نهایی اطلاعات")
        self.assertContains(response, 'data-testid="disabled-import-commit"')

    @patch(
        "claims_dashboard.import_services.backup_sqlite_database",
        return_value=Path("db_before_presentation_import.sqlite3"),
    )
    def test_presentation_mode_imports_real_rows_beside_demo_rows(self, backup_mock):
        demo_member = Member.objects.create(
            membership_number="DEMO-M-9999",
            first_name="علی",
            last_name="حسینی",
        )
        demo_claim = OwnershipClaim.objects.create(file_number=824762841, region=Region.objects.get_or_create(name="DEMO")[0])
        ClaimMembership.objects.create(claim=demo_claim, member=demo_member, share=1)

        preview_response = self.preview(allow_demo_data="on")
        import_data = preview_response.context["import_data"]

        self.assertEqual(import_data["summary"]["blocked_rows"], 0)
        self.assertTrue(import_data["commit_ready"])
        self.assertIn("demo_name_collision_ignored", {issue["code"] for issue in import_data["issues"]})
        self.assertContains(preview_response, "حالت ارائه فعال است")
        self.assertContains(preview_response, "ثبت نهایی اطلاعات")

        commit_response = self.client.post(
            reverse("claims_dashboard:excel_import_commit"),
            {"token": import_data["token"]},
        )

        self.assertTrue(commit_response.context["import_data"]["committed"])
        backup_mock.assert_called_once()
        self.assertEqual(OwnershipClaim.objects.count(), 2)
        self.assertTrue(OwnershipClaim.objects.filter(file_number=824762841).exists())
        self.assertTrue(OwnershipClaim.objects.filter(file_number=1001).exists())

    def test_preview_reports_are_downloadable_only_for_staff(self):
        response = self.preview()
        token = response.context["import_data"]["token"]
        url = reverse("claims_dashboard:excel_import_report")
        url = f"{url}?{urlencode({'token': token, 'format': 'json'})}"

        report_response = self.client.get(url)

        self.assertEqual(report_response.status_code, 200)
        self.assertIn("attachment", report_response["Content-Disposition"])
        report_response.close()
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    @patch(
        "claims_dashboard.import_services.backup_sqlite_database",
        return_value=Path("db_before_import_test.sqlite3"),
    )
    def test_confirmed_clean_preview_commits_exact_staged_file(self, backup_mock):
        preview_response = self.preview()
        token = preview_response.context["import_data"]["token"]

        response = self.client.post(
            reverse("claims_dashboard:excel_import_commit"),
            {"token": token},
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["import_data"]["committed"])
        backup_mock.assert_called_once()
        self.assertEqual(Member.objects.count(), 1)
        self.assertEqual(OwnershipClaim.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)
        self.assertContains(response, "ثبت نهایی انجام شد")

    @patch("claims_dashboard.import_services.backup_sqlite_database")
    def test_tampered_token_cannot_commit(self, backup_mock):
        response = self.client.post(
            reverse("claims_dashboard:excel_import_commit"),
            {"token": "tampered-token"},
        )

        self.assertRedirects(response, reverse("claims_dashboard:excel_import_page"))
        backup_mock.assert_not_called()
        self.assertEqual(OwnershipClaim.objects.count(), 0)
