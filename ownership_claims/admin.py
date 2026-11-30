from django import forms
from django.contrib import admin
from import_export.admin import ImportExportModelAdmin

from .jalali import JalaliDateFormField, format_jalali, gregorian_to_jalali, jalali_to_gregorian

from .models import (
    Account,
    ClaimAttachment, PowerOfAttorneyAttachment, NotarialTransferDeedAttachment, RegisteredOwnershipDeedAttachment, PaymentAttachment,
    ClaimMembership,
    LandAllocationReference,
    Member,
    MemberIdentityImage,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    Region,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)


class JalaliDateAdminMixin:
    def formfield_for_dbfield(self, db_field, request, **kwargs):
        if db_field.__class__.__name__ == "DateField":
            kwargs["form_class"] = JalaliDateFormField
        return super().formfield_for_dbfield(db_field, request, **kwargs)


class ClaimAttachmentInline(admin.TabularInline):
    model = ClaimAttachment
    extra = 0
    fields = ("file", "title", "original_filename")

class PowerOfAttorneyAttachmentInline(admin.TabularInline):
    model = PowerOfAttorneyAttachment
    extra = 0
    fields = ("file", "title", "original_filename")

class NotarialTransferDeedAttachmentInline(admin.TabularInline):
    model = NotarialTransferDeedAttachment
    extra = 0
    fields = ("file", "title", "original_filename")

class RegisteredOwnershipDeedAttachmentInline(admin.TabularInline):
    model = RegisteredOwnershipDeedAttachment
    extra = 0
    fields = ("file", "title", "original_filename")

class PaymentAttachmentInline(admin.TabularInline):
    model = PaymentAttachment
    extra = 0
    fields = ("file", "title", "original_filename")

class MemberPhoneInline(admin.TabularInline):
    model = MemberPhone
    extra = 1


class MemberIdentityImageInline(admin.TabularInline):
    model = MemberIdentityImage
    extra = 0


class ClaimMembershipInline(admin.TabularInline):
    model = ClaimMembership
    extra = 1
    autocomplete_fields = ("member",)


class PowerOfAttorneyInline(JalaliDateAdminMixin, admin.StackedInline):
    model = PowerOfAttorney
    extra = 0
    fields = ("sequence", "principal_name", "attorney_name", "poa_number", "poa_serial", "date", "notary_office_number", "notary_city")


class NotarialTransferDeedInline(JalaliDateAdminMixin, admin.StackedInline):
    model = NotarialTransferDeed
    extra = 0
    show_change_link = True


class RegisteredOwnershipDeedInline(JalaliDateAdminMixin, admin.StackedInline):
    """Registered deeds are edited inside their بنچاق."""

    model = RegisteredOwnershipDeed
    extra = 0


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
    )
    search_fields = ("membership_number", "first_name", "last_name", "national_id", "birth_certificate_number")
    inlines = (MemberPhoneInline, MemberIdentityImageInline)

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
        "region",
        "members_display",
        "land_allocation_reference",
        "primary_evidence_type",
        "allocated_area_sqm",
        "status",
        "is_primary_member",
        "is_ministry_list_member",
        "total_paid_display",
        "payment_balance_display",
    )
    search_fields = (
        "file_number",
        "region__name",
        "members__first_name",
        "members__last_name",
        "members__national_id",
        "land_allocation_reference__code",
    )
    list_filter = ("status", "primary_evidence_type", "is_primary_member", "is_ministry_list_member", "land_allocation_reference", "region")
    autocomplete_fields = ("land_allocation_reference", "region")
    inlines = (
        ClaimMembershipInline,
        PowerOfAttorneyInline,
        NotarialTransferDeedInline,
        PaymentInline,
        ClaimAttachmentInline,
    )

    @admin.display(description="اشخاص")
    def members_display(self, obj):
        return obj.members_full_name

    @admin.display(description="مجموع واریزی")
    def total_paid_display(self, obj):
        return f"{obj.total_paid_amount:,.0f}"

    @admin.display(description="مانده")
    def payment_balance_display(self, obj):
        balance = obj.payment_balance
        return "-" if balance is None else f"{balance:,.0f}"


@admin.register(PowerOfAttorney)
class PowerOfAttorneyAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "sequence", "poa_number", "date_fa", "principal_name", "attorney_name", "notary_office_number")
    search_fields = ("claim__file_number", "poa_number", "poa_serial", "principal_name", "attorney_name")
    list_filter = ("notary_city",)
    autocomplete_fields = ("claim",)
    inlines = (PowerOfAttorneyAttachmentInline,)

    @admin.display(description="تاریخ")
    def date_fa(self, obj):
        return format_jalali(obj.date)


@admin.register(NotarialTransferDeed)
class NotarialTransferDeedAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "deed_number", "date_fa", "transferor_name", "transferee_name", "notary_office_number")
    search_fields = ("claim__file_number", "deed_number", "deed_serial", "transferor_name", "transferee_name")
    list_filter = ("notary_city",)
    autocomplete_fields = ("claim",)
    inlines = (RegisteredOwnershipDeedInline, NotarialTransferDeedAttachmentInline)

    @admin.display(description="تاریخ")
    def date_fa(self, obj):
        return format_jalali(obj.date)


@admin.register(RegisteredOwnershipDeed)
class RegisteredOwnershipDeedAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = (
        "notarial_transfer_deed",
        "ownership_booklet_number",
        "registration_number",
        "registered_owner_name",
        "based_on_deed_number",
        "date",
    )
    search_fields = (
        "notarial_transfer_deed__claim__file_number",
        "ownership_booklet_number",
        "registration_number",
        "registered_owner_name",
        "based_on_deed_number",
        "date",
    )
    autocomplete_fields = ("notarial_transfer_deed",)
    inlines = (RegisteredOwnershipDeedAttachmentInline,)


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("account_name", "account_type", "bank_name", "account_number", "iban", "owner_name")
    search_fields = ("account_name", "bank_name", "account_number", "iban", "owner_name")
    list_filter = ("account_type",)


@admin.register(Payment)
class PaymentAdmin(JalaliDateAdminMixin, admin.ModelAdmin):
    list_display = ("claim", "paid_at_fa", "amount", "destination_account", "receipt_number", "payment_method", "status", "deposit_location", "payer_name", "financial_document_number", "financial_document_year")
    search_fields = ("claim__file_number", "claim__members__first_name", "claim__members__last_name", "receipt_number")
    list_filter = ("destination_account", "payment_method", "status")
    autocomplete_fields = ("claim", "destination_account")
    inlines = (PaymentAttachmentInline,)

    @admin.display(description="تاریخ واریز")
    def paid_at_fa(self, obj):
        return format_jalali(obj.paid_at)


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)
