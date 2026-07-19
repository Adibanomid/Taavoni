import shutil
import tempfile
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import (
    Account,
    Attachment,
    EvidenceStatus,
    LandAllocationReference,
    Member,
    MemberPhone,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    UnionCard,
)

from .authoring_services import normalize_blank_model_dates


class AuthoringPageTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="taavoni-authoring-test-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        self.user = get_user_model().objects.create_user(
            username="authoring-staff",
            password="test-pass",
            is_staff=True,
        )
        self.client.force_login(self.user)
        self.reference = LandAllocationReference.objects.create(code="REF-01")
        self.account = Account.objects.create(account_name="حساب اصلی", bank_name="بانک ملت")

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def claim_payload(self, **overrides):
        payload = {
            "member-link-member_mode": "new",
            "member-membership_number": "M-100",
            "member-first_name": "احمد",
            "member-last_name": "بهمن‌پور",
            "member-father_name": "علی",
            "member-birth_date": "1360/02/10",
            "member-national_id": "۰۰۱۲۳۴۵۶۷۸",
            "member-birth_certificate_number": "۱۲۳",
            "member-address": "تهران",
            "member-share_amount": "۲٫۵",
            "member-notes": "عضو آزمایشی",
            "phones-TOTAL_FORMS": "1",
            "phones-INITIAL_FORMS": "0",
            "phones-MIN_NUM_FORMS": "0",
            "phones-MAX_NUM_FORMS": "1000",
            "phones-0-phone_number": "۰۹۱۲-۰۰۰-۰۰۰۰",
            "phones-0-phone_type": MemberPhone.PhoneType.MOBILE,
            "claim-file_number": "C-100",
            "claim-land_allocation_reference": str(self.reference.pk),
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            "claim-allocated_area_sqm": "۲۵۰",
            "claim-entitlement_units": "1.5",
            "claim-status": OwnershipClaimStatus.NEEDS_REVIEW,
            "claim-expected_total_price": "۱,۱۴۰,۰۰۰",
            "claim-notes": "پرونده آزمایشی",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "0",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-paid_at": "1403/05/12",
            "payments-0-amount": "۴۰۰,۰۰۰",
            "payments-0-destination_account": str(self.account.pk),
            "payments-0-receipt_number": "R-100",
            "payments-0-status": EvidenceStatus.UNVERIFIED,
            "payments-0-notes": "قسط اول",
            "union_card-enabled": "on",
            "union_card-status": EvidenceStatus.UNVERIFIED,
            "union_card-card_number": "CARD-100",
            "union_card-holder_name": "احمد بهمن‌پور",
            "union_card-prepaid_amount": "۱۰۰,۰۰۰",
        }
        payload.update(overrides)
        return payload

    def test_claim_create_page_uses_velzon_tabbed_aggregate_workflow(self):
        response = self.client.get(reverse("claims_dashboard:claim_create_page"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "authoring-member-tab")
        self.assertContains(response, "authoring-claim-tab")
        self.assertContains(response, "authoring-payments-tab")
        self.assertContains(response, "authoring-documents-tab")
        self.assertContains(response, "authoring-attachments-tab")
        self.assertContains(response, "data-next-tab=\"authoring-claim-tab\"")
        self.assertContains(response, "authoring-member-flags")
        self.assertContains(response, "ثبت عضو جدید")
        self.assertContains(response, "انتخاب عضو موجود")

    def test_service_boundary_normalizes_blank_model_dates(self):
        member = Member(membership_number="M-DATE-GUARD", first_name="تست", last_name="تاریخ")
        member.birth_date = ""

        normalize_blank_model_dates(member)

        self.assertIsNone(member.birth_date)

    def test_create_claim_saves_complete_aggregate_and_attachment_targets(self):
        payload = self.claim_payload()
        payload.update(
            {
                "member-attachments": SimpleUploadedFile("identity.jpg", b"identity-image", content_type="image/jpeg"),
                "claim-attachments": SimpleUploadedFile("claim.pdf", b"claim-pdf", content_type="application/pdf"),
                "payments-0-attachments": SimpleUploadedFile("receipt.jpg", b"receipt-image", content_type="image/jpeg"),
                "union_card-attachments": SimpleUploadedFile("card.jpg", b"card-image", content_type="image/jpeg"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.select_related("member").get(file_number="C-100")
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(claim.member.national_id, "0012345678")
        self.assertEqual(claim.member.share_amount, Decimal("2.5"))
        self.assertEqual(claim.member.phones.get().phone_number, "09120000000")
        self.assertEqual(claim.allocated_area_sqm, Decimal("250"))
        self.assertEqual(claim.expected_total_price, Decimal("1140000"))
        payment = claim.payments.get()
        self.assertEqual(payment.paid_at, date(2024, 8, 2))
        self.assertEqual(payment.amount, Decimal("400000"))
        self.assertEqual(claim.union_card.card_number, "CARD-100")
        self.assertFalse(hasattr(claim, "power_of_attorney"))

        target_models = set(
            Attachment.objects.values_list("content_type__model", flat=True)
        )
        self.assertEqual(target_models, {"member", "ownershipclaim", "payment", "unioncard"})
        self.assertEqual(Attachment.objects.count(), 4)
        self.assertTrue(all(len(value) == 64 for value in Attachment.objects.values_list("sha256", flat=True)))

    def test_create_claim_can_select_existing_member_without_duplicate(self):
        member = Member.objects.create(
            membership_number="M-EXISTING",
            first_name="مریم",
            last_name="احمدی",
            national_id="0012345679",
        )
        payload = self.claim_payload(
            **{
                "member-link-member_mode": "existing",
                "member-link-existing_member": str(member.pk),
                "claim-file_number": "C-EXISTING",
                "payments-TOTAL_FORMS": "0",
                "union_card-enabled": "",
            }
        )
        for key in list(payload):
            if (
                (key.startswith("member-") and not key.startswith("member-link-"))
                or key.startswith("phones-")
                or key.startswith("payments-0-")
            ):
                payload.pop(key)

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number="C-EXISTING")
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(claim.member, member)
        self.assertEqual(Member.objects.count(), 1)

    def test_minimal_browser_payload_normalizes_blank_optional_dates(self):
        payload = {
            "member-link-member_mode": "new",
            "member-membership_number": "M-MINIMAL",
            "member-first_name": "آزمون",
            "member-last_name": "حداقلی",
            "member-father_name": "",
            "member-birth_date": "",
            "member-national_id": "",
            "member-birth_certificate_number": "",
            "member-address": "",
            "member-share_amount": "",
            "member-notes": "",
            "phones-TOTAL_FORMS": "1",
            "phones-INITIAL_FORMS": "0",
            "phones-MIN_NUM_FORMS": "0",
            "phones-MAX_NUM_FORMS": "1000",
            "phones-0-id": "",
            "phones-0-phone_number": "",
            "phones-0-phone_type": MemberPhone.PhoneType.MOBILE,
            "claim-file_number": "C-MINIMAL",
            "claim-land_allocation_reference": "",
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNKNOWN,
            "claim-allocated_area_sqm": "",
            "claim-entitlement_units": "",
            "claim-status": OwnershipClaimStatus.UNKNOWN,
            "claim-expected_total_price": "",
            "claim-notes": "",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "0",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-id": "",
            "payments-0-paid_at": "",
            "payments-0-amount": "",
            "payments-0-destination_account": "",
            "payments-0-receipt_number": "",
            "payments-0-status": EvidenceStatus.UNVERIFIED,
            "payments-0-notes": "",
        }

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.select_related("member").get(file_number="C-MINIMAL")
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertIsNone(claim.member.birth_date)
        self.assertFalse(claim.payments.exists())

    def test_invalid_required_member_and_document_fields_prevent_all_writes(self):
        payload = self.claim_payload(
            **{
                "member-first_name": "",
                "power_of_attorney-enabled": "on",
                "power_of_attorney-status": EvidenceStatus.UNVERIFIED,
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "این فیلد لازم است.", count=4)
        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)

    def test_late_save_failure_rolls_back_member_claim_payment_and_document(self):
        with patch("claims_dashboard.authoring_services._save_documents", side_effect=RuntimeError("late failure")):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("claims_dashboard:claim_create_page"), self.claim_payload())

        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(UnionCard.objects.count(), 0)

    def test_edit_claim_updates_member_claim_payment_and_optional_document(self):
        member = Member.objects.create(membership_number="M-EDIT", first_name="علی", last_name="رضایی")
        MemberPhone.objects.create(member=member, phone_number="09121111111")
        claim = OwnershipClaim.objects.create(
            file_number="C-EDIT",
            member=member,
            land_allocation_reference=self.reference,
            primary_evidence_type=OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            status=OwnershipClaimStatus.UNKNOWN,
            expected_total_price=Decimal("1000"),
        )
        payment = Payment.objects.create(
            claim=claim,
            amount=Decimal("100"),
            destination_account=self.account,
            status=EvidenceStatus.UNVERIFIED,
        )
        UnionCard.objects.create(claim=claim, card_number="OLD-CARD", status=EvidenceStatus.UNVERIFIED)

        payload = {
            "member-membership_number": "M-EDIT",
            "member-first_name": "علی ویرایش‌شده",
            "member-last_name": "رضایی",
            "phones-TOTAL_FORMS": "1",
            "phones-INITIAL_FORMS": "1",
            "phones-MIN_NUM_FORMS": "0",
            "phones-MAX_NUM_FORMS": "1000",
            "phones-0-id": str(member.phones.get().pk),
            "phones-0-phone_number": "09121111111",
            "phones-0-phone_type": MemberPhone.PhoneType.MOBILE,
            "claim-file_number": "C-EDIT",
            "claim-land_allocation_reference": str(self.reference.pk),
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            "claim-allocated_area_sqm": "300",
            "claim-status": OwnershipClaimStatus.NEEDS_REVIEW,
            "claim-expected_total_price": "1200",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "1",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-id": str(payment.pk),
            "payments-0-amount": "250",
            "payments-0-destination_account": str(self.account.pk),
            "payments-0-status": EvidenceStatus.VERIFIED,
            "union_card-enabled": "on",
            "union_card-status": EvidenceStatus.VERIFIED,
            "union_card-card_number": "NEW-CARD",
        }

        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]), payload)

        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        claim.refresh_from_db()
        member.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(member.first_name, "علی ویرایش‌شده")
        self.assertEqual(claim.allocated_area_sqm, Decimal("300"))
        self.assertEqual(claim.status, OwnershipClaimStatus.NEEDS_REVIEW)
        self.assertEqual(payment.amount, Decimal("250"))
        self.assertEqual(payment.status, EvidenceStatus.VERIFIED)
        self.assertEqual(claim.union_card.card_number, "NEW-CARD")

    def test_disabling_document_and_deleting_payment_remove_generic_attachments(self):
        member = Member.objects.create(membership_number="M-DELETE", first_name="سارا", last_name="کاظمی")
        claim = OwnershipClaim.objects.create(
            file_number="C-DELETE",
            member=member,
            primary_evidence_type=OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            status=OwnershipClaimStatus.UNKNOWN,
        )
        payment = Payment.objects.create(claim=claim, amount=100, status=EvidenceStatus.UNVERIFIED)
        card = UnionCard.objects.create(claim=claim, card_number="DELETE-CARD", status=EvidenceStatus.UNVERIFIED)
        for target in (payment, card):
            Attachment.objects.create(
                content_type=ContentType.objects.get_for_model(target),
                object_id=target.pk,
                file="evidence/test/file.jpg",
            )
        payload = {
            "member-membership_number": member.membership_number,
            "member-first_name": member.first_name,
            "member-last_name": member.last_name,
            "phones-TOTAL_FORMS": "0",
            "phones-INITIAL_FORMS": "0",
            "phones-MIN_NUM_FORMS": "0",
            "phones-MAX_NUM_FORMS": "1000",
            "claim-file_number": claim.file_number,
            "claim-primary_evidence_type": claim.primary_evidence_type,
            "claim-status": claim.status,
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "1",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-id": str(payment.pk),
            "payments-0-amount": "100",
            "payments-0-status": payment.status,
            "payments-0-DELETE": "on",
        }

        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]), payload)

        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())
        self.assertFalse(UnionCard.objects.filter(pk=card.pk).exists())
        self.assertEqual(Attachment.objects.count(), 0)

    def test_separate_member_create_page_saves_phones_and_identity_files(self):
        payload = {
            "member-membership_number": "M-SEPARATE",
            "member-first_name": "نگار",
            "member-last_name": "محمدی",
            "member-national_id": "۰۰۱۲۳۴۵۶۸۰",
            "member-attachments": SimpleUploadedFile("identity.pdf", b"identity", content_type="application/pdf"),
            "phones-TOTAL_FORMS": "1",
            "phones-INITIAL_FORMS": "0",
            "phones-MIN_NUM_FORMS": "0",
            "phones-MAX_NUM_FORMS": "1000",
            "phones-0-phone_number": "۰۲۱ ۱۲۳۴۵۶۷۸",
            "phones-0-phone_type": MemberPhone.PhoneType.HOME,
        }

        response = self.client.post(reverse("claims_dashboard:member_create_page"), payload)

        member = Member.objects.get(membership_number="M-SEPARATE")
        self.assertRedirects(response, reverse("claims_dashboard:member_page", args=[member.pk]))
        self.assertEqual(member.national_id, "0012345680")
        self.assertEqual(member.phones.get().phone_number, "02112345678")
        attachment = Attachment.objects.get()
        self.assertEqual(attachment.content_object, member)
        self.assertEqual(attachment.attachment_type, Attachment.AttachmentType.IDENTITY)

    def test_authoring_pages_require_staff_access(self):
        self.client.logout()

        for url in (
            reverse("claims_dashboard:claim_create_page"),
            reverse("claims_dashboard:member_create_page"),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response.url)
