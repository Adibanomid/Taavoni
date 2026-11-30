from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from ownership_claims.models import ClaimMembership, Member, OwnershipClaim, Payment
from .authoring_forms import PaymentAuthoringForm, PaymentFormSet
from .services import create_payment, serialize_payment, update_payment


class DepositFieldsTests(TestCase):
    def setUp(self):
        self.claim = OwnershipClaim.objects.create(file_number=857018808)
        self.member = Member.objects.create(membership_number="deposit-person", first_name="علی", last_name="رضایی")
        ClaimMembership.objects.create(claim=self.claim, member=self.member, share=1)

    def test_grouped_persian_amount_and_five_optional_fields_round_trip(self):
        form = PaymentAuthoringForm(data={
            "amount": "۱۲۳٬۴۵۶٬۷۸۹", "payment_method": "cheque", "status": "approved",
            "payer_name": "نام دلخواه", "financial_document_number": "۰۰۱۲", "financial_document_year": "۱۴۰۵",
        }, instance=Payment(claim=self.claim))
        self.assertTrue(form.is_valid(), form.errors)
        payment = form.save()
        self.assertEqual(payment.amount, Decimal("123456789"))
        self.assertEqual(payment.financial_document_number, "0012")
        self.assertEqual(payment.financial_document_year, "1405")
        data = serialize_payment(payment)
        self.assertEqual(data["status_label"], "تایید شده")
        self.assertEqual(data["payment_method_label"], "چک")
        self.assertEqual(data["payer_name"], "نام دلخواه")
        for name in ("payment_method", "status", "payer_name", "financial_document_number", "financial_document_year"):
            self.assertFalse(form.fields[name].required)

    def test_payer_defaults_to_first_membership_and_can_be_overridden_or_cleared(self):
        form = PaymentAuthoringForm(instance=Payment(claim=self.claim))
        self.assertEqual(form.initial["payer_name"], self.member.full_name)
        for supplied, expected in [({}, self.member.full_name), ({"payer_name": "Other"}, "Other"), ({"payer_name": ""}, "")]:
            form = PaymentAuthoringForm(data={"amount": "1,000", **supplied}, instance=Payment(claim=self.claim))
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(form.cleaned_data["payer_name"], expected)
            self.assertEqual(form.cleaned_data["status"], "pending")

    def test_auto_defaults_do_not_make_empty_extra_row_a_deposit(self):
        data = {"payments-TOTAL_FORMS": "1", "payments-INITIAL_FORMS": "0", "payments-MIN_NUM_FORMS": "0",
                "payments-MAX_NUM_FORMS": "1000", "payments-0-status": "pending",
                "payments-0-payer_name": self.member.full_name}
        formset = PaymentFormSet(data=data, instance=self.claim, prefix="payments")
        self.assertTrue(formset.is_valid(), formset.errors)
        self.assertEqual(formset.save(), [])
        self.assertEqual(self.claim.payments.count(), 0)
        data["payments-0-financial_document_year"] = "1405"
        formset = PaymentFormSet(data=data, instance=self.claim, prefix="payments")
        self.assertFalse(formset.is_valid())
        self.assertIn("amount", formset.errors[0])

    def test_api_default_and_status_update_preserve_existing_status_when_omitted(self):
        data = create_payment(self.claim.pk, {"amount": "1000", "payment_method": "cash"})
        self.assertEqual(data["payer_name"], self.member.full_name)
        self.assertEqual(data["status"], "pending")
        changed = update_payment(data["id"], {"amount": "1000", "status": "rejected"})
        self.assertEqual(changed["status"], "rejected")
        changed = update_payment(data["id"], {"amount": "2000"})
        self.assertEqual(changed["status"], "rejected")

    def test_all_authoring_modes_and_detail_include_deposit_fields(self):
        self.client.force_login(get_user_model().objects.create_user(username="deposit-staff", is_staff=True))
        payment = Payment.objects.create(claim=self.claim, amount=1234567, payment_method="deposit_slip", status="approved",
                                         payer_name="نام دلخواه", financial_document_number="DOC-42", financial_document_year="1405")
        for url in [reverse("claims_dashboard:claim_create_page"),
                    reverse("claims_dashboard:claim_edit_page", args=[self.claim.pk])]:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            for field in ("payment_method", "status", "payer_name", "financial_document_number", "financial_document_year"):
                self.assertContains(response, f"payments-0-{field}")
            self.assertContains(response, 'data-money-input')
            self.assertNotContains(response, "تاریخ پرداخت")
        detail = self.client.get(reverse("claims_dashboard:claim_page", args=[self.claim.pk]))
        for value in ("۱,۲۳۴,۵۶۷", "نام دلخواه", "فیش واریزی", "تایید شده", "DOC-۴۲", "۱۴۰۵"):
            self.assertContains(detail, value)
        payment.refresh_from_db()
        self.assertEqual(payment.amount, 1234567)
        self.client.logout()
        admin_login = self.client.get(reverse("admin:login"))
        self.assertEqual(admin_login.status_code, 200)
        self.assertContains(admin_login, "claims_dashboard/css/fonts.css")
