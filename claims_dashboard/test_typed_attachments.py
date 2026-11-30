import shutil
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import (
    ATTACHMENT_MODELS, ClaimAttachment, Member, NotarialTransferDeed,
    OwnershipClaim, Payment, PowerOfAttorney, RegisteredOwnershipDeed,
)
from .authoring_forms import AttachmentDeletionForm
from .authoring_services import create_attachments, claim_attachment_queryset
from .services import serialize_claim_detail


class TypedAttachmentTests(TestCase):
    def setUp(self):
        self.directory = tempfile.mkdtemp()
        self.override = override_settings(MEDIA_ROOT=self.directory, CLAIM_UPLOAD_STAGING_ROOT=Path(self.directory) / "private-staging")
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(shutil.rmtree, self.directory, True)
        self.claim = OwnershipClaim.objects.create(file_number=872313079)
        self.member = Member.objects.create(membership_number='872313079', first_name="A", last_name="B")
        self.claim.claim_memberships.create(member=self.member, share=1)

    def upload(self, owner, name="scan.png"):
        return create_attachments(owner, [SimpleUploadedFile(name, b"document bytes")])[0]

    def section_files(self):
        poa = PowerOfAttorney.objects.create(claim=self.claim, sequence=1, poa_number="P", principal_name="A")
        deed = NotarialTransferDeed.objects.create(claim=self.claim, deed_number="D", transferor_name="A", transferee_name="B")
        registered = RegisteredOwnershipDeed.objects.create(notarial_transfer_deed=deed, ownership_booklet_number="R", registered_owner_name="B")
        payment = Payment.objects.create(claim=self.claim, amount=100)
        return {"people": [self.upload(self.member)], "general": [self.upload(self.claim)],
                "poa": [self.upload(poa)], "deeds": [self.upload(deed), self.upload(registered)],
                "payments": [self.upload(payment, "receipt.pdf")]}

    def login_staff(self):
        self.client.force_login(get_user_model().objects.create_user(username="attachment-staff", is_staff=True))

    def test_edit_and_resumed_create_show_each_saved_file_in_its_own_tab(self):
        self.login_staff()
        files = self.section_files()
        urls = [reverse("claims_dashboard:claim_edit_page", args=[self.claim.pk]),
                reverse("claims_dashboard:claim_create_page") + f"?draft={self.claim.pk}"]
        for url in urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)
                html = response.content.decode()
                for section, items in files.items():
                    block = html.split(f'data-saved-attachments="{section}"', 1)[1].split('</section>', 1)[0]
                    for item in items:
                        self.assertIn(f'value="{item.selection_key}"', block)
                        self.assertEqual(html.count(f'value="{item.selection_key}"'), 1)
                        if item.is_image:
                            self.assertIn(f'src="{item.file.url}"', block)
                        else:
                            self.assertNotIn(f'src="{item.file.url}"', block)
                self.assertContains(response, 'name="attachments-delete_attachments"', count=6)

    def test_failed_edit_keeps_attachment_deletion_checked(self):
        self.login_staff()
        item = self.upload(self.claim)
        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[self.claim.pk]),
                                    {"attachments-delete_attachments": [item.selection_key]})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'value="{item.selection_key}" aria-label="حذف پیوست {item.title}" checked')
        self.assertTrue(type(item).objects.filter(pk=item.pk).exists())

    def test_fresh_create_and_detail_page_keep_their_distinct_attachment_controls(self):
        self.login_staff()
        response = self.client.get(reverse("claims_dashboard:claim_create_page"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-saved-attachments=', count=5)
        self.assertNotContains(response, 'name="attachments-delete_attachments"')
        self.upload(self.claim)
        detail = self.client.get(reverse("claims_dashboard:claim_page", args=[self.claim.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, 'name="attachments-delete_attachments"')

    def authoring_payload(self, number='888200160'):
        return {
            "partners-TOTAL_FORMS": "1", "partner-0-link-member_mode": "existing",
            "partner-0-link-existing_member": str(self.member.pk), "partner-0-share-share": "1",
            "claim-file_number": number, "claim-primary_evidence_type": "unknown",
            "claim-status": "incomplete", "claim-expected_total_price": "1140000",
            **{f"{prefix}-{name}": value for prefix in ("payments", "poa", "deed")
               for name, value in (("TOTAL_FORMS", "0"), ("INITIAL_FORMS", "0"),
                                   ("MIN_NUM_FORMS", "0"), ("MAX_NUM_FORMS", "1000"))},
        }

    def test_failed_create_retains_files_without_saving_other_data_then_saves_once(self):
        self.login_staff()
        url = reverse("claims_dashboard:claim_create_page")
        for action in ("partial", "complete"):
            with self.subTest(action=action):
                payload = self.authoring_payload("")
                payload.update(action=action, **{"claim-attachments": [
                    SimpleUploadedFile("one.pdf", b"first"), SimpleUploadedFile("two.pdf", b"second")]})
                response = self.client.post(url, payload)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(OwnershipClaim.objects.count(), 1)
                self.assertEqual(ClaimAttachment.objects.count(), 0)
                self.assertEqual(len(response.context["pending_uploads"]), 2)
                token = response.context["upload_batch"]
                pending_url = response.context["pending_uploads"][0]["url"]
                preview = self.client.get(pending_url)
                self.assertEqual(preview.status_code, 200)
                preview.close()
                # Repeated validation failures retain the same files, not new duplicates.
                payload = self.authoring_payload("")
                payload.update(upload_batch=token, action=action)
                again = self.client.post(url, payload)
                self.assertEqual(len(again.context["pending_uploads"]), 2)
                payload = self.authoring_payload(("900001" if action == "partial" else "900002"))
                payload.update(upload_batch=token, action=action)
                saved = self.client.post(url, payload)
                self.assertEqual(saved.status_code, 302)
                claim = OwnershipClaim.objects.get(file_number=("900001" if action == "partial" else "900002"))
                self.assertEqual(claim.attachments.count(), 2)
                self.assertEqual(set(claim.attachments.values_list("original_filename", flat=True)), {"one.pdf", "two.pdf"})
                self.assertEqual(self.client.get(pending_url).status_code, 404)
                claim.delete()

    def test_invalid_edit_retained_file_removal_and_partial_save_keep_claim_status(self):
        self.login_staff()
        self.claim.status = "confirmed"
        self.claim.save()
        url = reverse("claims_dashboard:claim_edit_page", args=[self.claim.pk])
        payload = self.authoring_payload("")
        payload["claim-attachments"] = [SimpleUploadedFile("remove.pdf", b"remove"), SimpleUploadedFile("keep.pdf", b"keep")]
        response = self.client.post(url, payload)
        self.assertEqual(response.status_code, 200)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.file_number, 872313079)
        retained = response.context["pending_uploads"]
        payload = self.authoring_payload('872313079')
        payload.update(upload_batch=response.context["upload_batch"], action="partial",
                       remove_pending_uploads=[retained[0]["id"]], **{"claim-status": "confirmed"})
        saved = self.client.post(url, payload)
        self.assertRedirects(saved, url)
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, "confirmed")
        self.assertEqual(self.claim.attachments.get().original_filename, "keep.pdf")

    def test_pending_preview_is_private_to_originating_session(self):
        self.login_staff()
        response = self.client.post(reverse("claims_dashboard:claim_create_page"),
                                    {**self.authoring_payload(""), "claim-attachments": SimpleUploadedFile("scan.png", b"scan")})
        url = response.context["pending_uploads"][0]["url"]
        from django.test import Client
        other = Client()
        self.assertEqual(other.get(url).status_code, 302)
        other.force_login(get_user_model().objects.get(username="attachment-staff"))
        self.assertEqual(other.get(url).status_code, 404)

    def test_attachment_notes_removed_and_related_to_labels_populated(self):
        for model in ATTACHMENT_MODELS:
            self.assertNotIn("notes", {field.name for field in model._meta.fields})
        self.upload(self.member)
        self.upload(self.claim)
        detail = serialize_claim_detail(self.claim)
        self.assertEqual(detail["attachments"][0]["source_label"], '872313079')
        self.assertEqual(detail["members"][0]["identity_images"][0]["source_label"], self.member.full_name)

    def test_retention_covers_every_upload_field_and_separates_form_scopes(self):
        from django.test import RequestFactory
        from types import SimpleNamespace
        from .pending_uploads import PendingUploads
        fields = ["claim-attachments", "claim-union_card_image", "partner-0-member-photo",
                  "partner-0-member-attachments", "partner-1-link-existing_member_attachments",
                  "poa-0-attachments", "payments-0-attachments", "deed-0-attachments", "deed-0-rod-0-attachments"]
        factory = RequestFactory()
        request = factory.post("/", {field: SimpleUploadedFile("file.png", b"file") for field in fields})
        request.user, request.session = SimpleNamespace(pk=1), {}
        pending = PendingUploads(request, "create:new")
        pending.retain()
        self.assertEqual({item["field"] for item in pending.batch["files"]}, set(fields))
        retry = factory.post("/", {"upload_batch": pending.token})
        retry.user, retry.session = request.user, request.session
        restored = PendingUploads(retry, "create:new")
        self.assertEqual(set(restored.files), set(fields))
        self.assertEqual(restored.files["deed-0-rod-0-attachments"].read(), b"file")
        restored.close()
        wrong_scope = PendingUploads(retry, "edit:1")
        self.assertEqual(len(wrong_scope.files), 0)
        wrong_scope.close()
        pending.clear()

    def test_all_six_categories_store_metadata_and_owner_coded_paths(self):
        poa = PowerOfAttorney.objects.create(claim=self.claim, sequence=1, poa_number="P", principal_name="A")
        deed = NotarialTransferDeed.objects.create(claim=self.claim, deed_number="D", transferor_name="A", transferee_name="B")
        registered = RegisteredOwnershipDeed.objects.create(notarial_transfer_deed=deed, ownership_booklet_number="R", registered_owner_name="B")
        payment = Payment.objects.create(claim=self.claim, amount=100)
        owners = [self.member, self.claim, poa, deed, registered, payment]
        files = [self.upload(owner) for owner in owners]
        self.assertEqual({type(item) for item in files}, set(ATTACHMENT_MODELS))
        for owner, item in zip(owners, files):
            self.assertEqual(item.original_filename, "scan.png")
            self.assertEqual(len(item.sha256), 64)
            self.assertTrue(item.is_image)
            self.assertTrue(Path(item.file.path).exists())
            self.assertTrue(Path(item.file.name).name.startswith(str(owner.pk) + "_"))
        self.assertEqual(len({str(Path(item.file.name).parent) for item in files}), 6)
        detail = serialize_claim_detail(self.claim)
        self.assertEqual(len(detail["document_sections"][0]["attachments"]), 1)
        self.assertEqual(len(detail["document_sections"][1]["attachments"]), 2)
        self.assertEqual(len(detail["payment_attachments"]), 1)

    def test_pending_deletion_is_scoped_and_distinguishes_identical_primary_keys(self):
        first = self.upload(self.claim)
        second = self.upload(self.member)
        self.assertNotEqual(first.selection_key, second.selection_key)
        form = AttachmentDeletionForm(data={"delete_attachments": [first.selection_key, second.selection_key]}, attachment_queryset=claim_attachment_queryset(self.claim))
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(len(form.cleaned_data["delete_attachments"]), 2)
        other = OwnershipClaim.objects.create(file_number=846436640)
        unrelated = self.upload(other)
        form = AttachmentDeletionForm(data={"delete_attachments": [unrelated.selection_key]}, attachment_queryset=claim_attachment_queryset(self.claim))
        self.assertFalse(form.is_valid())

    def test_cascade_removes_files_after_commit_but_keeps_person_documents(self):
        payment = Payment.objects.create(claim=self.claim, amount=10)
        receipt = self.upload(payment)
        identity = self.upload(self.member)
        receipt_path, identity_path = Path(receipt.file.path), Path(identity.file.path)
        with self.captureOnCommitCallbacks(execute=True):
            self.claim.delete()
            self.assertTrue(receipt_path.exists())
        self.assertFalse(receipt_path.exists())
        self.assertTrue(identity_path.exists())

    def test_rollback_keeps_attachment_row_and_file(self):
        attachment = self.upload(self.claim)
        pk, path = attachment.pk, Path(attachment.file.path)
        with self.captureOnCommitCallbacks(execute=True):
            try:
                with transaction.atomic():
                    attachment.delete()
                    raise ValueError("rollback")
            except ValueError:
                pass
        self.assertTrue(ClaimAttachment.objects.filter(pk=pk).exists())
        self.assertTrue(path.exists())

    def test_replacement_removes_old_file_after_commit(self):
        attachment = self.upload(self.claim)
        old_path = Path(attachment.file.path)
        with self.captureOnCommitCallbacks(execute=True):
            attachment.file = SimpleUploadedFile("replacement.pdf", b"replacement")
            attachment.save()
        self.assertFalse(old_path.exists())
        self.assertTrue(Path(attachment.file.path).exists())
        self.assertFalse(attachment.is_image)
        self.assertEqual(attachment.original_filename, "replacement.pdf")
