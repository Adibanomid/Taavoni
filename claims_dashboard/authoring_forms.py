from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from django import forms
from django.forms import inlineformset_factory

from ownership_claims.jalali import JalaliDateFormField
from ownership_claims.models import (
    Attachment,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)


DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
BLOCKED_UPLOAD_SUFFIXES = {
    ".bat",
    ".cmd",
    ".com",
    ".exe",
    ".html",
    ".htm",
    ".js",
    ".msi",
    ".ps1",
    ".py",
    ".scr",
    ".vbs",
}
MAX_UPLOAD_SIZE = 20 * 1024 * 1024


def normalize_digits(value):
    if value is None:
        return value
    return str(value).translate(DIGIT_TRANSLATION)


def normalize_identifier(value):
    return normalize_digits(value).strip() if value not in (None, "") else ""


def validate_uploaded_file(uploaded_file):
    if uploaded_file.size > MAX_UPLOAD_SIZE:
        raise forms.ValidationError("حجم هر فایل باید حداکثر ۲۰ مگابایت باشد.")
    if Path(uploaded_file.name).suffix.lower() in BLOCKED_UPLOAD_SUFFIXES:
        raise forms.ValidationError("این نوع فایل برای بارگذاری مجاز نیست.")


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if not data:
            return []
        files = data if isinstance(data, (list, tuple)) else [data]
        cleaned_files = []
        errors = []
        for uploaded_file in files:
            try:
                cleaned = super().clean(uploaded_file, initial)
                validate_uploaded_file(cleaned)
                cleaned_files.append(cleaned)
            except forms.ValidationError as exc:
                errors.extend(exc.error_list)
        if errors:
            raise forms.ValidationError(errors)
        return cleaned_files


class PersianDecimalField(forms.DecimalField):
    def to_python(self, value):
        if value in self.empty_values:
            return None
        normalized = normalize_digits(value).strip().replace(",", "").replace("٬", "")
        normalized = normalized.replace("٫", ".")
        try:
            return Decimal(normalized)
        except (InvalidOperation, TypeError, ValueError):
            raise forms.ValidationError("یک عدد معتبر وارد کنید.")


class AuthoringModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        model_fields = {field.name: field for field in self._meta.model._meta.fields}
        for name, form_field in self.fields.items():
            model_field = model_fields.get(name)
            if model_field and (model_field.blank or model_field.null):
                form_field.required = False
            self._style_field(form_field)

    @staticmethod
    def _style_field(field):
        widget = field.widget
        if widget.is_hidden:
            return
        current_class = widget.attrs.get("class", "")
        if isinstance(widget, forms.CheckboxInput):
            css_class = "form-check-input"
        elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
            css_class = "form-select"
        else:
            css_class = "form-control"
        widget.attrs["class"] = f"{current_class} {css_class}".strip()
        if field.required:
            widget.attrs["aria-required"] = "true"
        if isinstance(widget, forms.Textarea):
            widget.attrs.setdefault("rows", 3)

    def full_clean(self):
        super().full_clean()
        for field_name in self.errors:
            field = self.fields.get(field_name)
            if field and not field.widget.is_hidden:
                current_class = field.widget.attrs.get("class", "")
                if "is-invalid" not in current_class:
                    field.widget.attrs["class"] = f"{current_class} is-invalid".strip()


