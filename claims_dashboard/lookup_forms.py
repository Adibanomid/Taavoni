import re

from django import forms

from ownership_claims.models import Account, LandAllocationReference, Region


DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def normalize_digits(value):
    return str(value).translate(DIGIT_TRANSLATION) if value not in (None, "") else ""


class VelzonLookupModelForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field.widget, forms.Select):
                field.widget.attrs["class"] = "form-select"
            else:
                field.widget.attrs["class"] = "form-control"
            if field.required:
                field.widget.attrs["aria-required"] = "true"
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs.setdefault("rows", 4)

    def full_clean(self):
        super().full_clean()
        for field_name in self.errors:
            field = self.fields.get(field_name)
            if field:
                current_class = field.widget.attrs.get("class", "")
                if "is-invalid" not in current_class:
                    field.widget.attrs["class"] = f"{current_class} is-invalid".strip()


class AccountManagementForm(VelzonLookupModelForm):
    class Meta:
        model = Account
        fields = (
            "account_name",
            "account_type",
            "bank_name",
            "owner_name",
            "account_number",
            "iban",
            "notes",
        )
        widgets = {
            "account_number": forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off"}),
            "iban": forms.TextInput(attrs={"dir": "ltr", "autocomplete": "off", "placeholder": "IR000000000000000000000000"}),
        }

    def _exclude_current(self, queryset):
        if self.instance and self.instance.pk:
            return queryset.exclude(pk=self.instance.pk)
        return queryset

    def clean_account_name(self):
        return self.cleaned_data["account_name"].strip()

    def clean_bank_name(self):
        return self.cleaned_data.get("bank_name", "").strip()

    def clean_owner_name(self):
        return self.cleaned_data.get("owner_name", "").strip()

    def clean_account_number(self):
        value = re.sub(r"\s+", "", normalize_digits(self.cleaned_data.get("account_number"))).strip()
        if value and self._exclude_current(Account.objects.filter(account_number__iexact=value)).exists():
            raise forms.ValidationError("حساب دیگری با این شماره حساب ثبت شده است.")
        return value

    def clean_iban(self):
        value = re.sub(r"[\s-]+", "", normalize_digits(self.cleaned_data.get("iban"))).upper()
        if value and not re.fullmatch(r"[A-Z0-9]{8,34}", value):
            raise forms.ValidationError("شماره شبا باید بین ۸ تا ۳۴ نویسه انگلیسی و عددی باشد.")
        if value.startswith("IR") and len(value) != 26:
            raise forms.ValidationError("شماره شبای ایران باید با IR شروع شود و ۲۶ نویسه داشته باشد.")
        if value and self._exclude_current(Account.objects.filter(iban__iexact=value)).exists():
            raise forms.ValidationError("حساب دیگری با این شماره شبا ثبت شده است.")
        return value

    def clean(self):
        cleaned_data = super().clean()
        if not cleaned_data.get("account_number") and not cleaned_data.get("iban"):
            raise forms.ValidationError("حداقل شماره حساب یا شماره شبا را وارد کنید.")
        return cleaned_data


class AllocationReferenceManagementForm(VelzonLookupModelForm):
    class Meta:
        model = LandAllocationReference
        fields = ("code", "description")

    def clean_code(self):
        value = " ".join(normalize_digits(self.cleaned_data["code"]).split())
        queryset = LandAllocationReference.objects.filter(code__iexact=value)
        if self.instance and self.instance.pk:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise forms.ValidationError("این منشاء تفویض وکالت قبلاً ثبت شده است.")
        return value

    def clean_description(self):
        return self.cleaned_data.get("description", "").strip()


class RegionManagementForm(VelzonLookupModelForm):
    class Meta:
        model = Region
        fields = ("name",)

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].replace("ي", "ی").replace("ك", "ک").split())
        if name == "-":
            raise forms.ValidationError("برای بدون منطقه، گزینه خالی را در فرم عضویت انتخاب کنید.")
        if Region.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("این منطقه قبلاً ثبت شده است.")
        return name
