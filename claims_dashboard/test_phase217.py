from datetime import date
from django.test import TestCase
from ownership_claims.models import OwnershipClaim, Payment, NotarialTransferDeed, RegisteredOwnershipDeed
from .authoring_forms import PaymentAuthoringForm, RegisteredOwnershipDeedRowForm
from .services import serialize_document, serialize_payment


class Phase217Tests(TestCase):
    def test_new_fields_save_and_serialize(self):
        claim = OwnershipClaim.objects.create(file_number=217001)
        form = PaymentAuthoringForm(data={"amount": "1000", "deposit_location": "Branch 2"}, instance=Payment(claim=claim))
        self.assertTrue(form.is_valid(), form.errors)
        payment = form.save()
        payment.refresh_from_db()
        self.assertEqual(serialize_payment(payment)["deposit_location"], "Branch 2")
        deed = NotarialTransferDeed.objects.create(claim=claim)
        form = RegisteredOwnershipDeedRowForm(data={"ownership_booklet_number": "217", "date": "1403/01/01", "registered_owner_name": "Owner"}, instance=RegisteredOwnershipDeed(notarial_transfer_deed=deed))
        self.assertTrue(form.is_valid(), form.errors)
        registered = form.save()
        registered.refresh_from_db()
        self.assertEqual(registered.date, date(2024, 3, 20))
        self.assertNotIn("registered_reference", {f.name for f in registered._meta.fields})
        self.assertNotIn("registered_reference", serialize_document(registered))

    def test_payment_template_fields_follow_requested_order(self):
        from django.contrib.auth import get_user_model
        from django.urls import reverse
        claim = OwnershipClaim.objects.create(file_number=217002)
        self.client.force_login(get_user_model().objects.create_user(username="phase217", is_staff=True))
        for url in (reverse("claims_dashboard:claim_create_page"), reverse("claims_dashboard:claim_edit_page", args=[claim.pk])):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            html = response.content.decode()
            for prefix in ("payments-0-", "payments-__prefix__-"):
                names = ["receipt_number", "amount", "paid_at", "destination_account", "payment_method", "status", "deposit_location", "payer_name"]
                positions = [html.index('name="'+prefix+name+'"') for name in names]
                self.assertEqual(positions, sorted(positions))
