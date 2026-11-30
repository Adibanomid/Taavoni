import base64
import shutil
import tempfile
from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ownership_claims.models import (
    Account,
    ClaimAttachment,
    ATTACHMENT_MODELS,
    attachments_manager,
    ClaimMembership,
    LandAllocationReference,
    Member,
    MemberIdentityImage,
    MemberIdentityImage,
    MemberPhone,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    NotarialTransferDeed,
)

from .authoring_services import normalize_blank_model_dates

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)


def partner_fields(index, *, mode="new", first_name="", last_name="", share="", existing=None, phones=(), **extra):
    """POST fields for one "شخص شریک" entry of the create page."""
    prefix = f"partner-{index}"
    fields = {
        f"{prefix}-link-member_mode": mode,
        f"{prefix}-share-share": share,
        f"{prefix}-phones-TOTAL_FORMS": str(len(phones)),
        f"{prefix}-phones-INITIAL_FORMS": "0",
        f"{prefix}-phones-MIN_NUM_FORMS": "0",
        f"{prefix}-phones-MAX_NUM_FORMS": "1000",
    }
    if mode == "existing":
        fields[f"{prefix}-link-existing_member"] = str(existing.pk) if existing else ""
    else:
        fields[f"{prefix}-member-first_name"] = first_name
        fields[f"{prefix}-member-last_name"] = last_name
        for phone_index, phone in enumerate(phones):
            fields[f"{prefix}-phones-{phone_index}-phone_number"] = phone
            fields[f"{prefix}-phones-{phone_index}-phone_type"] = MemberPhone.PhoneType.MOBILE
    for key, value in extra.items():
        fields[f"{prefix}-{key}"] = value
    return fields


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
            "partners-TOTAL_FORMS": "1",
            **partner_fields(
                0,
                first_name="احمد",
                last_name="بهمن‌پور",
                share="1",
                phones=["۰۹۱۲-۰۰۰-۰۰۰۰"],
                **{
                    "member-father_name": "علی",
                    "member-birth_date": "1360/02/10",
                    "member-national_id": "۰۰۱۲۳۴۵۶۷۸",
                    "member-birth_certificate_number": "۱۲۳",
                    "member-address": "تهران",
                },
            ),
            "claim-file_number": '100',
            "claim-land_allocation_reference": str(self.reference.pk),
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            "claim-allocated_area_sqm": "۲۵۰",
            "claim-status": OwnershipClaimStatus.UNCONFIRMED,
            "claim-expected_total_price": "۱,۱۴۰,۰۰۰",
            "claim-is_primary_member": "True",
            "claim-is_ministry_list_member": "False",
            "claim-notes": "پرونده آزمایشی",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "0",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-paid_at": "1403/05/12",
            "payments-0-amount": "۴۰۰,۰۰۰",
            "payments-0-destination_account": str(self.account.pk),
            "payments-0-receipt_number": "R-100",
            "payments-0-notes": "قسط اول",
            "poa-TOTAL_FORMS": "1",
            "poa-INITIAL_FORMS": "0",
            "poa-MIN_NUM_FORMS": "0",
            "poa-MAX_NUM_FORMS": "1000",
            "poa-0-sequence": "1",
            "poa-0-principal_name": "شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            "poa-0-attorney_name": "احمد بهمن‌پور",
            "poa-0-poa_number": "POA-100",
            "deed-TOTAL_FORMS": "0",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
        }
        payload.update(overrides)
        return payload

    def test_claim_create_page_uses_velzon_wizard_workflow(self):
        response = self.client.get(reverse("claims_dashboard:claim_create_page"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "stage-people-tab")
        self.assertContains(response, "stage-case-tab")
        self.assertContains(response, "stage-poa-tab")
        self.assertContains(response, "stage-deeds-tab")
        self.assertContains(response, "stage-payments-tab")
        self.assertContains(response, "data-next-tab=\"stage-case-tab\"")
        # Claim-level flags are plain radio inputs on the claim stage; the
        # people stage no longer carries any of them.
        self.assertContains(response, 'name="claim-is_primary_member"')
        self.assertContains(response, 'name="claim-is_ministry_list_member"')
        self.assertNotContains(response, "claim-is_free_buyer")
        self.assertNotContains(response, "claim-entitlement_units")
        self.assertContains(response, 'type="radio" name="claim-is_primary_member"')
        self.assertNotContains(response, "authoring-member-flags")
        self.assertNotContains(response, "has_union_card")
        self.assertNotContains(response, "based_on_match_status")
        self.assertNotContains(response, "based_on_transfer_deed")
        self.assertNotContains(response, 'name="partner-0-member-is_primary_member"')
        # Person photo input, share box inside the mode row, one-line address.
        self.assertContains(response, 'name="partner-0-member-photo"')
        self.assertContains(response, "authoring-partner-mode-row")
        self.assertContains(response, 'name="partner-0-member-address"')
        self.assertContains(response, 'rows="1"')
        self.assertContains(response, "ثبت شخص جدید")
        self.assertContains(response, "انتخاب شخص موجود")
        # Every person is a "شخص شریک" entry: the first one is rendered and has
        # no remove button; further entries come from the template.
        self.assertContains(response, "data-partner-list")
        self.assertContains(response, 'id="partner-empty-entry"')
        self.assertContains(response, 'name="partner-0-link-member_mode"')
        self.assertContains(response, 'name="partner-0-member-first_name"')
        self.assertContains(response, 'name="partner-0-share-share"')
        self.assertContains(response, 'name="partner-__partner__-link-member_mode"')
        self.assertContains(response, "شخص شریک")
        self.assertContains(response, "افزودن شخص شریک")
        self.assertNotContains(response, 'name="partner-0-DELETE"')
        self.assertContains(response, 'name="partner-__partner__-DELETE"')
        self.assertNotContains(response, 'data-formset="memberships"')
        self.assertNotContains(response, 'name="member-link-member_mode"')
        # POAs and registered deeds start empty on the create page.
        self.assertContains(response, 'name="poa-TOTAL_FORMS" value="0"')
        self.assertContains(response, 'name="deed-TOTAL_FORMS" value="0"')
        self.assertContains(response, 'data-formset="poa"')
        self.assertContains(response, 'data-poa-chain')
        self.assertContains(response, "data-ntd-list")
        self.assertContains(response, 'id="deed-empty-form"')
        # the empty بنچاق template carries its own nested registered-deed template
        self.assertContains(response, 'id="deed-__ntd__-rod-empty-form"')
        self.assertNotContains(response, "پلاک ثبتی")
        self.assertContains(response, "نام درج شده در سند")
        self.assertContains(response, "شماره بنچاق")
        self.assertContains(response, "منشاء تفویض وکالت")
        self.assertContains(response, "مستند اصلی عضویت")
        for removed in ("تعداد سهم/امتیاز", "خریدار آزاد", "دفترخانه سند مبنا", "شناسه ثبتی", "نام مالک در سند"):
            self.assertNotContains(response, removed)
        self.assertContains(response, "ذخیره این بخش")
        self.assertContains(response, "ثبت نهایی عضویت")
        # file_number now lives in the first (people) stage, not a separate box.
        self.assertContains(response, 'name="claim-file_number"')
        # Status is a fixed hidden input on the create page (always "incomplete"
        # until a save action promotes it server-side), not a user-editable
        # select -- so Django's normal auto-generated widget id must be absent.
        self.assertContains(response, 'name="claim-status" value="incomplete"')
        self.assertNotContains(response, "id_claim-status")

    def test_create_page_marks_no_for_membership_flags_by_default(self):
        response = self.client.get(reverse("claims_dashboard:claim_create_page"))
        form = response.context["bundle"].claim_form
        self.assertIs(form["is_primary_member"].value(), False)
        self.assertIs(form["is_ministry_list_member"].value(), False)
        content = response.content.decode("utf-8")
        for name in ("is_primary_member", "is_ministry_list_member"):
            checked = [line for line in content.splitlines() if f'name="claim-{name}"' in line and "checked" in line]
            self.assertEqual(len(checked), 1)
            self.assertIn('value="False"', checked[0])

    def test_blank_default_payment_row_is_ignored_on_create_and_edit(self):
        payload = self.claim_payload(
            **{
                "claim-status": OwnershipClaimStatus.INCOMPLETE,
                "action": "partial",
                "payments-TOTAL_FORMS": "1",
                "payments-0-paid_at": "",
                "payments-0-amount": " ",
                "payments-0-destination_account": "",
                "payments-0-receipt_number": "",
                "payments-0-notes": "",
            }
        )
        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)
        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(claim.payments.count(), 0)

    def test_poa_attorney_is_required(self):
        payload = self.claim_payload(**{"poa-0-attorney_name": "  "})
        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(OwnershipClaim.objects.filter(file_number=100).exists())
        self.assertIn("attorney_name", response.context["bundle"].poa_formset.errors[0])

    def test_create_page_partial_save_keeps_claim_incomplete_and_redirects_to_draft(self):
        payload = self.claim_payload(**{"claim-status": OwnershipClaimStatus.INCOMPLETE, "action": "partial"})

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertEqual(claim.status, OwnershipClaimStatus.INCOMPLETE)
        self.assertRedirects(
            response,
            f"{reverse('claims_dashboard:claim_create_page')}?draft={claim.pk}",
        )

    def test_create_page_complete_save_promotes_incomplete_claim_to_unconfirmed(self):
        payload = self.claim_payload(**{"claim-status": OwnershipClaimStatus.INCOMPLETE, "action": "complete"})

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertEqual(claim.status, OwnershipClaimStatus.UNCONFIRMED)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))

    def test_create_page_can_resume_an_incomplete_draft_and_finish_it(self):
        first_payload = self.claim_payload(**{"claim-status": OwnershipClaimStatus.INCOMPLETE, "action": "partial"})
        self.client.post(reverse("claims_dashboard:claim_create_page"), first_payload)
        draft = OwnershipClaim.objects.get(file_number=100)
        self.assertEqual(draft.status, OwnershipClaimStatus.INCOMPLETE)

        resume = self.client.get(f"{reverse('claims_dashboard:claim_create_page')}?draft={draft.pk}")
        self.assertEqual(resume.status_code, 200)
        self.assertContains(resume, "احمد")

        # A real resumed page renders hidden "id" fields for every already-saved
        # sub-object (phone/payment/poa row), so the second submission must carry
        # those ids too -- otherwise the formsets would try to create brand new
        # rows on top of the ones the partial save already wrote, tripping the
        # per-claim uniqueness constraints. Mirror that here instead of a bare
        # from-scratch payload.
        draft_member = draft.claim_memberships.get().member
        existing_phone = draft_member.phones.get()
        # The person created inside the draft comes back as an editable
        # entry bound to that same person, not as a new one.
        self.assertContains(resume, f'name="partner-0-owned_member" value="{draft_member.pk}"')
        existing_payment = draft.payments.get()
        existing_poa = draft.powers_of_attorney.get()

        second_payload = self.claim_payload(
            **{
                "draft_pk": str(draft.pk),
                "claim-status": OwnershipClaimStatus.INCOMPLETE,
                "action": "complete",
                "claim-notes": "ادامه یافته از پیش‌نویس",
                "partner-0-owned_member": str(draft_member.pk),
                "partner-0-phones-INITIAL_FORMS": "1",
                "partner-0-phones-0-id": str(existing_phone.pk),
                "payments-INITIAL_FORMS": "1",
                "payments-0-id": str(existing_payment.pk),
                "poa-INITIAL_FORMS": "1",
                "poa-0-id": str(existing_poa.pk),
            }
        )
        response = self.client.post(reverse("claims_dashboard:claim_create_page"), second_payload)

        self.assertEqual(OwnershipClaim.objects.filter(file_number=100).count(), 1)
        self.assertEqual(Member.objects.count(), 1)
        self.assertEqual(MemberPhone.objects.count(), 1)
        draft.refresh_from_db()
        self.assertEqual(draft.status, OwnershipClaimStatus.UNCONFIRMED)
        self.assertEqual(draft.notes, "ادامه یافته از پیش‌نویس")
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[draft.pk]))

    def test_poa_first_row_principal_is_forced_to_the_union_name(self):
        payload = self.claim_payload(**{"poa-0-principal_name": "یک نام دستکاری‌شده"})

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        poa = claim.powers_of_attorney.get()
        self.assertEqual(poa.principal_name, "شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران")

    def test_poa_chain_rejects_non_increasing_dates(self):
        payload = self.claim_payload(
            **{
                "poa-TOTAL_FORMS": "2",
                "poa-0-date": "1401/01/01",
                "poa-1-sequence": "2",
                "poa-1-principal_name": "احمد بهمن‌پور",
                "poa-1-attorney_name": "شخص دیگر",
                "poa-1-poa_number": "POA-200",
                "poa-1-date": "1400/01/01",
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تاریخ این وکالتنامه باید جدیدتر از وکالتنامهٔ قبلی در زنجیره باشد.")
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    def test_share_total_must_equal_exactly_one(self):
        member = Member.objects.create(membership_number="M-CO", first_name="دیگر", last_name="شریک")
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, mode="existing", existing=member, share="0.2"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مجموع سهم تمام اشخاص این عضویت باید دقیقاً برابر ۱ باشد.")
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    @staticmethod
    def deed_payload(**overrides):
        payload = {
            "deed-TOTAL_FORMS": "2",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
            "deed-0-transferor_name": "شرکت تعاونی",
            "deed-0-transferee_name": "احمد بهمن‌پور",
            "deed-0-deed_number": "49525",
            "deed-0-deed_serial": "S-1",
            "deed-0-date": "1380/05/01",
            "deed-0-rod-TOTAL_FORMS": "2",
            "deed-0-rod-INITIAL_FORMS": "0",
            "deed-0-rod-MIN_NUM_FORMS": "0",
            "deed-0-rod-MAX_NUM_FORMS": "1000",
            "deed-0-rod-0-ownership_booklet_number": "BOOK-1",
            "deed-0-rod-0-registered_owner_name": "احمد بهمن‌پور",
            "deed-0-rod-1-ownership_booklet_number": "BOOK-2",
            "deed-0-rod-1-registered_owner_name": "علی رضایی",
            "deed-0-rod-1-based_on_notary_office_number": "95",
            "deed-1-transferor_name": "احمد بهمن‌پور",
            "deed-1-transferee_name": "علی رضایی",
            "deed-1-deed_number": "49600",
            "deed-1-rod-TOTAL_FORMS": "0",
            "deed-1-rod-INITIAL_FORMS": "0",
            "deed-1-rod-MIN_NUM_FORMS": "0",
            "deed-1-rod-MAX_NUM_FORMS": "1000",
        }
        payload.update(overrides)
        return payload

    def test_claim_saves_several_notarial_deeds_each_with_its_registered_deeds(self):
        payload = self.claim_payload(**self.deed_payload())

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        first, second = claim.notarial_transfer_deeds.order_by("pk")
        self.assertEqual((first.deed_number, second.deed_number), ("49525", "49600"))
        self.assertEqual(first.date, date(2001, 7, 23))
        registered = list(first.registered_ownership_deeds.order_by("pk"))
        self.assertEqual([deed.ownership_booklet_number for deed in registered], ["BOOK-1", "BOOK-2"])
        # the plate is optional, and based_on_deed_number comes from the parent بنچاق
        self.assertEqual({deed.based_on_deed_number for deed in registered}, {"49525"})
        self.assertEqual(second.registered_ownership_deeds.count(), 0)

    def test_registered_deed_requires_booklet_number_and_name_in_document(self):
        payload = self.claim_payload(**self.deed_payload(**{
            "deed-0-rod-0-ownership_booklet_number": "",
            "deed-0-rod-1-registered_owner_name": "",
        }))

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(NotarialTransferDeed.objects.count(), 0)
        self.assertContains(response, "این فیلد لازم است.", count=2)

    def test_registered_deed_without_its_notarial_deed_fields_is_rejected(self):
        payload = self.claim_payload(**{
            "deed-TOTAL_FORMS": "1",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
            "deed-0-rod-TOTAL_FORMS": "1",
            "deed-0-rod-INITIAL_FORMS": "0",
            "deed-0-rod-MIN_NUM_FORMS": "0",
            "deed-0-rod-MAX_NUM_FORMS": "1000",
            "deed-0-rod-0-ownership_booklet_number": "B",
            "deed-0-rod-0-registered_owner_name": "x",
        })

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        # the registered deed alone made the بنچاق row "changed", so its own required fields apply
        self.assertEqual(response.status_code, 200)
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    def test_edit_updates_deletes_and_adds_nested_deeds_and_cleans_attachments(self):
        member = Member.objects.create(membership_number="M-NTD", first_name="علی", last_name="رضایی")
        claim = OwnershipClaim.objects.create(file_number=881981556, status=OwnershipClaimStatus.UNCONFIRMED)
        ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))
        keep = NotarialTransferDeed.objects.create(claim=claim, transferor_name="a", transferee_name="b", deed_number="1")
        drop = NotarialTransferDeed.objects.create(claim=claim, transferor_name="b", transferee_name="c", deed_number="2")
        registered = RegisteredOwnershipDeed.objects.create(
            notarial_transfer_deed=keep, ownership_booklet_number="OLD", registered_owner_name="x"
        )
        dropped_registered = RegisteredOwnershipDeed.objects.create(
            notarial_transfer_deed=drop, ownership_booklet_number="GONE", registered_owner_name="y"
        )
        for target in (drop, dropped_registered, registered):
            attachments_manager(target).create(
                file="evidence/test/file.jpg",
            )
        payload = {
            "partners-TOTAL_FORMS": "1",
            **partner_fields(
                0, first_name="علی", last_name="رضایی", share="1", owned_member=str(member.pk),
                **{"member-membership_number": "M-NTD"},
            ),
            "claim-file_number": '881981556',
            "claim-primary_evidence_type": claim.primary_evidence_type,
            "claim-status": claim.status,
            "payments-TOTAL_FORMS": "0",
            "payments-INITIAL_FORMS": "0",
            "poa-TOTAL_FORMS": "0",
            "poa-INITIAL_FORMS": "0",
            "deed-TOTAL_FORMS": "3",
            "deed-INITIAL_FORMS": "2",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
            "deed-0-id": str(keep.pk),
            "deed-0-transferor_name": "a",
            "deed-0-transferee_name": "b",
            "deed-0-deed_number": "1-FIXED",
            "deed-0-rod-TOTAL_FORMS": "2",
            "deed-0-rod-INITIAL_FORMS": "1",
            "deed-0-rod-MIN_NUM_FORMS": "0",
            "deed-0-rod-MAX_NUM_FORMS": "1000",
            "deed-0-rod-0-id": str(registered.pk),
            "deed-0-rod-0-ownership_booklet_number": "NEW",
            "deed-0-rod-0-registered_owner_name": "x",
            "deed-0-rod-1-ownership_booklet_number": "ADDED",
            "deed-0-rod-1-registered_owner_name": "z",
            "deed-1-id": str(drop.pk),
            "deed-1-transferor_name": "b",
            "deed-1-transferee_name": "c",
            "deed-1-deed_number": "2",
            "deed-1-DELETE": "on",
            "deed-1-rod-TOTAL_FORMS": "1",
            "deed-1-rod-INITIAL_FORMS": "1",
            "deed-1-rod-MIN_NUM_FORMS": "0",
            "deed-1-rod-MAX_NUM_FORMS": "1000",
            "deed-1-rod-0-id": str(dropped_registered.pk),
            "deed-1-rod-0-ownership_booklet_number": "GONE",
            "deed-1-rod-0-registered_owner_name": "y",
            "deed-2-transferor_name": "c",
            "deed-2-transferee_name": "d",
            "deed-2-deed_number": "3",
            "deed-2-rod-TOTAL_FORMS": "0",
            "deed-2-rod-INITIAL_FORMS": "0",
            "deed-2-rod-MIN_NUM_FORMS": "0",
            "deed-2-rod-MAX_NUM_FORMS": "1000",
        }

        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]), payload)

        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(
            sorted(claim.notarial_transfer_deeds.values_list("deed_number", flat=True)), ["1-FIXED", "3"]
        )
        self.assertFalse(RegisteredOwnershipDeed.objects.filter(pk=dropped_registered.pk).exists())
        registered.refresh_from_db()
        self.assertEqual(registered.ownership_booklet_number, "NEW")
        self.assertEqual(registered.based_on_deed_number, "1-FIXED")
        keep.refresh_from_db()
        self.assertEqual(
            sorted(keep.registered_ownership_deeds.values_list("ownership_booklet_number", flat=True)), ["ADDED", "NEW"]
        )
        # attachments of the removed بنچاق and its registered deed are gone; the kept deed's stays
        self.assertEqual(sum(model.objects.count() for model in ATTACHMENT_MODELS), 1)
        self.assertEqual(registered.attachments.count(), 1)

    def test_edit_page_renders_existing_deeds_with_nested_rows(self):
        member = Member.objects.create(membership_number="M-RENDER", first_name="علی", last_name="رضایی")
        claim = OwnershipClaim.objects.create(file_number=807765620, status=OwnershipClaimStatus.UNCONFIRMED)
        ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))
        deed = NotarialTransferDeed.objects.create(claim=claim, transferor_name="a", transferee_name="b", deed_number="77")
        RegisteredOwnershipDeed.objects.create(notarial_transfer_deed=deed, ownership_booklet_number="BK", registered_owner_name="x")

        response = self.client.get(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]))

        self.assertContains(response, 'name="deed-TOTAL_FORMS" value="1"')
        self.assertContains(response, 'name="deed-0-rod-TOTAL_FORMS" value="1"')
        self.assertContains(response, 'name="deed-0-rod-0-ownership_booklet_number"')
        self.assertContains(response, 'data-formset="deed-0-rod"')

    def test_service_boundary_normalizes_blank_model_dates(self):
        member = Member(membership_number="M-DATE-GUARD", first_name="تست", last_name="تاریخ")
        member.birth_date = ""

        normalize_blank_model_dates(member)

        self.assertIsNone(member.birth_date)

    def test_create_claim_saves_complete_aggregate_and_attachment_targets(self):
        payload = self.claim_payload()
        payload.update(
            {
                "partner-0-member-attachments": SimpleUploadedFile("identity.jpg", b"identity-image", content_type="image/jpeg"),
                "partner-0-member-photo": SimpleUploadedFile("photo.png", TINY_PNG, content_type="image/png"),
                "claim-union_card_image": SimpleUploadedFile("card.png", TINY_PNG, content_type="image/png"),
                "claim-attachments": SimpleUploadedFile("claim.pdf", b"claim-pdf", content_type="application/pdf"),
                "payments-0-attachments": SimpleUploadedFile("receipt.jpg", b"receipt-image", content_type="image/jpeg"),
                "poa-0-attachments": SimpleUploadedFile("poa.jpg", b"poa-image", content_type="image/jpeg"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.prefetch_related("members").get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        member = claim.members.get()
        self.assertEqual(member.national_id, "0012345678")
        # The hidden internal identifier is generated from the file number.
        self.assertEqual(member.membership_number, '100')
        membership = claim.claim_memberships.get()
        self.assertEqual(membership.share, Decimal("1"))
        self.assertEqual(member.phones.get().phone_number, "09120000000")
        self.assertEqual(claim.allocated_area_sqm, Decimal("250"))
        self.assertEqual(claim.expected_total_price, Decimal("1140000"))
        payment = claim.payments.get()
        self.assertEqual(payment.paid_at, date(2024, 8, 2))
        self.assertEqual(payment.amount, Decimal("400000"))
        self.assertTrue(claim.has_union_card)
        self.assertTrue(claim.is_primary_member)
        self.assertFalse(claim.is_ministry_list_member)
        # The photo and identity documents belong to the person, not the claim.
        self.assertTrue(member.photo)
        identity_image = member.identity_images.get()
        self.assertEqual(identity_image.original_filename, "identity.jpg")
        poa = claim.powers_of_attorney.get()
        self.assertEqual(poa.poa_number, "POA-100")

        self.assertEqual(claim.attachments.count(), 1)
        self.assertEqual(claim.payments.get().attachments.count(), 1)
        self.assertEqual(poa.attachments.count(), 1)
        self.assertTrue(all(len(item.sha256) == 64 for model in ATTACHMENT_MODELS for item in model.objects.all()))

    def test_create_claim_can_select_existing_member_without_duplicate(self):
        member = Member.objects.create(
            membership_number="M-EXISTING",
            first_name="مریم",
            last_name="احمدی",
            national_id="0012345679",
        )
        payload = self.claim_payload(
            **{
                "claim-file_number": '822099909',
                "payments-TOTAL_FORMS": "0",
                "poa-TOTAL_FORMS": "0",
            }
        )
        for key in list(payload):
            if key.startswith("partner-0-") or key.startswith("payments-0-") or key.startswith("poa-0-"):
                payload.pop(key)
        payload.update(partner_fields(0, mode="existing", existing=member, share="1"))

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=822099909)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(list(claim.members.all()), [member])
        self.assertEqual(Member.objects.count(), 1)

    def test_minimal_browser_payload_normalizes_blank_optional_dates(self):
        payload = {
            "partners-TOTAL_FORMS": "1",
            "partner-0-link-member_mode": "new",
            "partner-0-member-first_name": "آزمون",
            "partner-0-member-last_name": "حداقلی",
            "partner-0-member-father_name": "",
            "partner-0-member-birth_date": "",
            "partner-0-member-national_id": "",
            "partner-0-member-birth_certificate_number": "",
            "partner-0-member-address": "",
            "partner-0-phones-TOTAL_FORMS": "1",
            "partner-0-phones-INITIAL_FORMS": "0",
            "partner-0-phones-MIN_NUM_FORMS": "0",
            "partner-0-phones-MAX_NUM_FORMS": "1000",
            "partner-0-phones-0-id": "",
            "partner-0-phones-0-phone_number": "",
            "partner-0-phones-0-phone_type": MemberPhone.PhoneType.MOBILE,
            "partner-0-share-share": "1",
            "claim-file_number": '872358405',
            "claim-land_allocation_reference": "",
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNKNOWN,
            "claim-allocated_area_sqm": "",
            "claim-status": OwnershipClaimStatus.INCOMPLETE,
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
            "payments-0-notes": "",
            "poa-TOTAL_FORMS": "0",
            "poa-INITIAL_FORMS": "0",
            "poa-MIN_NUM_FORMS": "0",
            "poa-MAX_NUM_FORMS": "1000",
            "deed-TOTAL_FORMS": "0",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
        }

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.prefetch_related("members").get(file_number=872358405)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        member = claim.members.get()
        self.assertIsNone(member.birth_date)
        self.assertFalse(claim.payments.exists())

    def test_invalid_required_member_and_document_fields_prevent_all_writes(self):
        payload = self.claim_payload(
            **{
                "partner-0-member-first_name": "",
                "poa-0-principal_name": "",
                "poa-0-poa_number": "",
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "این فیلد لازم است.", count=3)
        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)

    def test_late_save_failure_rolls_back_member_claim_payment_and_document(self):
        with patch("claims_dashboard.authoring_services._save_deeds", side_effect=RuntimeError("late failure")):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse("claims_dashboard:claim_create_page"), self.claim_payload())

        self.assertEqual(Member.objects.count(), 0)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(PowerOfAttorney.objects.count(), 0)

    def test_several_new_partners_are_created_with_their_own_phones_and_ids(self):
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "3",
                "partner-0-share-share": "0.5",
                **partner_fields(1, first_name="الهام", last_name="مفتح", share="0.25", phones=["09121112233"]),
                **partner_fields(2, first_name="رضا", last_name="کریمی", share="0.25"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        memberships = list(claim.claim_memberships.select_related("member").order_by("pk"))
        self.assertEqual(
            [(m.member.first_name, m.share) for m in memberships],
            [("احمد", Decimal("0.5")), ("الهام", Decimal("0.25")), ("رضا", Decimal("0.25"))],
        )
        self.assertEqual(
            [m.member.membership_number for m in memberships],
            ['100', "100-2", "100-3"],
        )
        self.assertEqual(memberships[0].member.phones.get().phone_number, "09120000000")
        self.assertEqual(memberships[1].member.phones.get().phone_number, "09121112233")
        self.assertFalse(memberships[2].member.phones.exists())

    def test_partners_can_mix_new_and_existing_people(self):
        existing = Member.objects.create(membership_number="M-OLD", first_name="مریم", last_name="احمدی")
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.6",
                **partner_fields(
                    1,
                    mode="existing",
                    existing=existing,
                    share="0.4",
                    **{"link-existing_member_attachments": SimpleUploadedFile("id.jpg", b"id", content_type="image/jpeg")},
                ),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(Member.objects.count(), 2)
        self.assertEqual(claim.claim_memberships.get(member=existing).share, Decimal("0.4"))
        self.assertEqual(sum(model.objects.count() for model in ATTACHMENT_MODELS if model is not MemberIdentityImage), 0)
        self.assertEqual(existing.identity_images.get().original_filename, "id.jpg")

    def test_first_partner_can_also_be_an_existing_person(self):
        existing = Member.objects.create(membership_number="M-FIRST", first_name="مریم", last_name="احمدی")
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-1-share-share": "0.5",
                **partner_fields(1, first_name="الهام", last_name="مفتح", share="0.5"),
            }
        )
        for key in list(payload):
            if key.startswith("partner-0-"):
                payload.pop(key)
        payload.update(partner_fields(0, mode="existing", existing=existing, share="0.5"))

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(
            list(claim.claim_memberships.order_by("pk").values_list("member__first_name", flat=True)),
            ["مریم", "الهام"],
        )

    def test_removed_partner_entries_are_ignored(self):
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                # A removed entry may still carry half-filled, invalid fields.
                **partner_fields(1, first_name="", last_name="", share="0.9", DELETE="1"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        claim = OwnershipClaim.objects.get(file_number=100)
        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertEqual(claim.members.count(), 1)

    def test_first_partner_cannot_be_removed(self):
        payload = self.claim_payload(
            **{
                "partner-0-DELETE": "1",
                "partner-0-member-first_name": "",
                "partner-0-member-last_name": "",
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Member.objects.count(), 0)

    def test_added_partner_gets_the_same_required_field_checks(self):
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, first_name="الهام", last_name="", share="0.5"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "این فیلد لازم است.")
        self.assertEqual(OwnershipClaim.objects.count(), 0)
        self.assertEqual(Member.objects.count(), 0)

        existing_mode = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, mode="existing", existing=None, share="0.5"),
            }
        )
        response = self.client.post(reverse("claims_dashboard:claim_create_page"), existing_mode)
        self.assertContains(response, "انتخاب شخص موجود الزامی است.")
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    def test_same_existing_person_cannot_be_added_twice(self):
        existing = Member.objects.create(membership_number="M-TWICE", first_name="مریم", last_name="احمدی")
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "3",
                "partner-0-share-share": "0.5",
                **partner_fields(1, mode="existing", existing=existing, share="0.25"),
                **partner_fields(2, mode="existing", existing=existing, share="0.25"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "این شخص قبلاً به‌عنوان شریک دیگری در همین عضویت انتخاب شده است.")
        self.assertEqual(OwnershipClaim.objects.count(), 0)

    def test_two_new_partners_cannot_share_a_national_id(self):
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, first_name="الهام", last_name="مفتح", share="0.5", **{"member-national_id": "0012345678"}),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "این کد ملی برای شریک دیگری در همین عضویت هم وارد شده است.")
        self.assertEqual(Member.objects.count(), 0)

    def test_invalid_partner_entries_are_rerendered_with_their_values(self):
        payload = self.claim_payload(
            **{
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, first_name="الهام", last_name="مفتح", share="0.2"),
            }
        )

        response = self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="partners-TOTAL_FORMS" id="id_partners-TOTAL_FORMS" value="2"')
        self.assertContains(response, 'name="partner-1-DELETE"')
        self.assertContains(response, 'value="الهام"')

    def test_resumed_draft_shows_people_shared_with_other_claims_as_existing(self):
        shared = Member.objects.create(membership_number="M-SHARED", first_name="مریم", last_name="احمدی")
        other_claim = OwnershipClaim.objects.create(file_number=847015935)
        ClaimMembership.objects.create(claim=other_claim, member=shared, share=Decimal("1"))
        draft = OwnershipClaim.objects.create(file_number=815974219, status=OwnershipClaimStatus.INCOMPLETE)
        ClaimMembership.objects.create(claim=draft, member=shared, share=Decimal("1"))

        response = self.client.get(f"{reverse('claims_dashboard:claim_create_page')}?draft={draft.pk}")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="partner-0-mode-existing" value="existing" data-partner-mode checked')
        self.assertNotContains(response, 'name="partner-0-owned_member"')

    def test_resumed_draft_keeps_existing_picks_as_existing(self):
        existing = Member.objects.create(membership_number="M-PICKED", first_name="مریم", last_name="احمدی")
        # Make the older-person premise deterministic on coarse-resolution clocks.
        Member.objects.filter(pk=existing.pk).update(created_at=existing.created_at - timedelta(seconds=1))
        payload = self.claim_payload(
            **{
                "action": "partial",
                "claim-status": OwnershipClaimStatus.INCOMPLETE,
                "partners-TOTAL_FORMS": "2",
                "partner-0-share-share": "0.5",
                **partner_fields(1, mode="existing", existing=existing, share="0.5"),
            }
        )
        self.client.post(reverse("claims_dashboard:claim_create_page"), payload)
        draft = OwnershipClaim.objects.get(file_number=100)
        created = draft.claim_memberships.exclude(member=existing).get().member

        response = self.client.get(f"{reverse('claims_dashboard:claim_create_page')}?draft={draft.pk}")

        # The person typed in during the draft is editable; the picked one is not.
        self.assertContains(response, f'name="partner-0-owned_member" value="{created.pk}"')
        self.assertContains(response, 'id="partner-1-mode-existing" value="existing" data-partner-mode checked')
        self.assertNotContains(response, 'name="partner-1-owned_member"')

    def test_owned_member_field_cannot_point_at_a_person_from_another_claim(self):
        outsider = Member.objects.create(membership_number="M-OUT", first_name="غریبه", last_name="دیگری")
        other_claim = OwnershipClaim.objects.create(file_number=847015935)
        ClaimMembership.objects.create(claim=other_claim, member=outsider, share=Decimal("1"))
        draft = OwnershipClaim.objects.create(file_number=100, status=OwnershipClaimStatus.INCOMPLETE)

        payload = self.claim_payload(
            **{"draft_pk": str(draft.pk), "partner-0-owned_member": str(outsider.pk), "action": "partial"}
        )
        self.client.post(reverse("claims_dashboard:claim_create_page"), payload)

        outsider.refresh_from_db()
        self.assertEqual(outsider.first_name, "غریبه")
        self.assertEqual(Member.objects.count(), 2)

    def test_member_query_parameter_preselects_first_partner_as_existing(self):
        existing = Member.objects.create(membership_number="M-PRE", first_name="مریم", last_name="احمدی")

        response = self.client.get(f"{reverse('claims_dashboard:claim_create_page')}?member={existing.pk}")

        self.assertContains(response, 'id="partner-0-mode-existing" value="existing" data-partner-mode checked')
        self.assertContains(response, f'<option value="{existing.pk}" selected>')

    def test_edit_claim_updates_member_claim_payment_and_document(self):
        member = Member.objects.create(membership_number="M-EDIT", first_name="علی", last_name="رضایی")
        MemberPhone.objects.create(member=member, phone_number="09121111111")
        claim = OwnershipClaim.objects.create(
            file_number=845671782,
            land_allocation_reference=self.reference,
            primary_evidence_type=OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            status=OwnershipClaimStatus.UNCONFIRMED,
            expected_total_price=Decimal("1000"),
        )
        ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))
        payment = Payment.objects.create(claim=claim, amount=Decimal("100"), destination_account=self.account)
        poa = PowerOfAttorney.objects.create(
            claim=claim,
            sequence=1,
            principal_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            attorney_name="علی رضایی",
            poa_number="OLD-POA",
        )

        payload = {
            "partners-TOTAL_FORMS": "1",
            **partner_fields(
                0,
                first_name="علی ویرایش‌شده",
                last_name="رضایی",
                share="1",
                owned_member=str(member.pk),
                **{"member-membership_number": "M-EDIT"},
            ),
            "partner-0-phones-TOTAL_FORMS": "1",
            "partner-0-phones-INITIAL_FORMS": "1",
            "partner-0-phones-0-id": str(member.phones.get().pk),
            "partner-0-phones-0-phone_number": "09121111111",
            "partner-0-phones-0-phone_type": MemberPhone.PhoneType.MOBILE,
            "claim-file_number": '845671782',
            "claim-land_allocation_reference": str(self.reference.pk),
            "claim-primary_evidence_type": OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            "claim-allocated_area_sqm": "300",
            "claim-status": OwnershipClaimStatus.UNCONFIRMED,
            "claim-expected_total_price": "1200",
            "claim-is_primary_member": "False",
            "claim-is_ministry_list_member": "True",
            "claim-notes": "",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "1",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-id": str(payment.pk),
            "payments-0-paid_at": "",
            "payments-0-amount": "250",
            "payments-0-destination_account": str(self.account.pk),
            "payments-0-receipt_number": "",
            "payments-0-notes": "",
            "poa-TOTAL_FORMS": "1",
            "poa-INITIAL_FORMS": "1",
            "poa-MIN_NUM_FORMS": "0",
            "poa-MAX_NUM_FORMS": "1000",
            "poa-0-id": str(poa.pk),
            "poa-0-sequence": "1",
            "poa-0-principal_name": "شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            "poa-0-attorney_name": "علی ویرایش‌شده",
            "poa-0-poa_number": "NEW-POA",
            "deed-TOTAL_FORMS": "0",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
        }

        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]), payload)

        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        claim.refresh_from_db()
        member.refresh_from_db()
        payment.refresh_from_db()
        poa.refresh_from_db()
        self.assertEqual(member.first_name, "علی ویرایش‌شده")
        self.assertEqual(claim.allocated_area_sqm, Decimal("300"))
        self.assertEqual(claim.status, OwnershipClaimStatus.UNCONFIRMED)
        self.assertEqual(payment.amount, Decimal("250"))
        self.assertTrue(claim.is_ministry_list_member)
        self.assertFalse(claim.is_primary_member)
        self.assertEqual(poa.poa_number, "NEW-POA")

    def test_disabling_document_and_deleting_payment_remove_generic_attachments(self):
        member = Member.objects.create(membership_number="M-DELETE", first_name="سارا", last_name="کاظمی")
        claim = OwnershipClaim.objects.create(
            file_number=893369753,
            primary_evidence_type=OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            status=OwnershipClaimStatus.UNCONFIRMED,
        )
        ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))
        payment = Payment.objects.create(claim=claim, amount=100)
        poa = PowerOfAttorney.objects.create(
            claim=claim,
            sequence=1,
            principal_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
            attorney_name="سارا کاظمی",
            poa_number="DELETE-POA",
        )
        for target in (payment, poa):
            attachments_manager(target).create(
                file="evidence/test/file.jpg",
            )
        payload = {
            "partners-TOTAL_FORMS": "1",
            **partner_fields(
                0,
                first_name=member.first_name,
                last_name=member.last_name,
                share="1",
                owned_member=str(member.pk),
                **{"member-membership_number": member.membership_number},
            ),
            "claim-file_number": claim.file_number,
            "claim-primary_evidence_type": claim.primary_evidence_type,
            "claim-status": claim.status,
            "claim-allocated_area_sqm": "",
            "claim-expected_total_price": "",
            "claim-notes": "",
            "payments-TOTAL_FORMS": "1",
            "payments-INITIAL_FORMS": "1",
            "payments-MIN_NUM_FORMS": "0",
            "payments-MAX_NUM_FORMS": "1000",
            "payments-0-id": str(payment.pk),
            "payments-0-amount": "100",
            "payments-0-paid_at": "",
            "payments-0-receipt_number": "",
            "payments-0-notes": "",
            "payments-0-DELETE": "on",
            "poa-TOTAL_FORMS": "1",
            "poa-INITIAL_FORMS": "1",
            "poa-MIN_NUM_FORMS": "0",
            "poa-MAX_NUM_FORMS": "1000",
            "poa-0-id": str(poa.pk),
            "poa-0-sequence": str(poa.sequence),
            "poa-0-principal_name": poa.principal_name,
            "poa-0-attorney_name": poa.attorney_name,
            "poa-0-poa_number": poa.poa_number,
            "poa-0-DELETE": "on",
            "deed-TOTAL_FORMS": "0",
            "deed-INITIAL_FORMS": "0",
            "deed-MIN_NUM_FORMS": "0",
            "deed-MAX_NUM_FORMS": "1000",
        }

        response = self.client.post(reverse("claims_dashboard:claim_edit_page", args=[claim.pk]), payload)

        self.assertRedirects(response, reverse("claims_dashboard:claim_page", args=[claim.pk]))
        self.assertFalse(Payment.objects.filter(pk=payment.pk).exists())
        self.assertFalse(PowerOfAttorney.objects.filter(pk=poa.pk).exists())
        self.assertEqual(sum(model.objects.count() for model in ATTACHMENT_MODELS if model is not MemberIdentityImage), 0)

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
        self.assertEqual(sum(model.objects.count() for model in ATTACHMENT_MODELS if model is not MemberIdentityImage), 0)
        self.assertEqual(member.identity_images.get().original_filename, "identity.pdf")

    def test_authoring_pages_require_staff_access(self):
        self.client.logout()

        for url in (
            reverse("claims_dashboard:claim_create_page"),
            reverse("claims_dashboard:member_create_page"),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/admin/login/", response.url)
