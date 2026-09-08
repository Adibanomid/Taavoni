from pathlib import Path

from django import forms

from ownership_claims.models import Account


MAX_IMPORT_SIZE = 25 * 1024 * 1024


class ExcelImportUploadForm(forms.Form):
    workbook = forms.FileField(
        label="فایل اکسل",
        help_text="فقط فایل XLSX تا حجم ۲۵ مگابایت",
        widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".xlsx"}),
    )
    sheet_name = forms.CharField(
        label="نام برگه",
        required=False,
        help_text="در صورت خالی بودن، اولین برگه خوانده می‌شود.",
        widget=forms.TextInput(attrs={"class": "form-control", "placeholder": "Sheet1"}),
    )
    source_key = forms.CharField(
        label="شناسه منبع",
        required=False,
        max_length=40,
        help_text="برای ساخت شماره پرونده‌های پایدار؛ در صورت خالی بودن نام فایل استفاده می‌شود.",
        widget=forms.TextInput(attrs={"class": "form-control", "dir": "ltr", "placeholder": "COMPANY-2026"}),
    )
    default_account = forms.ModelChoiceField(
        label="حساب مقصد همه پرداخت‌ها",
        required=False,
        queryset=Account.objects.none(),
        help_text="اگر همه اقساط متعلق به یک حساب هستند، آن را انتخاب کنید.",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    union_account = forms.ModelChoiceField(
        label="حساب تعاونی",
        required=False,
        queryset=Account.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    development_account = forms.ModelChoiceField(
        label="حساب شرکت عمران",
        required=False,
        queryset=Account.objects.none(),
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    allow_unknown_accounts = forms.BooleanField(
        label="اجازه ثبت آزمایشی پرداخت با حساب مقصد نامشخص",
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    allow_demo_data = forms.BooleanField(
        label="حالت ارائه هیئت‌مدیره: ورود در کنار داده‌های ساختگی",
        required=False,
        help_text="هویت‌های واقعی و ساختگی ادغام نمی‌شوند و برخورد نام با عضو DEMO فقط هشدار خواهد بود.",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        accounts = Account.objects.order_by("account_name", "pk")
        for field_name in ("default_account", "union_account", "development_account"):
            self.fields[field_name].queryset = accounts
            self.fields[field_name].empty_label = "انتخاب نشده"

    def clean_workbook(self):
        workbook = self.cleaned_data["workbook"]
        if Path(workbook.name).suffix.lower() != ".xlsx":
            raise forms.ValidationError("فایل ورودی باید با فرمت XLSX باشد.")
        if workbook.size > MAX_IMPORT_SIZE:
            raise forms.ValidationError("حجم فایل اکسل نباید بیشتر از ۲۵ مگابایت باشد.")
        return workbook

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("default_account") and (
            cleaned_data.get("union_account") or cleaned_data.get("development_account")
        ):
            raise forms.ValidationError(
                "حساب مقصد عمومی را هم‌زمان با حساب‌های تفکیکی تعاونی و شرکت عمران انتخاب نکنید."
            )
        return cleaned_data

    def importer_options(self):
        return {
            "sheet_name": self.cleaned_data.get("sheet_name") or None,
            "source_key": self.cleaned_data.get("source_key") or None,
            "default_account_id": getattr(self.cleaned_data.get("default_account"), "pk", None),
            "union_account_id": getattr(self.cleaned_data.get("union_account"), "pk", None),
            "development_account_id": getattr(self.cleaned_data.get("development_account"), "pk", None),
            "allow_unknown_accounts": self.cleaned_data.get("allow_unknown_accounts", False),
            "allow_demo_data": self.cleaned_data.get("allow_demo_data", False),
        }
