from django import forms
from django.contrib import admin
from django.contrib.contenttypes.admin import GenericTabularInline
from import_export.admin import ImportExportModelAdmin

from .jalali import JalaliDateFormField, format_jalali, gregorian_to_jalali, jalali_to_gregorian

from .models import (
    Account,
    Attachment,
    LandAllocationReference,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)


class JalaliDateAdminMixin:
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.__class__.__name__ == "DateField":
            kwargs["form_class"] = JalaliDateFormField
        return super().formfield_for_dbfield(db_field, request, **kwargs)


class AttachmentInline(GenericTabularInline):
    model = Attachment
    extra = 0
    fields = ("file", "attachment_type", "title", "original_filename", "notes")


class MemberPhoneInline(admin.TabularInline):
    model = MemberPhone
    extra = 1


class UnionCardInline(JalaliDateAdminMixin, admin.StackedInline):
    model = UnionCard
    extra = 0
    max_num = 1


class PowerOfAttorneyInline(JalaliDateAdminMixin, admin.StackedInline):
    model = PowerOfAttorney
    extra = 0
    max_num = 1


class NotarialTransferDeedInline(JalaliDateAdminMixin, admin.StackedInline):
    model = NotarialTransferDeed
    extra = 0
    max_num = 1


class RegisteredOwnershipDeedInline(JalaliDateAdminMixin, admin.StackedInline):
    model = RegisteredOwnershipDeed
    extra = 0
    max_num = 1


class PaymentInline(JalaliDateAdminMixin, admin.TabularInline):
    model = Payment
    extra = 1
    autocomplete_fields = ("destination_account",)


@admin.register(Member)
class MemberAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = (
        "membership_number",
        "first_name",
        "last_name",
        "national_id",
        "birth_date_fa",
        "is_primary_member",
        "is_ministry_list_member",
    )
    search_fields = ("membership_number", "first_name", "last_name", "national_id", "birth_certificate_number")
    list_filter = ("is_primary_member", "is_ministry_list_member")
    inlines = (MemberPhoneInline, AttachmentInline)

    @admin.display(description="تاریخ تولد")
    def birth_date_fa(self, obj):
        return format_jalali(obj.birth_date)


@admin.register(LandAllocationReference)
class LandAllocationReferenceAdmin(ImportExportModelAdmin):
    list_display = ("code", "description")
    search_fields = ("code", "description")


@admin.register(OwnershipClaim)
class OwnershipClaimAdmin(JalaliDateAdminMixin, ImportExportModelAdmin):
    list_display = (
        "file_number",
        "member",
        "land_allocation_reference",
        "primary_evidence_type",
        "allocated_area_sqm",
        "status",
        "total_paid_display",
        "payment_balance_display",
    )
    search_fields = (
        "file_number",
        "member__first_name",
        "member__last_name",
        "member__national_id",
        "land_allocation_reference__code",
    )
    list_filter = ("status", "primary_evidence_type", "is_free_buyer", "land_allocation_reference")
    autocomplete_fields = ("member", "land_allocation_reference", "partners")
    filter_horizontal = ("partners",)
    inlines = (
        UnionCardInline,
        PowerOfAttorneyInline,
        NotarialTransferDeedInline,
        RegisteredOwnershipDeedInline,
        PaymentInline,
        AttachmentInline,
    )

    @admin.display(description="مجموع پرداختی")
    def total_paid_display(self, obj):
        return f"{obj.total_paid_amount:,.0f}"

    @admin.display(description="مانده")
    def payment_balance_display(self, obj):
        balance = obj.payment_balance
        return "-" if balance is None else f"{balance:,.0f}"


@admin.register(UnionCard)
class UnionCardAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "card_number", "document_date_fa", "holder_name", "prepaid_amount", "status")
    search_fields = ("claim__file_number", "card_number", "holder_name", "document_number")
    list_filter = ("status",)
    autocomplete_fields = ("claim",)
    inlines = (AttachmentInline,)

    @admin.display(description="تاریخ")
    def document_date_fa(self, obj):
        return format_jalali(obj.document_date)


@admin.register(PowerOfAttorney)
class PowerOfAttorneyAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "poa_number", "document_date_fa", "principal_name", "attorney_name", "notary_office_number", "status")
    search_fields = ("claim__file_number", "poa_number", "poa_serial", "principal_name", "attorney_name")
    list_filter = ("status", "notary_city")
    autocomplete_fields = ("claim",)
    inlines = (AttachmentInline,)

    @admin.display(description="تاریخ")
    def document_date_fa(self, obj):
        return format_jalali(obj.document_date)


@admin.register(NotarialTransferDeed)
class NotarialTransferDeedAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "deed_number", "document_date_fa", "transferor_name", "transferee_name", "notary_office_number", "status")
    search_fields = ("claim__file_number", "deed_number", "deed_serial", "transferor_name", "transferee_name")
    list_filter = ("status", "notary_city")
    autocomplete_fields = ("claim",)
    inlines = (AttachmentInline,)

    @admin.display(description="تاریخ")
    def document_date_fa(self, obj):
        return format_jalali(obj.document_date)


@admin.register(RegisteredOwnershipDeed)
class RegisteredOwnershipDeedAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = (
        "claim",
        "registered_reference",
        "ownership_booklet_number",
        "registration_number",
        "registered_owner_name",
        "based_on_deed_number",
        "based_on_match_status",
        "status",
    )
    search_fields = (
        "claim__file_number",
        "registered_reference",
        "ownership_booklet_number",
        "registration_number",
        "registered_owner_name",
        "based_on_deed_number",
    )
    list_filter = ("status", "based_on_match_status")
    autocomplete_fields = ("claim", "based_on_transfer_deed")
    inlines = (AttachmentInline,)


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("account_name", "account_type", "bank_name", "account_number", "iban", "owner_name")
    search_fields = ("account_name", "bank_name", "account_number", "iban", "owner_name")
    list_filter = ("account_type",)


@admin.register(Payment)
class PaymentAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "paid_at_fa", "amount", "destination_account", "receipt_number", "status")
    search_fields = ("claim__file_number", "claim__member__first_name", "claim__member__last_name", "receipt_number")
    list_filter = ("status", "destination_account")
    autocomplete_fields = ("claim", "destination_account")
    inlines = (AttachmentInline,)

    @admin.display(description="تاریخ پرداخت")
    def paid_at_fa(self, obj):
        return format_jalali(obj.paid_at)


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("title", "attachment_type", "content_type", "object_id", "original_filename", "uploaded_by", "created_at")
    search_fields = ("title", "original_filename", "sha256", "notes")
    list_filter = ("attachment_type", "content_type", "created_at")
