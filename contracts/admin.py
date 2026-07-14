from django.contrib import admin
from .models import Contract, Payment, Member, OwnedNumber, TransferDocument
from import_export.admin import ImportExportModelAdmin


@admin.register(TransferDocument)
class TransferDocumentAdmin(admin.ModelAdmin):
    list_display = ['name']
    search_fields = ['name']

class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 1

class OwnedNumberInline(admin.TabularInline):
    model = OwnedNumber
    extra = 1
    verbose_name = "شماره در اختیار"
    verbose_name_plural = "شماره‌های در اختیار"
    fields = ['number']


@admin.register(Contract)
class ContractAdmin(ImportExportModelAdmin):

    list_display = (
        "member",
        "ownership_source",
        "land_area",
        "transfer_document",
        "formatted_total_contract_price",
        "total_paid",
        "remaining_amount",
        "payment_status",
    )

    search_fields = (
        "member__first_name",
        "member__last_name",
        "member__membership_number",
    )

    list_filter = (
        "ownership_source",
        "has_ownership",
        "member__member_type",
        "transfer_document",
    )

    # autocomplete_fields = ['transfer_document']

    inlines = [PaymentInline]


@admin.register(Member)
class MemberAdmin(admin.ModelAdmin):

    list_display = ['membership_number', 'first_name', 'last_name', 'member_type', 'national_code']
    search_fields = ['first_name', 'last_name', 'national_code', 'membership_number']
    list_filter = ['member_type']
    
    # Add the inline to the member admin
    inlines = [OwnedNumberInline]
    
    # If you want to organize fields in sections
    fieldsets = (
        ('اطلاعات شخصی', {
            'fields': ('first_name', 'last_name', 'father_name',
                       'national_code', 'birth_certificate_number',
                       'national_card_image', 'birth_crt_image',
                       'address',
                       )
        }),
        ('اطلاعات عضویت', {
            'fields': ('membership_number', 'member_type', 'share_amount')
        }),
        ('شرکا', {
            'fields': ('partners',)
        }),
    )

@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):

    list_filter = (
        "order",
        "payment_date",
        "created_at",
        "payment_target",
    )
    
    list_display = (
        "contract",
        "created_at",
        "order",
        "amount",
        "payment_target",
        "payment_date",
    )

    search_fields = (
        "contract",
        "payment_date",
        "created_at",
        "amount",
    )