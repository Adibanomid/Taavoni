import tempfile
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from openpyxl import Workbook

from ownership_claims.importing import ExcelClaimImporter
from ownership_claims.models import (
    Account,
    LandAllocationReference,
    Member,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
)


HEADERS = [
    "ردیف",
    "عضو اصلی",
    "id",
    "قطعات",
    "نام خانوادگی",
    "نام",
    "منشاء مالکیت",
    "شماره وکالتنامه",
    "تاریخ وکالت",
    "مساحت قطعات واگذاری",
    "عضویت برابر اساسنامه تعاونی",
    "مستند تفویض وکالت قانونی یا فاقدوجاهت قانونی",
    "خریدار آزاد (غیر عضو- عدم وجود زمین)",
    "مبلغ واریزی هر کارت (امتیاز قطعات) به حساب تعاونی",
    "واحد",
    "اضافه دریافتی متهمان بابت هر کارت از خریداران",
    "واحد",
    "مبالغ صوری اعمال شده برای هر کارت در حساب های تعاونی",
    "توضیحات (دارای مالکیت /فاقد مالکیت)",
    "عضویت",
    "جمع کل واریزی عضو واریزی",
    "کسر یا مازاد واریز از قیمت کل",
    "اولین تاریخ واریز",
    "مبلغ اولین واریزی به حساب تعاونی",
    "دومین تاریخ واریز",
    "مبلغ دومین واریزی به حساب تعاونی",
    "سومین تاریخ واریز",
    "مبلغ سومین واریزی به حساب تعاونی",
    "چهارمین تاریخ واریز",
    "مبلغ چهارمین واریزی به حساب تعاونی",
    "پنجمین تاریخ واریز",
    "مبلغ پنجمین واریزی به حساب تعاونی",
    "ششمین تاریخ واریز",
    "مبلغ ششمین واریزی به حساب تعاونی",
    "هفتمین تاریخ واریز",
    "مبلغ هفتمین واریزی به حساب تعاونی",
    "هشتمین تاریخ واریز",
    "مبلغ هشتمین واریزی به حساب تعاونی",
    "نام نفر آخر",
    "فامیلی نفر آخر",
    "در وجه تعاونی",
    "در وجه شرکت عمران",
]


def sample_row(**overrides):
    data = {
        "ردیف": 1,
        "عضو اصلی": "عضو لیست وزارت تعاون",
        "id": "۱۰۰۱",
        "قطعات": "قطعه آزمایشی",
        "نام خانوادگی": "حسینی",
        "نام": "علی",
        "منشاء مالکیت": "وکالتنامه",
        "شماره وکالتنامه": "۹۷۴۶۹",
        "تاریخ وکالت": "۷۶/۰۲/۰۱",
        "مساحت قطعات واگذاری": "450متر",
        "عضویت برابر اساسنامه تعاونی": "عضو اصلی",
        "مستند تفویض وکالت قانونی یا فاقدوجاهت قانونی": "۶۶۳۱۶",
        "خریدار آزاد (غیر عضو- عدم وجود زمین)": "",
        "مبلغ واریزی هر کارت (امتیاز قطعات) به حساب تعاونی": 350000,
        "اضافه دریافتی متهمان بابت هر کارت از خریداران": 200000,
        "مبالغ صوری اعمال شده برای هر کارت در حساب های تعاونی": "ندارد",
        "توضیحات (دارای مالکیت /فاقد مالکیت)": "دارای مالکیت",
        "عضویت": "عضو تعاونی",
        "جمع کل واریزی عضو واریزی": 350000,
        "کسر یا مازاد واریز از قیمت کل": 790000,
        "اولین تاریخ واریز": "۷۶/۱۱/۵",
        "مبلغ اولین واریزی به حساب تعاونی": 350000,
        "نام نفر آخر": "رضا",
        "فامیلی نفر آخر": "نمونه",
        "در وجه تعاونی": 350000,
    }
    data.update(overrides)
    values = []
    for header in HEADERS:
        if header == "واحد":
            values.append("ریال")
        else:
            values.append(data.get(header, ""))
    return values


