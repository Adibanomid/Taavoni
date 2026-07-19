import shutil
import tempfile
from datetime import date
from decimal import Decimal
from io import StringIO

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldDoesNotExist
from django.core.management import call_command
from django.test import TestCase, override_settings

from .admin import JalaliDateFormField, format_jalali
from .models import (
    Attachment,
    Account,
    LandAllocationReference,
    Member,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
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
            file_number="C-1",
            member=self.member,
            land_allocation_reference=self.reference,
            expected_total_price=Decimal("1140000"),
        )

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

    def test_zero_or_one_document_of_each_type(self):
        UnionCard.objects.create(claim=self.claim, card_number="CARD-1")
        PowerOfAttorney.objects.create(
            claim=self.claim,
            principal_name="شرکت تعاونی برق",
            attorney_name="احمد علی بهمن پور",
            poa_number="97946",
        )
        deed = NotarialTransferDeed.objects.create(
            claim=self.claim,
            transferor_name="شرکت تعاونی برق",
            transferee_name="احمد علی بهمن پور",
            deed_number="49525",
        )
        RegisteredOwnershipDeed.objects.create(
            claim=self.claim,
            registered_reference="316/1447",
            registered_owner_name="احمد علی بهمن پور",
            based_on_deed_number="49525",
            based_on_transfer_deed=deed,
        )

        self.assertEqual(self.claim.union_card.card_number, "CARD-1")
        self.assertEqual(self.claim.power_of_attorney.poa_number, "97946")
        self.assertEqual(self.claim.notarial_transfer_deed.deed_number, "49525")
        self.assertEqual(self.claim.registered_ownership_deed.based_on_transfer_deed, deed)

    def test_generic_attachment_can_attach_to_claim(self):
        content_type = ContentType.objects.get_for_model(OwnershipClaim)
        attachment = Attachment.objects.create(
            content_type=content_type,
            object_id=self.claim.id,
            file="evidence/test/example.jpg",
            attachment_type=Attachment.AttachmentType.DOCUMENT_SCAN,
        )

        self.assertEqual(attachment.content_object, self.claim)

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
        self.assertEqual(OwnershipClaim.objects.filter(file_number__startswith="DEMO-C-").count(), 20)
        self.assertEqual(Account.objects.filter(account_number__startswith="DEMO-ACCOUNT-").count(), 4)
        self.assertTrue(Payment.objects.filter(claim__file_number__startswith="DEMO-C-").exists())
        self.assertTrue(UnionCard.objects.filter(claim__file_number__startswith="DEMO-C-").exists())
        self.assertTrue(PowerOfAttorney.objects.filter(claim__file_number__startswith="DEMO-C-").exists())
        self.assertGreater(
            PowerOfAttorney.objects.filter(claim__file_number__startswith="DEMO-C-")
            .exclude(notary_city="")
            .values("notary_city")
            .distinct()
            .count(),
            5,
        )
        self.assertTrue(NotarialTransferDeed.objects.filter(claim__file_number__startswith="DEMO-C-").exists())
        self.assertTrue(RegisteredOwnershipDeed.objects.filter(claim__file_number__startswith="DEMO-C-").exists())
        self.assertTrue(Attachment.objects.exists())

        call_command("seed_dashboard_demo", clear=True, stdout=output)

        self.assertFalse(Member.objects.filter(membership_number__startswith="DEMO-M-").exists())
        self.assertFalse(OwnershipClaim.objects.filter(file_number__startswith="DEMO-C-").exists())
        self.assertFalse(Account.objects.filter(account_number__startswith="DEMO-ACCOUNT-").exists())
        self.assertEqual(LandAllocationReference.objects.count(), reference_count)
