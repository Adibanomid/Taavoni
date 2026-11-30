from django import forms
from django.db.models import NOT_PROVIDED

from ownership_claims.models import (
    Member,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)


class ModelDefaultsForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        model_fields = {field.name: field for field in self._meta.model._meta.fields}
        for name, form_field in self.fields.items():
            model_field = model_fields.get(name)
            if name == "region":
                form_field.empty_label = "-"
            if not model_field:
                continue
            if model_field.blank or model_field.null or model_field.default is not NOT_PROVIDED:
                form_field.required = False


class MemberForm(ModelDefaultsForm):
    class Meta:
        model = Member
        fields = [
            "membership_number",
            "first_name",
            "last_name",
            "father_name",
            "birth_date",
            "national_id",
            "birth_certificate_number",
            "address",
            "photo",
        ]


class OwnershipClaimForm(ModelDefaultsForm):
    class Meta:
        model = OwnershipClaim
        fields = [
            "file_number",
            "region",
            "land_allocation_reference",
            "primary_evidence_type",
            "allocated_area_sqm",
            "is_primary_member",
            "is_ministry_list_member",
            "status",
            "expected_total_price",
            "union_card_image",
            "notes",
        ]


class PaymentForm(ModelDefaultsForm):
    class Meta:
        model = Payment
        fields = [
            "receipt_number",
            "amount",
            "paid_at",
            "destination_account",
            "payment_method", "status", "deposit_location", "payer_name",
            "financial_document_number", "financial_document_year",
        ]

    def clean_status(self):
        if "status" not in self.data and self.instance.pk:
            return self.instance.status
        return self.cleaned_data.get("status") or Payment.Status.PENDING

    def clean_payer_name(self):
        if "payer_name" in self.data:
            return self.cleaned_data.get("payer_name", "")
        if self.instance.pk:
            return self.instance.payer_name
        claim = self.cleaned_data.get("claim")
        membership = claim.claim_memberships.select_related("member").order_by("pk").first() if claim else None
        return membership.member.full_name if membership else ""


class PowerOfAttorneyForm(ModelDefaultsForm):
    class Meta:
        model = PowerOfAttorney
        fields = [
            "sequence",
            "principal_name",
            "attorney_name",
            "poa_number",
            "date",
            "poa_serial",
            "notary_office_number",
            "notary_city",
        ]


class NotarialTransferDeedForm(ModelDefaultsForm):
    class Meta:
        model = NotarialTransferDeed
        fields = [
            "transferor_name",
            "transferee_name",
            "deed_number",
            "date",
            "deed_serial",
            "notary_office_number",
            "notary_city",
        ]


class RegisteredOwnershipDeedForm(ModelDefaultsForm):
    class Meta:
        model = RegisteredOwnershipDeed
        fields = [
            "ownership_booklet_number",
            "registration_number",
            "registry_book_number",
            "registry_page_number",
            "registered_owner_name",
            "date",
            "based_on_notary_office_number",
        ]
