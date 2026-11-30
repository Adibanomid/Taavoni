from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from django import forms
from django.forms import inlineformset_factory
from django.forms.models import BaseInlineFormSet

from ownership_claims.jalali import JalaliDateFormField
from ownership_claims.models import (
    ClaimMembership,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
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

# The POA chain's first link is always granted by the union itself -- see
# project_reports/prompts/phase_2_5.md point 1. Enforced server-side
# (in PowerOfAttorneyChainFormSet.clean) regardless of what the client posts,
# since this one rule needs no other form's data to check.
COOPERATIVE_UNION_NAME = "شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران"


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


class YesNoRadioField(forms.TypedChoiceField):
    """A yes/no choice rendered as two ordinary radio inputs (بله / خیر) that
    post "True" / "False" under the model field's own name. Used for the
    claim-level flags on the create page instead of a switch or a button
    toggle; an omitted value means "no"."""

    def __init__(self, **kwargs):
        kwargs.setdefault("choices", ((True, "بله"), (False, "خیر")))
        kwargs.setdefault("coerce", lambda value: str(value) == "True")
        kwargs.setdefault("empty_value", False)
        kwargs.setdefault("widget", forms.RadioSelect)
        kwargs.setdefault("required", False)
        kwargs.setdefault("initial", False)
        super().__init__(**kwargs)


class AuthoringModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        model_fields = {field.name: field for field in self._meta.model._meta.fields}
        for name, form_field in self.fields.items():
            model_field = model_fields.get(name)
            if name == "region":
                form_field.empty_label = "-"
            if model_field and (model_field.blank or model_field.null):
                form_field.required = False
            self._style_field(form_field)

    @staticmethod
    def _style_field(field):
        widget = field.widget
        if widget.is_hidden:
            return
        current_class = widget.attrs.get("class", "")
        if isinstance(widget, (forms.CheckboxInput, forms.RadioSelect)):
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
        choices=((MODE_NEW, "ثبت شخص جدید"), (MODE_EXISTING, "انتخاب شخص موجود")),
        initial=MODE_NEW,
        widget=forms.RadioSelect,
        label="روش انتخاب شخص",
    )
    existing_member = forms.ModelChoiceField(
        queryset=Member.objects.none(),
        required=False,
        label="شخص موجود",
        empty_label="شخص را جستجو و انتخاب کنید",
    )
    existing_member_attachments = MultipleFileField(
        required=False,
        label="پیوست‌های هویتی جدید شخص موجود",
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
            self.add_error("existing_member", "انتخاب شخص موجود الزامی است.")
        return cleaned_data


class PrimaryShareForm(forms.Form):
    share = PersianDecimalField(
        max_digits=5,
        decimal_places=4,
        label="سهم این شخص در عضویت",
        initial=Decimal("1"),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["share"].widget.attrs["class"] = "form-control"

    def clean_share(self):
        value = self.cleaned_data.get("share")
        if value is not None and (value < 0 or value > 1):
            raise forms.ValidationError("سهم باید عددی بین ۰ تا ۱ باشد.")
        return value


class MemberAuthoringForm(AuthoringModelForm):
    birth_date = JalaliDateFormField(required=False, label="تاریخ تولد")
    attachments = MultipleFileField(required=False, label="پیوست‌های هویتی")

    class Meta:
        model = Member
        fields = [
            "membership_number",
            "first_name",
            "last_name",
            "father_name",
            "birth_certificate_number",
            "national_id",
            "birth_date",
            "address",
            "photo",
        ]

    def clean_membership_number(self):
        return normalize_identifier(self.cleaned_data["membership_number"])

    def clean_national_id(self):
        value = normalize_identifier(self.cleaned_data.get("national_id"))
        return value or None

    def clean_birth_certificate_number(self):
        return normalize_identifier(self.cleaned_data.get("birth_certificate_number"))


class PartnerMemberForm(MemberAuthoringForm):
    """MemberAuthoringForm without the internal person identifier. On the
    create page every partner is entered through this form; the identifier
    ("شناسه داخلی شخص") is generated server-side from the claim's file number
    when the person is saved (see authoring_services._unique_membership_number),
    so several brand-new people can be created in one claim without colliding."""

    class Meta(MemberAuthoringForm.Meta):
        fields = [name for name in MemberAuthoringForm.Meta.fields if name != "membership_number"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The create page shows the address as a single-line box.
        self.fields["address"].widget.attrs["rows"] = 1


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


class ClaimMembershipAuthoringForm(AuthoringModelForm):
    share = PersianDecimalField(max_digits=5, decimal_places=4, label="سهم")

    class Meta:
        model = ClaimMembership
        fields = ["member", "share"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["member"].queryset = Member.objects.order_by("last_name", "first_name", "membership_number")
        self.fields["member"].empty_label = "شخص را انتخاب کنید"
        self.fields["member"].widget.attrs["data-choice"] = "member"

    def clean_share(self):
        value = self.cleaned_data.get("share")
        if value is not None and (value < 0 or value > 1):
            raise forms.ValidationError("سهم باید عددی بین ۰ تا ۱ باشد.")
        return value


def extra_membership_formset_factory(exclude_pk=None):
    class ExtraMembershipFormSet(BaseInlineFormSet):
        def get_queryset(self):
            queryset = super().get_queryset()
            if exclude_pk:
                queryset = queryset.exclude(pk=exclude_pk)
            return queryset

    return inlineformset_factory(
        OwnershipClaim,
        ClaimMembership,
        form=ClaimMembershipAuthoringForm,
        formset=ExtraMembershipFormSet,
        fields=["member", "share"],
        extra=1,
        can_delete=True,
    )


class ClaimCoreAuthoringForm(AuthoringModelForm):
    allocated_area_sqm = PersianDecimalField(max_digits=18, decimal_places=0, required=False, label="مساحت واگذار شده")
    expected_total_price = PersianDecimalField(
        max_digits=18,
        decimal_places=2,
        required=False,
        label="قیمت کل مورد انتظار به ریال",
    )
    is_primary_member = YesNoRadioField(label="عضو اصلی")
    is_ministry_list_member = YesNoRadioField(label="عضو لیست وزارت تعاون")
    attachments = MultipleFileField(required=False, label="پیوست‌های عمومی عضویت")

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

    def clean_file_number(self):
        return int(self.cleaned_data["file_number"])

    def clean_allocated_area_sqm(self):
        value = self.cleaned_data.get("allocated_area_sqm")
        if value is not None and value <= 0:
            raise forms.ValidationError("مساحت باید بزرگ‌تر از صفر باشد.")
        return value

    def clean_expected_total_price(self):
        value = self.cleaned_data.get("expected_total_price")
        if value is not None and value < 0:
            raise forms.ValidationError("قیمت کل نمی‌تواند منفی باشد.")
        return value


class GroupedMoneyInput(forms.TextInput):
    def format_value(self, value):
        if value in (None, ""):
            return ""
        normalized = normalize_digits(value).replace(",", "").replace("٬", "")
        try:
            number = Decimal(normalized)
            if number.is_finite() and number == number.to_integral_value():
                return format(number, ",.0f")
        except InvalidOperation:
            pass
        return value


class PaymentAuthoringForm(AuthoringModelForm):
    paid_at = JalaliDateFormField(required=False, label="تاریخ واریز")
    amount = PersianDecimalField(max_digits=18, decimal_places=0, label="مبلغ به ریال", widget=GroupedMoneyInput)
    attachments = MultipleFileField(required=False, label="تصاویر رسید واریز")

    class Meta:
        model = Payment
        fields = ["receipt_number", "amount", "paid_at", "destination_account", "payment_method", "status", "deposit_location", "payer_name", "financial_document_number", "financial_document_year"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["amount"].widget.attrs.update({"data-money-input": "", "inputmode": "numeric"})
        self.fields["payer_name"].widget.attrs["data-payer-name"] = ""
        self.default_payer_name = ""
        if self.instance.claim_id:
            membership = self.instance.claim.claim_memberships.select_related("member").order_by("pk").first()
            if membership:
                self.default_payer_name = membership.member.full_name
        if self.is_bound:
            if self.data.get("partner-0-link-member_mode") == "existing":
                try:
                    member = Member.objects.filter(pk=self.data.get("partner-0-link-existing_member")).first()
                except (TypeError, ValueError):
                    member = None
                if member:
                    self.default_payer_name = member.full_name
            else:
                first = self.data.get("partner-0-member-first_name", self.data.get("member-first_name", ""))
                last = self.data.get("partner-0-member-last_name", self.data.get("member-last_name", ""))
                if first or last:
                    self.default_payer_name = f"{first} {last}".strip()
        if not self.is_bound and not self.instance.payer_name:
            self.initial["payer_name"] = self.default_payer_name
        self.fields["payer_name"].widget.attrs["data-payer-suggested"] = (
            "true" if not self.is_bound and not self.instance.payer_name else "false"
        )

    BLANK_CHECK_FIELDS = ("paid_at", "amount", "destination_account", "receipt_number", "payment_method", "deposit_location", "financial_document_number", "financial_document_year")

    def suggested_payer_name(self):
        # Inline formsets assign the parent FK after constructing each form.
        if not self.default_payer_name and self.instance.claim_id:
            membership = self.instance.claim.claim_memberships.select_related("member").order_by("pk").first()
            if membership:
                self.default_payer_name = membership.member.full_name
        return self.default_payer_name

    def has_changed(self):
        """A new payment row counts only when something was typed or chosen,
        so the blank row shown by default is ignored on save (like the blank
        phone row)."""
        if self.instance.pk:
            return super().has_changed()
        for name in self.BLANK_CHECK_FIELDS:
            if str(self.data.get(self.add_prefix(name)) or "").strip():
                return True
        status = self.data.get(self.add_prefix("status"))
        if status and status != Payment.Status.PENDING:
            return True
        payer = (self.data.get(self.add_prefix("payer_name")) or "").strip()
        if payer and payer != self.suggested_payer_name():
            return True
        files = self.files
        getlist = getattr(files, "getlist", None)
        uploaded = getlist(self.add_prefix("attachments")) if getlist else files.get(self.add_prefix("attachments"))
        return bool(uploaded)

    def clean_amount(self):
        value = self.cleaned_data["amount"]
        if value <= 0:
            raise forms.ValidationError("مبلغ واریز باید بزرگ‌تر از صفر باشد.")
        return value

    def clean_receipt_number(self):
        return normalize_identifier(self.cleaned_data.get("receipt_number"))

    def clean_status(self):
        return self.cleaned_data.get("status") or Payment.Status.PENDING

    def clean_financial_document_number(self):
        return normalize_identifier(self.cleaned_data.get("financial_document_number"))

    def clean_financial_document_year(self):
        return normalize_identifier(self.cleaned_data.get("financial_document_year"))

    def clean_payer_name(self):
        if self.add_prefix("payer_name") not in self.data:
            return self.suggested_payer_name()
        return self.cleaned_data.get("payer_name", "")


class NotarialTransferDeedRowForm(AuthoringModelForm):
    """One بنچاق of a membership. Its registered ownership deeds are a nested
    formset (`registered_formset`) attached by BaseNotarialDeedFormSet.add_fields."""

    date = JalaliDateFormField(required=False, label="تاریخ")
    attachments = MultipleFileField(required=False, label="تصاویر و فایل‌های بنچاق")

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

    def has_changed(self):
        nested = getattr(self, "registered_formset", None)
        return super().has_changed() or bool(nested is not None and nested.has_changed())


class PowerOfAttorneyRowForm(AuthoringModelForm):
    date = JalaliDateFormField(required=False, label="تاریخ")
    attachments = MultipleFileField(required=False, label="تصاویر و فایل‌های وکالتنامه")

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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The model allows a blank وکیل (older rows), but the form requires it.
        self.fields["attorney_name"].required = True
        self.fields["attorney_name"].widget.attrs["aria-required"] = "true"


REGISTERED_DEED_FIELDS = [
    "ownership_booklet_number", "registration_number", "registry_book_number", "registry_page_number",
    "registered_owner_name", "date", "based_on_notary_office_number",
]


class RegisteredOwnershipDeedRowForm(AuthoringModelForm):
    date = JalaliDateFormField(required=False, label="تاریخ")
    attachments = MultipleFileField(required=False, label="تصاویر و فایل‌های سند مالکیت ثبتی")

    class Meta:
        model = RegisteredOwnershipDeed
        fields = REGISTERED_DEED_FIELDS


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
    fields=PaymentAuthoringForm._meta.fields,
    extra=1,
    can_delete=True,
)

class PowerOfAttorneyChainFormSet(BaseInlineFormSet):
    """Keeps the power-of-attorney chain chronologically sane: each POA
    (ordered by its `sequence`, which the create-page JS keeps in sync with
    the row order the person sees) must be dated after the one before it
    when both dates are known. Rows left blank are skipped rather than
    blocked, since a POA may not have its date recorded yet."""

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        rows = []
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            sequence = form.cleaned_data.get("sequence")
            document_date = form.cleaned_data.get("date")
            if sequence is not None:
                rows.append((sequence, document_date, form))

        rows.sort(key=lambda row: row[0])

        if rows:
            first_form = rows[0][2]
            if first_form.cleaned_data.get("principal_name") != COOPERATIVE_UNION_NAME:
                first_form.cleaned_data["principal_name"] = COOPERATIVE_UNION_NAME
                first_form.instance.principal_name = COOPERATIVE_UNION_NAME

        previous_date = None
        for sequence, document_date, form in rows:
            if document_date and previous_date and document_date <= previous_date:
                form.add_error(
                    "date",
                    "تاریخ این وکالتنامه باید جدیدتر از وکالتنامهٔ قبلی در زنجیره باشد.",
                )
            if document_date:
                previous_date = document_date


POA_FORM_FIELDS = [
    "sequence",
    "principal_name",
    "attorney_name",
    "poa_number",
    "poa_serial",
    "notary_office_number",
    "notary_city",
    "date",
]

PowerOfAttorneyFormSet = inlineformset_factory(
    OwnershipClaim,
    PowerOfAttorney,
    form=PowerOfAttorneyRowForm,
    formset=PowerOfAttorneyChainFormSet,
    fields=POA_FORM_FIELDS,
    extra=1,
    can_delete=True,
)

CreatePagePowerOfAttorneyFormSet = inlineformset_factory(
    OwnershipClaim,
    PowerOfAttorney,
    form=PowerOfAttorneyRowForm,
    formset=PowerOfAttorneyChainFormSet,
    fields=POA_FORM_FIELDS,
    extra=0,
    can_delete=True,
)

# Registered ownership deeds hang off a بنچاق, so they are the *inner* formset
# of the بنچاق formset below. Both start with no rows and rows are added with
# their buttons.
RegisteredOwnershipDeedFormSet = inlineformset_factory(
    NotarialTransferDeed,
    RegisteredOwnershipDeed,
    form=RegisteredOwnershipDeedRowForm,
    fields=REGISTERED_DEED_FIELDS,
    extra=0,
    can_delete=True,
)

# Placeholder the browser replaces with the new بنچاق's index when it adds a
# بنچاق row (the inner formset's own "__prefix__" must survive until the user
# adds a registered deed inside that row).
NESTED_PREFIX_PLACEHOLDER = "__ntd__"


class BaseNotarialDeedFormSet(BaseInlineFormSet):
    """The بنچاق rows of a membership, each carrying its own nested formset of
    registered ownership deeds (`form.registered_formset`)."""

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if index is None:
            nested_prefix = f"{self.prefix}-{NESTED_PREFIX_PLACEHOLDER}-rod"
        else:
            nested_prefix = f"{form.prefix}-rod"
        # The blank template row (index None) is never posted: keep its nested
        # formset unbound so it does not report a missing management form.
        bound = self.is_bound and index is not None
        form.registered_formset = RegisteredOwnershipDeedFormSet(
            data=self.data if bound else None,
            files=self.files if bound else None,
            instance=form.instance,
            prefix=nested_prefix,
        )

    def live_forms(self):
        return [form for form in self.forms if not (self.can_delete and self._should_delete_form(form))]

    def is_valid(self):
        valid = super().is_valid()
        if not self.is_bound:
            return valid
        for form in self.live_forms():
            if not form.has_changed():
                continue
            valid = form.registered_formset.is_valid() and valid
        return valid

    @property
    def has_any_errors(self):
        if any(self.errors) or self.non_form_errors():
            return True
        for form in self.forms:
            nested = form.registered_formset
            if any(nested.errors) or nested.non_form_errors():
                return True
        return False


NotarialDeedFormSet = inlineformset_factory(
    OwnershipClaim,
    NotarialTransferDeed,
    form=NotarialTransferDeedRowForm,
    formset=BaseNotarialDeedFormSet,
    fields=NotarialTransferDeedRowForm._meta.fields,
    extra=0,
    can_delete=True,
)


class AttachmentDeletionForm(forms.Form):
    delete_attachments = forms.MultipleChoiceField(required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args, attachment_queryset=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.attachments = {item.selection_key: item for item in attachment_queryset or []}
        self.fields["delete_attachments"].choices = [(key, str(item)) for key, item in self.attachments.items()]

    def clean_delete_attachments(self):
        return [self.attachments[key] for key in self.cleaned_data["delete_attachments"]]


PARTNER_PREFIX = "partner"
PARTNER_TOTAL_FIELD = "partners-TOTAL_FORMS"
MAX_PARTNERS = 50
TRUE_VALUES = {"1", "true", "on", "yes"}


def member_is_owned_by_claim(member, claim):
    """True when the person was entered inside this (draft) claim: created
    after the claim itself (the claim row is always saved before its people)
    and linked to no other claim. Editing such a person here cannot silently
    change another membership file, and people that were picked with
    "انتخاب شخص موجود" (created earlier) keep coming back as existing picks."""
    if not member or not member.pk or not claim or not claim.pk:
        return False
    # In a draft, a person created before the claim was picked with "انتخاب شخص
    # موجود". Once the claim is past the draft stage (edit page) every person
    # that belongs to this claim alone is editable in place.
    is_draft = claim.status == OwnershipClaimStatus.INCOMPLETE
    if is_draft and member.created_at and claim.created_at and member.created_at < claim.created_at:
        return False
    claim_ids = list(member.ownership_claims.values_list("pk", flat=True)[:2])
    return claim_ids == [claim.pk]


class PartnerEntry:
    """One "شخص شریک" block on the create page. Every partner -- including the
    first, unremovable one -- has the same parts: the new/existing choice, the
    existing-person selector, the full new-person form with its own phone
    numbers and identity attachments, and this person's share in the claim.

    `owned_member` is a person already saved in this draft claim (and in no
    other claim); choosing "ثبت شخص جدید" for such an entry edits that person
    instead of creating another one, so resuming a draft never duplicates the
    people it already holds."""

    def __init__(self, index, *, data=None, files=None, claim=None, owned_member=None,
                 initial_mode=None, initial_member=None, initial_share=None):
        self.index = index
        self.prefix = f"{PARTNER_PREFIX}-{index}"
        self.is_first = index == 0
        self.claim = claim
        self.is_bound = data is not None

        if self.is_bound:
            owned_member = None
            owned_pk = data.get(f"{self.prefix}-owned_member")
            if owned_pk and claim is not None and claim.pk:
                candidate = Member.objects.filter(pk=owned_pk).first()
                if member_is_owned_by_claim(candidate, claim):
                    owned_member = candidate
        self.owned_member = owned_member

        link_initial = {"member_mode": initial_mode or MemberLinkForm.MODE_NEW}
        if initial_member is not None:
            link_initial["existing_member"] = initial_member
        self.link_form = MemberLinkForm(data=data, files=files, prefix=f"{self.prefix}-link", initial=link_initial)

        member_instance = owned_member or Member()
        self.member_form = PartnerMemberForm(data=data, files=files, instance=member_instance, prefix=f"{self.prefix}-member")
        self.phone_formset = MemberPhoneFormSet(
            data=data, files=files, instance=member_instance, prefix=f"{self.prefix}-phones"
        )
        self.share_form = PrimaryShareForm(
            data=data,
            prefix=f"{self.prefix}-share",
            initial={"share": initial_share},
        )
        self.phone_formset_prefix = f"{self.prefix}-phones"

    @property
    def is_deleted(self):
        if self.is_first or not self.is_bound:
            return False
        return self.link_form.data.get(f"{self.prefix}-DELETE") in TRUE_VALUES

    @property
    def mode(self):
        if self.is_bound:
            value = self.link_form.data.get(self.link_form.add_prefix("member_mode"))
            return value if value in {MemberLinkForm.MODE_NEW, MemberLinkForm.MODE_EXISTING} else MemberLinkForm.MODE_NEW
        return self.link_form.initial.get("member_mode", MemberLinkForm.MODE_NEW)

    @property
    def number(self):
        return self.index + 1 if isinstance(self.index, int) else ""

    def is_valid(self):
        link_valid = self.link_form.is_valid()
        if self.mode == MemberLinkForm.MODE_NEW:
            member_valid = self.member_form.is_valid()
            phones_valid = self.phone_formset.is_valid()
        else:
            member_valid = phones_valid = True
        share_valid = self.share_form.is_valid()
        return all([link_valid, member_valid, phones_valid, share_valid])

    @property
    def has_errors(self):
        if self.link_form.errors or self.share_form.errors:
            return True
        if self.mode == MemberLinkForm.MODE_NEW:
            return bool(self.member_form.errors or any(self.phone_formset.errors) or self.phone_formset.non_form_errors())
        return False

    @property
    def selected_member(self):
        if self.mode == MemberLinkForm.MODE_EXISTING:
            return self.link_form.cleaned_data.get("existing_member")
        return self.owned_member

    @property
    def share(self):
        return self.share_form.cleaned_data.get("share") or Decimal("0")


class PartnerEntries:
    """All partner entries of the create page plus the shared checks that need
    every entry at once (exactly-1 share total, no person listed twice)."""

    def __init__(self, *, data=None, files=None, claim=None, initial_member=None):
        self.claim = claim
        self.data = data
        if data is not None:
            try:
                total = int(data.get(PARTNER_TOTAL_FIELD) or 1)
            except (TypeError, ValueError):
                total = 1
            total = max(1, min(total, MAX_PARTNERS))
            self.entries = [PartnerEntry(i, data=data, files=files, claim=claim) for i in range(total)]
        elif claim is not None and claim.pk:
            memberships = list(claim.claim_memberships.select_related("member").order_by("pk"))
            self.entries = []
            for i, membership in enumerate(memberships):
                member = membership.member
                if member_is_owned_by_claim(member, claim):
                    entry = PartnerEntry(i, claim=claim, owned_member=member, initial_share=membership.share)
                else:
                    entry = PartnerEntry(
                        i,
                        claim=claim,
                        initial_mode=MemberLinkForm.MODE_EXISTING,
                        initial_member=member,
                        initial_share=membership.share,
                    )
                self.entries.append(entry)
            if not self.entries:
                self.entries = [PartnerEntry(0, claim=claim, initial_share=Decimal("1"))]
        else:
            first = PartnerEntry(
                0,
                initial_mode=MemberLinkForm.MODE_EXISTING if initial_member else MemberLinkForm.MODE_NEW,
                initial_member=initial_member,
                initial_share=Decimal("1"),
            )
            self.entries = [first]
        self.empty_entry = PartnerEntry("__partner__")
        self.non_entry_errors = []

    @property
    def total_forms(self):
        return len(self.entries)

    @property
    def active(self):
        return [entry for entry in self.entries if not entry.is_deleted]

    def is_valid(self):
        entries_valid = True
        for entry in self.active:
            entries_valid = entry.is_valid() and entries_valid
        if not entries_valid:
            return False

        valid = True
        seen_members = {}
        seen_national_ids = {}
        for entry in self.active:
            member = entry.selected_member
            if entry.mode == MemberLinkForm.MODE_EXISTING and member is not None:
                if member.pk in seen_members:
                    entry.link_form.add_error("existing_member", "این شخص قبلاً به‌عنوان شریک دیگری در همین عضویت انتخاب شده است.")
                    valid = False
                seen_members.setdefault(member.pk, entry)
            elif entry.mode == MemberLinkForm.MODE_NEW:
                if member is not None:
                    seen_members.setdefault(member.pk, entry)
                national_id = entry.member_form.cleaned_data.get("national_id")
                if national_id:
                    if national_id in seen_national_ids:
                        entry.member_form.add_error("national_id", "این کد ملی برای شریک دیگری در همین عضویت هم وارد شده است.")
                        valid = False
                    seen_national_ids.setdefault(national_id, entry)

        total = sum((entry.share for entry in self.active), Decimal("0"))
        if total > Decimal("1.0001") or total < Decimal("0.9999"):
            self.entries[0].share_form.add_error(
                "share", "مجموع سهم تمام اشخاص این عضویت باید دقیقاً برابر ۱ باشد."
            )
            valid = False
        return valid

    @property
    def has_errors(self):
        return any(entry.has_errors for entry in self.active)


class ClaimAuthoringBundle:
    def __init__(
        self,
        *,
        data=None,
        files=None,
        instance=None,
        initial_member=None,
        attachment_queryset=None,
        partner_mode=False,
    ):
        self.instance = instance
        self.is_edit = bool(instance and instance.pk)
        self.partner_mode = partner_mode
        self.data = data
        self.files = files
        self.member_link_form = None
        self.primary_membership = None
        self.partners = None

        if partner_mode:
            # Create page (new claim or resumed draft): every person is a
            # "شخص شریک" entry -- see PartnerEntries above. The single
            # primary-member forms and the extra-membership formset used by
            # the edit page are not built at all in this mode.
            self.partners = PartnerEntries(data=data, files=files, claim=instance, initial_member=initial_member)
            self.member_form = None
            self.phone_formset = None
            self.primary_share_form = None
            self.membership_formset = None
        elif self.is_edit:
            self.primary_membership = (
                instance.claim_memberships.select_related("member").order_by("pk").first()
            )
            member_instance = self.primary_membership.member if self.primary_membership else Member()
        else:
            member_instance = Member()
            initial = None
            if initial_member:
                initial = {"member_mode": MemberLinkForm.MODE_EXISTING, "existing_member": initial_member}
            self.member_link_form = MemberLinkForm(data=data, prefix="member-link", initial=initial)

        if not partner_mode:
            self.member_form = MemberAuthoringForm(data=data, files=files, instance=member_instance, prefix="member")
            self.phone_formset = MemberPhoneFormSet(data=data, files=files, instance=member_instance, prefix="phones")
            self.primary_share_form = PrimaryShareForm(
                data=data,
                prefix="primary-share",
                initial={"share": self.primary_membership.share if self.primary_membership else Decimal("1")},
            )
            membership_formset_class = extra_membership_formset_factory(
                exclude_pk=self.primary_membership.pk if self.primary_membership else None
            )
            self.membership_formset = membership_formset_class(data=data, files=files, instance=instance, prefix="memberships")

        self.claim_form = ClaimCoreAuthoringForm(data=data, files=files, instance=instance, prefix="claim")

        self.payment_formset = PaymentFormSet(data=data, files=files, instance=instance, prefix="payments")
        # On the create page POAs and registered deeds start with no rows and
        # are added with their buttons (phase_2_4/2_5). A pre-rendered blank
        # POA row would be auto-filled by the chain script (sequence + union
        # name), count as "changed" and block every save without a POA.
        poa_formset_class = CreatePagePowerOfAttorneyFormSet if partner_mode else PowerOfAttorneyFormSet
        self.poa_formset = poa_formset_class(data=data, files=files, instance=instance, prefix="poa")
        self.deed_formset = NotarialDeedFormSet(data=data, files=files, instance=instance, prefix="deed")

        self.attachment_deletion_form = AttachmentDeletionForm(
            data=data,
            prefix="attachments",
            attachment_queryset=attachment_queryset,
        )
        self._is_valid = None

    @property
    def member_mode(self):
        if self.partner_mode:
            return None
        if self.is_edit:
            return "edit"
        if self.member_link_form.is_bound:
            return self.member_link_form.data.get(self.member_link_form.add_prefix("member_mode"), MemberLinkForm.MODE_NEW)
        return self.member_link_form.initial.get("member_mode", MemberLinkForm.MODE_NEW)

    def _total_share(self):
        total = self.primary_share_form.cleaned_data.get("share") or Decimal("0")
        for form in self.membership_formset.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE"):
                continue
            total += form.cleaned_data.get("share") or Decimal("0")
        return total

    def is_valid(self):
        if self.partner_mode:
            return self._is_valid_partner_mode()
        link_valid = True if self.is_edit else self.member_link_form.is_valid()
        use_new_member = self.is_edit or self.member_mode == MemberLinkForm.MODE_NEW
        member_valid = self.member_form.is_valid() if use_new_member else True
        phones_valid = self.phone_formset.is_valid() if use_new_member else True
        primary_share_valid = self.primary_share_form.is_valid()
        claim_valid = self.claim_form.is_valid()
        membership_valid = self.membership_formset.is_valid()
        payments_valid = self.payment_formset.is_valid()
        poa_valid = self.poa_formset.is_valid()
        deeds_valid = self.deed_formset.is_valid()
        attachments_valid = self.attachment_deletion_form.is_valid()

        share_total_valid = True
        if primary_share_valid and membership_valid:
            total_share = self._total_share()
            if total_share > Decimal("1.0001") or total_share < Decimal("0.9999"):
                self.primary_share_form.add_error(
                    "share", "مجموع سهم تمام اشخاص این عضویت باید دقیقاً برابر ۱ باشد."
                )
                share_total_valid = False

        self._is_valid = all(
            [
                link_valid,
                member_valid,
                phones_valid,
                primary_share_valid,
                claim_valid,
                membership_valid,
                payments_valid,
                poa_valid,
                deeds_valid,
                attachments_valid,
                share_total_valid,
            ]
        )
        return self._is_valid

    def _common_forms_valid(self):
        claim_valid = self.claim_form.is_valid()
        payments_valid = self.payment_formset.is_valid()
        poa_valid = self.poa_formset.is_valid()
        deeds_valid = self.deed_formset.is_valid()
        attachments_valid = self.attachment_deletion_form.is_valid()
        return all([claim_valid, payments_valid, poa_valid, deeds_valid, attachments_valid])

    def _is_valid_partner_mode(self):
        partners_valid = self.partners.is_valid()
        common_valid = self._common_forms_valid()
        self._is_valid = partners_valid and common_valid
        return self._is_valid

    @property
    def active_tab(self):
        if self._is_valid is None:
            return "member"
        if self.partner_mode:
            if self.partners.has_errors:
                return "member"
            if self.claim_form.errors:
                return "claim"
            if self.payment_formset.errors or self.payment_formset.non_form_errors():
                return "payments"
            return "documents"
        if (self.member_link_form and self.member_link_form.errors) or self.member_form.errors or self.phone_formset.errors or self.primary_share_form.errors:
            return "member"
        if self.claim_form.errors or self.membership_formset.errors or self.membership_formset.non_form_errors():
            return "claim"
        if self.payment_formset.errors or self.payment_formset.non_form_errors():
            return "payments"
        if self.poa_formset.errors or self.deed_formset.has_any_errors:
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
