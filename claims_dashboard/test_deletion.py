import shutil
import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import attachments_manager, ClaimMembership, Member, MemberPhone, OwnershipClaim, Payment, PowerOfAttorney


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

    def create_claim(self, member, number='893369753'):
        claim = OwnershipClaim.objects.create(file_number=number)
        ClaimMembership.objects.create(claim=claim, member=member, share=1)
        return claim

    def attach(self, target, name):
        attachment = attachments_manager(target).create(
            file=SimpleUploadedFile(name, b"stage-four-delete-test"),
            original_filename=name,
        )
        return attachment, Path(attachment.file.path)

    def test_claim_delete_removes_dependants_and_files_but_preserves_member(self):
        member = self.create_member()
        phone = MemberPhone.objects.create(member=member, phone_number="09120000000")
        claim = self.create_claim(member)
        claim.union_card_image.save("card.png", SimpleUploadedFile("card.png", b"card"), save=True)
        payment = Payment.objects.create(claim=claim, amount=1000)
        poa = PowerOfAttorney.objects.create(
            claim=claim,
            sequence=1,
            principal_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            attorney_name=str(member),
            poa_number="POA-DELETE",
        )
        member_attachment, member_file = self.attach(member, "member.txt")
        related = [self.attach(target, f"related-{target._meta.model_name}.txt") for target in (claim, payment, poa)]

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("claims_dashboard:claim_delete_page", args=[claim.pk]))

        self.assertRedirects(response, reverse("claims_dashboard:claims_page"))
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())
        self.assertFalse(PowerOfAttorney.objects.filter(pk=poa.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertTrue(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertTrue(type(member_attachment).objects.filter(pk=member_attachment.pk).exists())
        self.assertTrue(member_file.exists())
        for attachment, file_path in related:
            self.assertFalse(type(attachment).objects.filter(pk=attachment.pk).exists())
            self.assertFalse(file_path.exists())

    def test_claim_delete_never_removes_the_member_even_if_a_legacy_flag_is_posted(self):
        # Claim deletion no longer cascades to members at all: members are
        # independent records that may be linked to other claims, so a claim
        # delete always preserves them regardless of any posted flag.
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
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())
        self.assertTrue(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertTrue(type(attachment).objects.filter(pk=attachment.pk).exists())
        self.assertTrue(file_path.exists())

    def test_claim_delete_succeeds_when_member_has_another_claim_and_both_survive(self):
        member = self.create_member()
        claim = self.create_claim(member)
        other_claim = self.create_claim(member, '847015935')

        response = self.client.post(
            reverse("claims_dashboard:claim_delete_page", args=[claim.pk]),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(OwnershipClaim.objects.filter(pk=other_claim.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member.pk).exists())

    def test_claim_delete_preserves_all_co_members_of_a_multi_member_claim(self):
        member_a = self.create_member("M-A")
        member_b = self.create_member("M-B")
        claim = OwnershipClaim.objects.create(file_number=807746778)
        ClaimMembership.objects.create(claim=claim, member=member_a, share="0.5")
        ClaimMembership.objects.create(claim=claim, member=member_b, share="0.5")

        response = self.client.post(
            reverse("claims_dashboard:claim_delete_page", args=[claim.pk]),
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(OwnershipClaim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member_a.pk).exists())
        self.assertTrue(Member.objects.filter(pk=member_b.pk).exists())

    def test_member_delete_removes_phones_attachments_and_files(self):
        member = self.create_member()
        phone = MemberPhone.objects.create(member=member, phone_number="09122222222")
        member_attachment, member_file = self.attach(member, "member-only.txt")
        photo = SimpleUploadedFile("photo.jpg", b"photo")
        member.photo.save("photo.jpg", photo)
        photo_file = Path(member.photo.path)

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("claims_dashboard:member_delete_page", args=[member.pk]))

        self.assertRedirects(response, reverse("claims_dashboard:members_page"))
        self.assertFalse(Member.objects.filter(pk=member.pk).exists())
        self.assertFalse(MemberPhone.objects.filter(pk=phone.pk).exists())
        self.assertFalse(type(member_attachment).objects.filter(pk=member_attachment.pk).exists())
        self.assertFalse(member_file.exists())
        self.assertFalse(photo_file.exists())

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
        self.assertContains(response, "ابتدا عضویت‌های وابسته را بررسی یا حذف کنید")

    def test_delete_pages_reject_get_requests_and_render_confirmation_modals(self):
        member = self.create_member()
        claim = self.create_claim(member)

        claim_page = self.client.get(reverse("claims_dashboard:claim_page", args=[claim.pk]))
        member_page = self.client.get(reverse("claims_dashboard:member_page", args=[member.pk]))

        self.assertContains(claim_page, "deleteClaimModal")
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
