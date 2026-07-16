from django import forms
from django.db.models import NOT_PROVIDED

from ownership_claims.models import (
    Member,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)


class ModelDefaultsForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        model_fields = {field.name: field for field in self._meta.model._meta.fields}
        for name, form_field in self.fields.items():
            model_field = model_fields.get(name)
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
            "share_amount",
            "is_primary_member",
            "is_ministry_list_member",
            "notes",
        ]


class OwnershipClaimForm(ModelDefaultsForm):
    class Meta:
        model = OwnershipClaim
        fields = [
            "file_number",
            "member",
            "land_allocation_reference",
            "primary_evidence_type",
            "allocated_area_sqm",
            "entitlement_units",
            "is_free_buyer",
            "status",
            "expected_total_price",
            "notes",
        ]


class PaymentForm(ModelDefaultsForm):
    class Meta:
        model = Payment
        fields = [
            "order",
            "paid_at",
            "amount",
            "destination_account",
            "destination_name",
            "receipt_number",
            "payment_source",
            "is_apparent_or_fictitious",
            "is_extra_collected",
            "status",
            "notes",
        ]


class UnionCardForm(ModelDefaultsForm):
    class Meta:
        model = UnionCard
        fields = [
            "document_number",
            "document_date",
            "status",
            "notes",
            "card_number",
            "holder_name",
            "prepaid_amount",
        ]


class PowerOfAttorneyForm(ModelDefaultsForm):
    class Meta:
        model = PowerOfAttorney
        fields = [
            "document_number",
            "document_date",
            "status",
            "notes",
            "principal_name",
            "attorney_name",
            "poa_number",
            "poa_serial",
            "notary_office_number",
            "notary_city",
        ]


class NotarialTransferDeedForm(ModelDefaultsForm):
    class Meta:
        model = NotarialTransferDeed
        fields = [
            "document_number",
            "document_date",
            "status",
            "notes",
            "transferor_name",
            "transferee_name",
            "deed_number",
            "deed_serial",
            "notary_office_number",
            "notary_city",
        ]


class RegisteredOwnershipDeedForm(ModelDefaultsForm):
    class Meta:
        model = RegisteredOwnershipDeed
        fields = [
            "document_number",
            "document_date",
            "status",
            "notes",
            "registered_reference",
            "ownership_booklet_number",
            "registration_number",
            "registry_book_number",
            "registry_page_number",
            "registered_owner_name",
            "based_on_deed_number",
            "based_on_notary_office_number",
            "based_on_transfer_deed",
            "based_on_match_status",
        ]
