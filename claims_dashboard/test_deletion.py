import shutil
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import Attachment, Member, MemberPhone, OwnershipClaim, Payment, UnionCard


class DeletionWorkflowTests(TestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix="taavoni-deletion-test-")
        self.settings_override = override_settings(MEDIA_ROOT=self.media_root)
        self.settings_override.enable()
        self.user = get_user_model().objects.create_user(
            username="deletion-staff",
            password="test-pass",
            is_staff=True,
        )
        self.client.force_login(self.user)

    def tearDown(self):
        self.settings_override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def create_member(self, number="M-DELETE"):
        return Member.objects.create(membership_number=number, first_name="علی", last_name="آزمون")

    def create_claim(self, member, number="C-DELETE"):
        return OwnershipClaim.objects.create(file_number=number, member=member)

    def attach(self, target, name):
        attachment = Attachment.objects.create(
            content_type=ContentType.objects.get_for_model(target),
            object_id=target.pk,
            file=SimpleUploadedFile(name, b"stage-four-delete-test"),
            original_filename=name,
        )
        return attachment, Path(attachment.file.path)

    def test_claim_delete_removes_dependants_and_files_but_preserves_member(self):
        member = self.create_member()
        phone = MemberPhone.objects.create(member=member, phone_number="09120000000")
        claim = self.create_claim(member)
        payment = Payment.objects.create(claim=claim, amount=1000)
        card = UnionCard.objects.create(claim=claim, card_number="CARD-DELETE")
        member_attachment, member_file = self.attach(member, "member.txt")
        related = [self.attach(target, f"related-{target._meta.model_name}.txt") for target in (claim, payment, card)]

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("claims_dashboard:claim_delete_page", args=[claim.pk]))

        self.assertRedirects(response, reverse("claims_dashboard:claims_page"))
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())
        self.assertFalse(UnionCard.objects.filter(pk=card.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertTrue(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertTrue(Attachment.objects.filter(pk=member_attachment.pk).exists())
        self.assertTrue(member_file.exists())
        for attachment, file_path in related:
            self.assertFalse(Attachment.objects.filter(pk=attachment.pk).exists())
            self.assertFalse(file_path.exists())

    def test_claim_delete_can_remove_an_unreferenced_member(self):
        member = self.create_member()
        phone = MemberPhone.objects.create(member=member, phone_number="09121111111")
        claim = self.create_claim(member)
        attachment, file_path = self.attach(member, "member-and-claim.txt")

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                reverse("claims_dashboard:claim_delete_page", args=[claim.pk]),
                {"delete_member": "1"},
            )

        self.assertRedirects(response, reverse("claims_dashboard:claims_page"))
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertFalse(Member.objects.filter(pk=member.pk).exists())
        self.assertFalse(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertFalse(Attachment.objects.filter(pk=attachment.pk).exists())
        self.assertFalse(file_path.exists())

    def test_claim_and_member_delete_is_blocked_when_member_has_another_claim(self):
        member = self.create_member()
        claim = self.create_claim(member)
        other_claim = self.create_claim(member, "C-OTHER")

        response = self.client.post(
            reverse("claims_dashboard:claim_delete_page", args=[claim.pk]),
            {"delete_member": "1"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(OwnershipClaim.objects.filter(pk=other_claim.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertContains(response, "عضو در پرونده‌های دیگری استفاده شده است")

    def test_claim_and_member_delete_is_blocked_when_claim_has_partner_relations(self):
        member = self.create_member()
        claim = self.create_claim(member)
        partner_member = self.create_member("M-PARTNER")
        partner_claim = self.create_claim(partner_member, "C-PARTNER")
        claim.partners.add(partner_claim)

        response = self.client.post(
            reverse("claims_dashboard:claim_delete_page", args=[claim.pk]),
            {"delete_member": "1"},
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertContains(response, "با پرونده‌های شریک مرتبط است")

    def test_member_delete_removes_phones_attachments_and_files(self):
        member = self.create_member()
        phone = MemberPhone.objects.create(member=member, phone_number="09122222222")
        member_attachment, member_file = self.attach(member, "member-only.txt")
        phone_attachment, phone_file = self.attach(phone, "phone-only.txt")

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("claims_dashboard:member_delete_page", args=[member.pk]))

        self.assertRedirects(response, reverse("claims_dashboard:members_page"))
        self.assertFalse(Member.objects.filter(pk=member.pk).exists())
        self.assertFalse(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertFalse(Attachment.objects.filter(pk__in=[member_attachment.pk, phone_attachment.pk]).exists())
        self.assertFalse(member_file.exists())
        self.assertFalse(phone_file.exists())

    def test_member_delete_is_blocked_while_claim_exists(self):
        member = self.create_member()
        claim = self.create_claim(member)

        response = self.client.post(
            reverse("claims_dashboard:member_delete_page", args=[member.pk]),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertTrue(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertContains(response, "ابتدا پرونده‌های وابسته را بررسی یا حذف کنید")

    def test_delete_pages_reject_get_requests_and_render_confirmation_modals(self):
        member = self.create_member()
        claim = self.create_claim(member)

        claim_page = self.client.get(reverse("claims_dashboard:claim_page", args=[claim.pk]))
        member_page = self.client.get(reverse("claims_dashboard:member_page", args=[member.pk]))

        self.assertContains(claim_page, "deleteClaimModal")
        self.assertContains(claim_page, "delete_member")
        self.assertContains(member_page, "deleteMemberModal")
        self.assertContains(member_page, "disabled")
        self.assertEqual(
            self.client.get(reverse("claims_dashboard:claim_delete_page", args=[claim.pk])).status_code,
            405,
        )
        self.assertEqual(
            self.client.get(reverse("claims_dashboard:member_delete_page", args=[member.pk])).status_code,
            405,
        )