class ExcelClaimImportTests(TestCase):
    def test_region_suffix_import_is_read_only_in_preview_and_scoped_in_reconciliation(self):
        from ownership_claims.models import Region
        rows = [sample_row(id="1001"), sample_row(id="1001-ب", **{"نام": "مریم", "نام خانوادگی": "رضایی"})]
        importer = self.importer(self.write_workbook(*rows))
        preview = importer.preview()
        self.assertEqual(preview.blocking_count, 0, preview.issues)
        self.assertEqual(Region.objects.count(), 0)
        result = importer.commit(preview)
        self.assertEqual(result["created_claims"], 2)
        self.assertTrue(result["payment_total_matches"])
        claims = OwnershipClaim.objects.filter(file_number=1001)
        self.assertEqual(claims.count(), 2)
        self.assertEqual(claims.filter(region__isnull=True).count(), 1)
        self.assertEqual(claims.filter(region__name="ب").count(), 1)
        self.assertEqual(importer.preview().blocking_count, 0)

    def test_import_rejects_canonical_number_region_duplicates(self):
        rows = [sample_row(id="01001-ب"), sample_row(id="1001/ب", **{"نام": "مریم", "نام خانوادگی": "رضایی"})]
        preview = self.importer(self.write_workbook(*rows)).preview()
        self.assertIn("duplicate_claim_number", {issue.code for issue in preview.issues})

    def setUp(self):
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.account = Account.objects.create(
            account_name="حساب تعاونی",
            account_number="TEST-ACCOUNT",
            account_type=Account.AccountType.UNION,
        )
        self.temp_dir = tempfile.TemporaryDirectory(prefix="taavoni-import-test-")
        self.addCleanup(self.temp_dir.cleanup)

    def write_workbook(self, *rows, headers=None, name="claims.xlsx"):
        path = Path(self.temp_dir.name) / name
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Sheet1"
        worksheet.append(headers or HEADERS)
        for row in rows or (sample_row(),):
            worksheet.append(row)
        workbook.save(path)
        return path

    def importer(self, path, **options):
        return ExcelClaimImporter(
            path,
            source_key="TEST",
            default_account_id=self.account.pk,
            **options,
        )

    def test_preview_normalizes_flattened_row_without_fabricating_documents(self):
        preview = self.importer(self.write_workbook()).preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertEqual(preview.summary()["planned_creates"], 1)
        row = preview.rows[0]
        self.assertEqual(row.membership_number, "1001")
        self.assertEqual(row.land_allocation_reference_id, self.reference.pk)
        self.assertEqual(row.allocated_area_sqm, Decimal("450"))
        self.assertEqual(row.expected_total_price, Decimal("1140000"))
        self.assertEqual(row.payment_total, Decimal("350000"))
        self.assertIn("وکالتنامه ناقص در اکسل", row.notes)
        self.assertIn("مبلغ صوری درج‌شده (متن اصلی): ندارد", row.notes)

    def test_persian_membership_number_header_alias_is_accepted(self):
        headers = list(HEADERS)
        headers[headers.index("id")] = "شماره عضویت"

        preview = self.importer(self.write_workbook(headers=headers)).preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertEqual(preview.rows[0].membership_number, "1001")
        self.assertNotIn("missing_required_column", {issue.code for issue in preview.issues})
        legacy_headers = [header.replace("واریز", "پرداخت") for header in HEADERS]
        legacy = self.importer(self.write_workbook(headers=legacy_headers)).preview()
        self.assertEqual(legacy.blocking_count, 0)
        self.assertEqual(legacy.rows[0].payment_total, Decimal("350000"))

    def test_commit_is_repeatable_and_does_not_create_partial_documents(self):
        path = self.write_workbook()
        importer = self.importer(path)
        first_preview = importer.preview()
        result = importer.commit(first_preview)

        self.assertEqual(result["created_members"], 1)
        self.assertEqual(result["created_claims"], 1)
        self.assertEqual(result["created_payments"], 1)
        self.assertTrue(result["payment_total_matches"])
        self.assertEqual(PowerOfAttorney.objects.count(), 0)

        second_preview = importer.preview()
        self.assertEqual(second_preview.blocking_count, 0)
        self.assertEqual(second_preview.rows[0].action, "skip")
        second_result = importer.commit(second_preview)
        self.assertEqual(second_result["skipped_claims"], 1)
        self.assertEqual(OwnershipClaim.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)

    def test_unknown_account_blocks_by_default(self):
        importer = ExcelClaimImporter(self.write_workbook(), source_key="TEST")

        preview = importer.preview()

        self.assertGreater(preview.blocking_count, 0)
        self.assertIn("unknown_payment_account", {issue.code for issue in preview.issues})

    def test_unknown_allocation_reference_blocks(self):
        path = self.write_workbook(
            sample_row(**{"مستند تفویض وکالت قانونی یا فاقدوجاهت قانونی": "99999"})
        )

        preview = self.importer(path).preview()

        self.assertIn("unknown_allocation_reference", {issue.code for issue in preview.issues})

    def test_payment_total_mismatch_blocks_all_writes(self):
        path = self.write_workbook(sample_row(**{"جمع کل واریزی عضو واریزی": 400000}))
        importer = self.importer(path)
        preview = importer.preview()

        self.assertIn("payment_total_mismatch", {issue.code for issue in preview.issues})
        with self.assertRaises(ValueError):
            importer.commit(preview)
        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)

    def test_invalid_payment_date_blocks(self):
        path = self.write_workbook(sample_row(**{"اولین تاریخ واریز": "۱۴۰۳/۱۳/۴۰"}))

        preview = self.importer(path).preview()

        self.assertIn("invalid_payment_date", {issue.code for issue in preview.issues})

    def test_zero_payment_date_is_preserved_as_unknown(self):
        path = self.write_workbook(sample_row(**{"اولین تاریخ واریز": 0}))

        preview = self.importer(path).preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertIsNone(preview.rows[0].payments[0].paid_at)
        self.assertIn("payment_date_unknown", {issue.code for issue in preview.issues})

    def test_name_only_member_merge_is_blocked(self):
        Member.objects.create(
            membership_number="DIFFERENT",
            first_name="علی",
            last_name="حسینی",
        )

        preview = self.importer(self.write_workbook()).preview()

        self.assertIn("ambiguous_name_match", {issue.code for issue in preview.issues})

    def test_demo_name_collision_is_warning_in_explicit_demo_mode(self):
        Member.objects.create(
            membership_number="DEMO-M-0001",
            first_name="علی",
            last_name="حسینی",
        )
        importer = ExcelClaimImporter(
            self.write_workbook(),
            source_key="TEST",
            default_account_id=self.account.pk,
            allow_demo_data=True,
        )

        preview = importer.preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertIn("demo_name_collision_ignored", {issue.code for issue in preview.issues})

    def test_same_name_members_remain_separate_in_presentation_mode(self):
        second_row = sample_row(**{"ردیف": 2, "id": "1002"})
        importer = ExcelClaimImporter(
            self.write_workbook(sample_row(), second_row),
            source_key="TEST",
            default_account_id=self.account.pk,
            allow_demo_data=True,
        )

        preview = importer.preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertEqual(preview.summary()["planned_creates"], 2)
        self.assertIn("source_name_collision_allowed", {issue.code for issue in preview.issues})

    def test_equivalent_claim_from_renamed_workbook_is_skipped(self):
        path = self.write_workbook()
        initial_importer = self.importer(path)
        initial_importer.commit(initial_importer.preview())
        renamed_importer = ExcelClaimImporter(
            path,
            source_key="RENAMED",
            default_account_id=self.account.pk,
        )

        preview = renamed_importer.preview()

        self.assertEqual(preview.blocking_count, 0)
        self.assertEqual(preview.rows[0].action, "skip")
        self.assertEqual(preview.rows[0].claim_file_number, "1001")
        self.assertIn("existing_claim_skipped", {issue.code for issue in preview.issues})

    def test_management_command_dry_run_writes_reports_without_database_changes(self):
        report_dir = Path(self.temp_dir.name) / "reports"
        output = StringIO()

        call_command(
            "import_ownership_claims",
            str(self.write_workbook()),
            source_key="TEST",
            default_account_id=self.account.pk,
            report_dir=str(report_dir),
            stdout=output,
        )

        self.assertIn("Dry run completed successfully", output.getvalue())
        self.assertTrue(list(report_dir.glob("*.json")))
        self.assertTrue(list(report_dir.glob("*.csv")))
        self.assertTrue(list(report_dir.glob("*.md")))
        self.assertEqual(Member.objects.count(), 0)

    @patch(
        "ownership_claims.management.commands.import_ownership_claims.backup_sqlite_database",
        return_value=Path("test-backup.sqlite3"),
    )
    def test_management_command_commits_only_after_clean_preview(self, backup_mock):
        report_dir = Path(self.temp_dir.name) / "reports"

        call_command(
            "import_ownership_claims",
            str(self.write_workbook()),
            source_key="TEST",
            default_account_id=self.account.pk,
            report_dir=str(report_dir),
            commit=True,
            stdout=StringIO(),
        )

        backup_mock.assert_called_once()
        self.assertEqual(Member.objects.count(), 1)
        self.assertEqual(OwnershipClaim.objects.count(), 1)
        self.assertEqual(Payment.objects.count(), 1)

    @patch("ownership_claims.management.commands.import_ownership_claims.backup_sqlite_database")
    def test_management_command_never_backs_up_or_writes_a_blocked_import(self, backup_mock):
        path = self.write_workbook(sample_row(**{"جمع کل واریزی عضو واریزی": 1}))

        with self.assertRaises(CommandError):
            call_command(
                "import_ownership_claims",
                str(path),
                source_key="TEST",
                default_account_id=self.account.pk,
                report_dir=str(Path(self.temp_dir.name) / "reports"),
                commit=True,
                stdout=StringIO(),
            )

        backup_mock.assert_not_called()
        self.assertEqual(Member.objects.count(), 0)