class MemberLinkForm(forms.Form):
    MODE_NEW = "new"
    MODE_EXISTING = "existing"

    member_mode = forms.ChoiceField(
        choices=((MODE_NEW, "ثبت عضو جدید"), (MODE_EXISTING, "انتخاب عضو موجود")),
        initial=MODE_NEW,
        widget=forms.RadioSelect,
        label="روش انتخاب عضو",
    )
    existing_member = forms.ModelChoiceField(
        queryset=Member.objects.none(),
        required=False,
        label="عضو موجود",
        empty_label="عضو را جستجو و انتخاب کنید",
    )
    existing_member_attachments = MultipleFileField(
        required=False,
        label="پیوست‌های هویتی جدید عضو موجود",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["existing_member"].queryset = Member.objects.order_by("last_name", "first_name", "membership_number")
        self.fields["existing_member"].widget.attrs.update(
            {
                "class": "form-select",
                "data-choice": "member",
            }
        )
        self.fields["existing_member_attachments"].widget.attrs["class"] = "form-control"

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("member_mode") == self.MODE_EXISTING and not cleaned_data.get("existing_member"):
            self.add_error("existing_member", "انتخاب عضو موجود الزامی است.")
        return cleaned_data


class MemberAuthoringForm(AuthoringModelForm):
    birth_date = JalaliDateFormField(required=False, label="تاریخ تولد")
    share_amount = PersianDecimalField(max_digits=18, decimal_places=2, required=False, label="میزان سهم")
    attachments = MultipleFileField(required=False, label="پیوست‌های هویتی")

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

    def clean_membership_number(self):
        return normalize_identifier(self.cleaned_data["membership_number"])

    def clean_national_id(self):
        value = normalize_identifier(self.cleaned_data.get("national_id"))
        return value or None

    def clean_birth_certificate_number(self):
        return normalize_identifier(self.cleaned_data.get("birth_certificate_number"))

    def clean_share_amount(self):
        value = self.cleaned_data.get("share_amount")
        if value is not None and value < 0:
            raise forms.ValidationError("میزان سهم نمی‌تواند منفی باشد.")
        return value


class MemberPhoneAuthoringForm(AuthoringModelForm):
    class Meta:
        model = MemberPhone
        fields = ["phone_number", "phone_type"]

    def clean_phone_number(self):
        value = normalize_identifier(self.cleaned_data["phone_number"])
        compact = re.sub(r"[\s()\-]", "", value)
        if not re.fullmatch(r"\+?\d{7,15}", compact):
            raise forms.ValidationError("شماره تماس باید بین ۷ تا ۱۵ رقم باشد.")
        return compact


class ClaimCoreAuthoringForm(AuthoringModelForm):
    allocated_area_sqm = PersianDecimalField(max_digits=18, decimal_places=0, required=False, label="مساحت واگذار شده")
    entitlement_units = PersianDecimalField(max_digits=18, decimal_places=4, required=False, label="تعداد سهم/امتیاز")
    expected_total_price = PersianDecimalField(
        max_digits=18,
        decimal_places=2,
        required=False,
        label="قیمت کل مورد انتظار به تومان",
    )
    attachments = MultipleFileField(required=False, label="پیوست‌های عمومی پرونده")

    class Meta:
        model = OwnershipClaim
        fields = [
            "file_number",
            "land_allocation_reference",
            "primary_evidence_type",
            "allocated_area_sqm",
            "entitlement_units",
            "is_free_buyer",
            "status",
            "expected_total_price",
            "partners",
            "notes",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        partners = OwnershipClaim.objects.select_related("member").order_by("file_number")
        if self.instance and self.instance.pk:
            partners = partners.exclude(pk=self.instance.pk)
        self.fields["partners"].queryset = partners
        self.fields["partners"].widget.attrs["data-choice"] = "partners"

    def clean_file_number(self):
        return normalize_identifier(self.cleaned_data["file_number"])

    def clean_allocated_area_sqm(self):
        value = self.cleaned_data.get("allocated_area_sqm")
        if value is not None and value <= 0:
            raise forms.ValidationError("مساحت باید بزرگ‌تر از صفر باشد.")
        return value

    def clean_entitlement_units(self):
        value = self.cleaned_data.get("entitlement_units")
        if value is not None and value <= 0:
            raise forms.ValidationError("تعداد سهم یا امتیاز باید بزرگ‌تر از صفر باشد.")
        return value

    def clean_expected_total_price(self):
        value = self.cleaned_data.get("expected_total_price")
        if value is not None and value < 0:
            raise forms.ValidationError("قیمت کل نمی‌تواند منفی باشد.")
        return value


class PaymentAuthoringForm(AuthoringModelForm):
    paid_at = JalaliDateFormField(required=False, label="تاریخ پرداخت")
    amount = PersianDecimalField(max_digits=18, decimal_places=0, label="مبلغ به تومان")
    attachments = MultipleFileField(required=False, label="تصاویر رسید پرداخت")

    class Meta:
        model = Payment
        fields = ["paid_at", "amount", "destination_account", "receipt_number", "status", "notes"]

    def clean_amount(self):
        value = self.cleaned_data["amount"]
        if value <= 0:
            raise forms.ValidationError("مبلغ پرداخت باید بزرگ‌تر از صفر باشد.")
        return value

    def clean_receipt_number(self):
        return normalize_identifier(self.cleaned_data.get("receipt_number"))


class DocumentAuthoringForm(AuthoringModelForm):
    enabled = forms.BooleanField(required=False, label="این مدرک در پرونده وجود دارد")
    document_date = JalaliDateFormField(required=False, label="تاریخ مدرک")
    attachments = MultipleFileField(required=False, label="تصاویر و فایل‌های مدرک")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.initial["enabled"] = bool(self.instance and self.instance.pk)
        if not self.is_enabled:
            for field_name, field in self.fields.items():
                if field_name not in {"enabled", "attachments"}:
                    if field.required:
                        field.widget.attrs["data-required-when-enabled"] = "true"
                    field.required = False
                    field.widget.attrs.pop("aria-required", None)
        self.fields["enabled"].widget.attrs["data-document-toggle"] = "true"

    @property
    def is_enabled(self):
        if self.is_bound:
            return self.data.get(self.add_prefix("enabled")) in {"1", "true", "on", "yes"}
        return bool(self.initial.get("enabled"))


class UnionCardAuthoringForm(DocumentAuthoringForm):
    prepaid_amount = PersianDecimalField(max_digits=18, decimal_places=2, required=False, label="مبلغ پیش‌پرداخت به تومان")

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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["card_number"].required = self.is_enabled
        self.fields["card_number"].widget.attrs["data-required-when-enabled"] = "true"

    def clean(self):
        cleaned_data = super().clean()
        amount = cleaned_data.get("prepaid_amount")
        if amount is not None and amount < 0:
            self.add_error("prepaid_amount", "مبلغ پیش‌پرداخت نمی‌تواند منفی باشد.")
        return cleaned_data


class PowerOfAttorneyAuthoringForm(DocumentAuthoringForm):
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


class NotarialTransferDeedAuthoringForm(DocumentAuthoringForm):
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


class RegisteredOwnershipDeedAuthoringForm(DocumentAuthoringForm):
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


MemberPhoneFormSet = inlineformset_factory(
    Member,
    MemberPhone,
    form=MemberPhoneAuthoringForm,
    fields=["phone_number", "phone_type"],
    extra=1,
    can_delete=True,
)

PaymentFormSet = inlineformset_factory(
    OwnershipClaim,
    Payment,
    form=PaymentAuthoringForm,
    fields=["paid_at", "amount", "destination_account", "receipt_number", "status", "notes"],
    extra=1,
    can_delete=True,
)


class AttachmentDeletionForm(forms.Form):
    delete_attachments = forms.ModelMultipleChoiceField(
        queryset=Attachment.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, attachment_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["delete_attachments"].queryset = attachment_queryset or Attachment.objects.none()


DOCUMENT_FORMS = {
    "union_card": ("کارت تعاونی", UnionCardAuthoringForm, "union_card"),
    "power_of_attorney": ("وکالتنامه", PowerOfAttorneyAuthoringForm, "power_of_attorney"),
    "notarial_transfer_deed": ("بنچاق", NotarialTransferDeedAuthoringForm, "notarial_transfer_deed"),
    "registered_ownership_deed": ("سند مالکیت ثبتی", RegisteredOwnershipDeedAuthoringForm, "registered_ownership_deed"),
}


class ClaimAuthoringBundle:
    def __init__(
        self,
        *,
        data=None,
        files=None,
        instance=None,
        initial_member=None,
        attachment_queryset=None,
    ):
        self.instance = instance
        self.is_edit = bool(instance and instance.pk)
        self.data = data
        self.files = files
        self.member_link_form = None

        if self.is_edit:
            member_instance = instance.member
        else:
            member_instance = Member()
            initial = None
            if initial_member:
                initial = {"member_mode": MemberLinkForm.MODE_EXISTING, "existing_member": initial_member}
            self.member_link_form = MemberLinkForm(data=data, prefix="member-link", initial=initial)

        self.member_form = MemberAuthoringForm(data=data, files=files, instance=member_instance, prefix="member")
        self.phone_formset = MemberPhoneFormSet(data=data, files=files, instance=member_instance, prefix="phones")
        self.claim_form = ClaimCoreAuthoringForm(data=data, files=files, instance=instance, prefix="claim")
        self.payment_formset = PaymentFormSet(data=data, files=files, instance=instance, prefix="payments")

        self.document_forms = {}
        for key, (label, form_class, related_name) in DOCUMENT_FORMS.items():
            document_instance = None
            if self.is_edit:
                try:
                    document_instance = getattr(instance, related_name)
                except form_class._meta.model.DoesNotExist:
                    document_instance = None
            self.document_forms[key] = {
                "key": key,
                "label": label,
                "form": form_class(data=data, files=files, instance=document_instance, prefix=key),
            }

        self.attachment_deletion_form = AttachmentDeletionForm(
            data=data,
            prefix="attachments",
            attachment_queryset=attachment_queryset,
        )
        self._is_valid = None

    @property
    def member_mode(self):
        if self.is_edit:
            return "edit"
        if self.member_link_form.is_bound:
            return self.member_link_form.data.get(self.member_link_form.add_prefix("member_mode"), MemberLinkForm.MODE_NEW)
        return self.member_link_form.initial.get("member_mode", MemberLinkForm.MODE_NEW)

    def is_valid(self):
        link_valid = True if self.is_edit else self.member_link_form.is_valid()
        use_new_member = self.is_edit or self.member_mode == MemberLinkForm.MODE_NEW
        member_valid = self.member_form.is_valid() if use_new_member else True
        phones_valid = self.phone_formset.is_valid() if use_new_member else True
        claim_valid = self.claim_form.is_valid()
        payments_valid = self.payment_formset.is_valid()
        attachments_valid = self.attachment_deletion_form.is_valid()
        documents_valid = True
        for document in self.document_forms.values():
            if document["form"].is_enabled:
                documents_valid = document["form"].is_valid() and documents_valid
        self._is_valid = all(
            [
                link_valid,
                member_valid,
                phones_valid,
                claim_valid,
                payments_valid,
                attachments_valid,
                documents_valid,
            ]
        )
        return self._is_valid

    @property
    def active_tab(self):
        if self._is_valid is None:
            return "member"
        if (self.member_link_form and self.member_link_form.errors) or self.member_form.errors or self.phone_formset.errors:
            return "member"
        if self.claim_form.errors:
            return "claim"
        if self.payment_formset.errors or self.payment_formset.non_form_errors():
            return "payments"
        if any(item["form"].errors for item in self.document_forms.values()):
            return "documents"
        return "attachments"


class MemberAuthoringBundle:
    def __init__(self, *, data=None, files=None, attachment_queryset=None):
        self.member_form = MemberAuthoringForm(data=data, files=files, prefix="member")
        self.phone_formset = MemberPhoneFormSet(data=data, files=files, instance=self.member_form.instance, prefix="phones")
        self.attachment_deletion_form = AttachmentDeletionForm(
            data=data,
            prefix="attachments",
            attachment_queryset=attachment_queryset,
        )

    def is_valid(self):
        return all(
            [
                self.member_form.is_valid(),
                self.phone_formset.is_valid(),
                self.attachment_deletion_form.is_valid(),
            ]
        )
