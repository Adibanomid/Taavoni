import shutil
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import Account, Attachment, LandAllocationReference, Member, OwnershipClaim, Payment

from .presentation import format_jalali


class LookupManagementTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="taavoni-lookup-test-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        self.user = get_user_model().objects.create_user(
            username="lookup-staff",
            password="test-pass",
            is_staff=True,
        )
        self.client.force_login(self.user)
        self.member = Member.objects.create(membership_number="LOOKUP-M", first_name="علی", last_name="آزمون")
        self.reference = LandAllocationReference.objects.create(code="REF-USED", description="قطعه مورد استفاده")
        self.claim = OwnershipClaim.objects.create(
            file_number="LOOKUP-C",
            member=self.member,
            land_allocation_reference=self.reference,
            allocated_area_sqm=250,
        )
        self.account = Account.objects.create(
            account_name="حساب استفاده‌شده",
            bank_name="بانک ملت",
            account_number="10001",
            account_type=Account.AccountType.UNION,
        )
        self.payment = Payment.objects.create(claim=self.claim, amount=450000, destination_account=self.account)

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_account_list_supports_search_filters_sorting_and_usage_summary(self):
        unused = Account.objects.create(account_name="حساب بدون پرداخت", account_number="20002")

        response = self.client.get(
            reverse("claims_dashboard:accounts_page"),
            {"q": "استفاده", "usage": "used", "sort": "-total_received"},
        )

        self.assertEqual(response.status_code, 200)
        accounts = list(response.context["accounts"])
        self.assertEqual([account.pk for account in accounts], [self.account.pk])
        self.assertEqual(accounts[0].payment_count, 1)
        self.assertEqual(accounts[0].total_received, 450000)
        self.assertNotContains(response, unused.account_name)
        self.assertContains(response, "lookupDeleteModal")
        self.assertContains(response, "lookup-management.css")
        self.assertContains(response, "lookup-actions-column")

    def test_account_create_normalizes_identifiers_and_rejects_duplicates(self):
        create_url = reverse("claims_dashboard:account_create_page")
        response = self.client.post(
            create_url,
            {
                "account_name": "  حساب جدید  ",
                "account_type": Account.AccountType.INDIVIDUAL,
                "bank_name": " بانک ملی ",
                "owner_name": " صاحب حساب ",
                "account_number": "۱۲ ۳۴ ۵۶",
                "iban": "",
                "notes": "",
            },
        )

        account = Account.objects.get(account_number="123456")
        self.assertRedirects(response, reverse("claims_dashboard:account_edit_page", args=[account.pk]))
        self.assertEqual(account.account_name, "حساب جدید")
        self.assertEqual(account.bank_name, "بانک ملی")

        duplicate_response = self.client.post(
            create_url,
            {
                "account_name": "تکراری",
                "account_type": Account.AccountType.UNKNOWN,
                "account_number": "۱۲۳۴۵۶",
                "iban": "",
            },
        )
        self.assertEqual(duplicate_response.status_code, 200)
        self.assertContains(duplicate_response, "حساب دیگری با این شماره حساب ثبت شده است")
        self.assertEqual(Account.objects.filter(account_number="123456").count(), 1)

    def test_account_form_requires_an_account_number_or_iban_and_validates_iranian_iban(self):
        url = reverse("claims_dashboard:account_create_page")
        missing_response = self.client.post(
            url,
            {"account_name": "فاقد شناسه", "account_type": Account.AccountType.UNKNOWN},
        )
        invalid_iban_response = self.client.post(
            url,
            {
                "account_name": "شبای نامعتبر",
                "account_type": Account.AccountType.UNKNOWN,
                "iban": "IR123",
            },
        )

        self.assertContains(missing_response, "حداقل شماره حساب یا شماره شبا را وارد کنید")
        self.assertContains(invalid_iban_response, "شماره شبا باید بین ۸ تا ۳۴ نویسه")

    def test_account_edit_and_protected_delete(self):
        edit_url = reverse("claims_dashboard:account_edit_page", args=[self.account.pk])
        response = self.client.post(
            edit_url,
            {
                "account_name": "حساب ویرایش‌شده",
                "account_type": Account.AccountType.DEVELOPMENT_COMPANY,
                "bank_name": "بانک تجارت",
                "owner_name": "تعاونی",
                "account_number": "10001",
                "iban": "",
                "notes": "اصلاح شد",
            },
        )
        self.assertRedirects(response, edit_url)
        self.account.refresh_from_db()
        self.assertEqual(self.account.account_name, "حساب ویرایش‌شده")

        blocked = self.client.post(reverse("claims_dashboard:account_delete_page", args=[self.account.pk]), follow=True)
        self.assertTrue(Account.objects.filter(pk=self.account.pk).exists())
        self.assertContains(blocked, "این حساب در ۱ پرداخت استفاده شده است")

    def test_unreferenced_account_delete_removes_generic_attachment_file(self):
        account = Account.objects.create(account_name="حساب قابل حذف", account_number="30003")
        attachment = Attachment.objects.create(
            content_type=ContentType.objects.get_for_model(account),
            object_id=account.pk,
            file=SimpleUploadedFile("account.txt", b"account attachment"),
        )
        file_path = Path(attachment.file.path)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("claims_dashboard:account_delete_page", args=[account.pk]))

        self.assertRedirects(response, reverse("claims_dashboard:accounts_page"))
        self.assertFalse(Account.objects.filter(pk=account.pk).exists())
        self.assertFalse(Attachment.objects.filter(pk=attachment.pk).exists())
        self.assertFalse(file_path.exists())

    def test_allocation_list_supports_search_usage_sorting_and_metrics(self):
        unused = LandAllocationReference.objects.create(code="REF-UNUSED", description="فاقد پرونده")

        response = self.client.get(
            reverse("claims_dashboard:allocation_references_page"),
            {"q": "USED", "usage": "used", "sort": "-total_claimed_area"},
        )

        self.assertEqual(response.status_code, 200)
        references = list(response.context["references"])
        self.assertEqual([reference.pk for reference in references], [self.reference.pk])
        self.assertEqual(references[0].claim_count, 1)
        self.assertEqual(references[0].total_claimed_area, 250)
        self.assertNotContains(response, unused.code)
        self.assertContains(response, "lookupDeleteModal")
        self.assertEqual(references[0].updated_at_display, format_jalali(self.reference.updated_at))

    def test_allocation_create_normalizes_code_and_rejects_duplicate(self):
        create_url = reverse("claims_dashboard:allocation_reference_create_page")
        response = self.client.post(create_url, {"code": "  ۶۶۳   ۱۶  ", "description": " توضیح "})

        reference = LandAllocationReference.objects.get(code="663 16")
        self.assertRedirects(
            response,
            reverse("claims_dashboard:allocation_reference_edit_page", args=[reference.pk]),
        )
        self.assertEqual(reference.description, "توضیح")

        duplicate_response = self.client.post(create_url, {"code": "663 16", "description": ""})
        self.assertContains(duplicate_response, "این شناسه تخصیص زمین قبلاً ثبت شده است")
        self.assertEqual(LandAllocationReference.objects.filter(code="663 16").count(), 1)

    def test_allocation_edit_and_protected_delete(self):
        edit_url = reverse("claims_dashboard:allocation_reference_edit_page", args=[self.reference.pk])
        response = self.client.post(edit_url, {"code": "REF-EDITED", "description": "ویرایش شد"})
        self.assertRedirects(response, edit_url)
        self.reference.refresh_from_db()
        self.assertEqual(self.reference.code, "REF-EDITED")

        blocked = self.client.post(
            reverse("claims_dashboard:allocation_reference_delete_page", args=[self.reference.pk]),
            follow=True,
        )
        self.assertTrue(LandAllocationReference.objects.filter(pk=self.reference.pk).exists())
        self.assertContains(blocked, "این شناسه تخصیص در ۱ پرونده استفاده شده است")

    def test_unreferenced_allocation_can_be_deleted_and_delete_routes_are_post_only(self):
        reference = LandAllocationReference.objects.create(code="REF-DELETE")
        delete_url = reverse("claims_dashboard:allocation_reference_delete_page", args=[reference.pk])

        self.assertEqual(self.client.get(delete_url).status_code, 405)
        response = self.client.post(delete_url)

        self.assertRedirects(response, reverse("claims_dashboard:allocation_references_page"))
        self.assertFalse(LandAllocationReference.objects.filter(pk=reference.pk).exists())
        self.assertEqual(
            self.client.get(reverse("claims_dashboard:account_delete_page", args=[self.account.pk])).status_code,
            405,
        )

    def test_lookup_management_pages_require_staff_access_and_are_in_navigation(self):
        sidebar_response = self.client.get(reverse("claims_dashboard:accounts_page"))
        self.assertContains(sidebar_response, reverse("claims_dashboard:allocation_references_page"))
        self.assertContains(sidebar_response, reverse("claims_dashboard:accounts_page"))

        self.client.logout()
        for url in (
            reverse("claims_dashboard:accounts_page"),
            reverse("claims_dashboard:account_create_page"),
            reverse("claims_dashboard:allocation_references_page"),
            reverse("claims_dashboard:allocation_reference_create_page"),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response.url)
