import shutil
import tempfile
from datetime import date
from decimal import Decimal
from io import StringIO

from django.core.exceptions import FieldDoesNotExist
from django.core.management import call_command
from django.test import TestCase, override_settings

from .admin import JalaliDateFormField, format_jalali
from .models import (
    ClaimAttachment,
    ATTACHMENT_MODELS,
    attachments_manager,
    Account,
    ClaimMembership,
    LandAllocationReference,
    Member,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)


class OwnershipClaimModelTests(TestCase):
    def setUp(self):
        self.member = Member.objects.create(
            membership_number="M-1",
            first_name="احمد",
            last_name="بهمن پور",
            national_id="0012345678",
        )
        self.reference = LandAllocationReference.objects.create(code="66316")
        self.claim = OwnershipClaim.objects.create(
            file_number=1,
            land_allocation_reference=self.reference,
            expected_total_price=Decimal("1140000"),
        )
        ClaimMembership.objects.create(claim=self.claim, member=self.member, share=1)

    def test_claim_payment_totals(self):
        Payment.objects.create(claim=self.claim, amount=Decimal("350000"))
        Payment.objects.create(claim=self.claim, amount=Decimal("100000"))

        self.assertEqual(self.claim.total_paid_amount, Decimal("450000"))
        self.assertEqual(self.claim.payment_balance, Decimal("690000"))

    def test_area_and_payment_amount_are_whole_number_decimals(self):
        self.assertEqual(OwnershipClaim._meta.get_field("allocated_area_sqm").decimal_places, 0)
        self.assertEqual(Payment._meta.get_field("amount").decimal_places, 0)

    def test_removed_payment_fields_are_not_in_schema(self):
        for field_name in (
            "order",
            "destination_name",
            "payment_source",
            "is_apparent_or_fictitious",
            "is_extra_collected",
        ):
            with self.assertRaises(FieldDoesNotExist):
                Payment._meta.get_field(field_name)

    def test_union_card_is_a_boolean_flag_and_documents_support_multiple_rows(self):
        self.claim.union_card_image.name = "claims/union-card.png"
        self.claim.save(update_fields=["union_card_image"])

        PowerOfAttorney.objects.create(
            claim=self.claim,
            sequence=1,
            principal_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            attorney_name="احمد علی بهمن پور",
            poa_number="97946",
        )
        PowerOfAttorney.objects.create(
            claim=self.claim,
            sequence=2,
            principal_name="احمد علی بهمن پور",
            attorney_name="احمد علی بهمن پور",
            poa_number="97947",
        )
        deed = NotarialTransferDeed.objects.create(
            claim=self.claim,
            transferor_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            transferee_name="احمد علی بهمن پور",
            deed_number="49525",
        )
        NotarialTransferDeed.objects.create(
            claim=self.claim,
            transferor_name="احمد علی بهمن پور",
            transferee_name="علی رضایی",
            deed_number="49526",
        )
        RegisteredOwnershipDeed.objects.create(
            notarial_transfer_deed=deed,
            ownership_booklet_number="B-1",
            registered_owner_name="احمد علی بهمن پور",
        )
        RegisteredOwnershipDeed.objects.create(
            notarial_transfer_deed=deed,
            ownership_booklet_number="B-2",
            registered_owner_name="احمد علی بهمن پور",
        )

        self.assertTrue(self.claim.has_union_card)
        self.assertEqual(self.claim.powers_of_attorney.count(), 2)
        self.assertEqual(self.claim.powers_of_attorney.order_by("sequence").first().poa_number, "97946")
        self.assertEqual(self.claim.notarial_transfer_deeds.count(), 2)
        self.assertEqual(deed.registered_ownership_deeds.count(), 2)
        # based_on_deed_number always mirrors the parent بنچاق's number...
        self.assertEqual(
            set(deed.registered_ownership_deeds.values_list("based_on_deed_number", flat=True)), {"49525"}
        )
        # ...and follows it when the number is corrected.
        deed.deed_number = "49999"
        deed.save()
        self.assertEqual(
            set(deed.registered_ownership_deeds.values_list("based_on_deed_number", flat=True)), {"49999"}
        )
        # registered deeds without a پلاک ثبتی are allowed; the booklet number is the required one
        self.assertFalse(RegisteredOwnershipDeed._meta.get_field("ownership_booklet_number").blank)

    def test_attachment_has_explicit_claim_foreign_key(self):
        attachment = self.claim.attachments.create(file="claims/general/example.jpg")
        self.assertEqual(attachment.owner, self.claim)
        self.assertFalse(any(field.name in {"content_type", "object_id", "attachment_type"} for field in attachment._meta.fields))

    def test_jalali_date_field_accepts_persian_calendar_input(self):
        field = JalaliDateFormField()
        parsed = field.clean("1403/05/12")

        self.assertEqual(parsed, date(2024, 8, 2))
        self.assertEqual(format_jalali(parsed), "1403/05/12")

    def test_optional_jalali_date_field_normalizes_blank_to_none(self):
        field = JalaliDateFormField(required=False)

        self.assertIsNone(field.clean(""))


class DashboardDemoDataCommandTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="taavoni-demo-test-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        for index in range(1, 4):
            LandAllocationReference.objects.create(code=f"REF-{index}")

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_seed_and_clear_demo_data_without_creating_allocation_references(self):
        output = StringIO()
        reference_count = LandAllocationReference.objects.count()

        call_command("seed_dashboard_demo", count=20, seed=1234, stdout=output)

        self.assertEqual(LandAllocationReference.objects.count(), reference_count)
        self.assertEqual(Member.objects.filter(membership_number__startswith="DEMO-M-").count(), 20)
        self.assertEqual(OwnershipClaim.objects.filter(region__name="DEMO").count(), 20)
        self.assertEqual(Account.objects.filter(account_number__startswith="DEMO-ACCOUNT-").count(), 4)
        self.assertTrue(Payment.objects.filter(claim__region__name="DEMO").exists())
        self.assertTrue(OwnershipClaim.objects.filter(region__name="DEMO").exclude(union_card_image="").exists())
        self.assertTrue(PowerOfAttorney.objects.filter(claim__region__name="DEMO").exists())
        self.assertGreater(
            PowerOfAttorney.objects.filter(claim__region__name="DEMO")
            .exclude(notary_city="")
            .values("notary_city")
            .distinct()
            .count(),
            5,
        )
        self.assertTrue(NotarialTransferDeed.objects.filter(claim__region__name="DEMO").exists())
        self.assertTrue(RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim__region__name="DEMO").exists())
        self.assertTrue(ClaimAttachment.objects.exists())

        call_command("seed_dashboard_demo", clear=True, stdout=output)

        self.assertFalse(Member.objects.filter(membership_number__startswith="DEMO-M-").exists())
        self.assertFalse(OwnershipClaim.objects.filter(region__name="DEMO").exists())
        self.assertFalse(Account.objects.filter(account_number__startswith="DEMO-ACCOUNT-").exists())
        self.assertEqual(LandAllocationReference.objects.count(), reference_count)


class Phase212ModelTests(TestCase):
    def test_removed_fields_and_shared_document_base(self):
        for name in ("entitlement_units", "is_free_buyer"):
            with self.assertRaises(FieldDoesNotExist):
                OwnershipClaim._meta.get_field(name)
        for model in (PowerOfAttorney, NotarialTransferDeed, RegisteredOwnershipDeed):
            for name in ("document_number", "document_date"):
                with self.assertRaises(FieldDoesNotExist):
                    model._meta.get_field(name)
        # All document types support an optional date.
        for model in (PowerOfAttorney, NotarialTransferDeed, RegisteredOwnershipDeed):
            self.assertEqual(str(model._meta.get_field("date").verbose_name), "تاریخ")
        with self.assertRaises(FieldDoesNotExist):
            RegisteredOwnershipDeed._meta.get_field("registered_reference")

    def test_registered_deeds_belong_to_a_notarial_deed_not_a_claim(self):
        with self.assertRaises(FieldDoesNotExist):
            RegisteredOwnershipDeed._meta.get_field("claim")
        claim = OwnershipClaim.objects.create(file_number=815475293)
        first = NotarialTransferDeed.objects.create(claim=claim, transferor_name="a", transferee_name="b", deed_number="1")
        second = NotarialTransferDeed.objects.create(claim=claim, transferor_name="b", transferee_name="c", deed_number="2")
        deed = RegisteredOwnershipDeed.objects.create(
            notarial_transfer_deed=second, ownership_booklet_number="X", registered_owner_name="c"
        )
        self.assertEqual(deed.claim, claim)
        self.assertEqual(deed.based_on_deed_number, "2")
        self.assertEqual(first.registered_ownership_deeds.count(), 0)

    def test_labels(self):
        self.assertEqual(str(OwnershipClaim._meta.get_field("primary_evidence_type").verbose_name), "مستند اصلی عضویت")
        self.assertEqual(str(OwnershipClaim._meta.get_field("land_allocation_reference").verbose_name), "منشاء تفویض وکالت")
        self.assertEqual(str(RegisteredOwnershipDeed._meta.get_field("registered_owner_name").verbose_name), "نام درج شده در سند")
        self.assertEqual(str(RegisteredOwnershipDeed._meta.get_field("based_on_notary_office_number").verbose_name), "شماره دفترخانه")
        self.assertEqual(str(NotarialTransferDeed._meta.get_field("deed_number").verbose_name), "شماره بنچاق")


class Phase29ModelTests(TestCase):
    def test_claim_flags_live_on_claim_not_member(self):
        for name in ("is_primary_member", "is_ministry_list_member"):
            with self.assertRaises(FieldDoesNotExist):
                Member._meta.get_field(name)
            self.assertFalse(OwnershipClaim._meta.get_field(name).default)
        for name in ("based_on_match_status", "based_on_transfer_deed"):
            with self.assertRaises(FieldDoesNotExist):
                RegisteredOwnershipDeed._meta.get_field(name)
        with self.assertRaises(FieldDoesNotExist):
            OwnershipClaim._meta.get_field("has_union_card")

    def test_has_union_card_is_derived_from_image(self):
        claim = OwnershipClaim.objects.create(file_number=867543606)
        self.assertFalse(claim.has_union_card)
        claim.union_card_image.name = "claims/card.png"
        self.assertTrue(claim.has_union_card)

    def test_member_identity_images_are_per_member(self):
        from .models import MemberIdentityImage

        member = Member.objects.create(membership_number="P29-M", first_name="a", last_name="b")
        MemberIdentityImage.objects.create(member=member, file="members/x.jpg", original_filename="x.jpg")
        MemberIdentityImage.objects.create(member=member, file="members/y.jpg", original_filename="y.jpg")
        self.assertEqual(member.identity_images.count(), 2)
