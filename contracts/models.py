from django.db import models
from django.contrib import admin
from django.utils.html import format_html


class Member(models.Model):
    membership_number = models.IntegerField(unique=True, verbose_name="شماره عضویت")

    first_name = models.CharField(max_length=100, verbose_name="نام")
    last_name = models.CharField(max_length=100, verbose_name="نام خانوادگی")

    national_code = models.CharField(max_length=10, null=True, blank=True, unique=True, verbose_name="کد ملی")
    birth_certificate_number = models.CharField(max_length=20, null=True, blank=True, verbose_name="شماره شناسنامه")
    father_name = models.CharField(max_length=100, null=True, blank=True, verbose_name="نام پدر")
    address = models.TextField(null=True, blank=True, verbose_name="آدرس")
    share_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True, verbose_name="میزان سهم")

    partners = models.ManyToManyField(
        "self",
        blank=True,
        symmetrical=True,
        verbose_name="شرکا",
    )

    MAIN_MEMBER_TYPES = [
        ("main", "عضو اصلی"),
        ("ministry", "عضو لیست وزارت تعاون"),
    ]

    member_type = models.CharField(
        max_length=20,
        choices=MAIN_MEMBER_TYPES,
        blank=True,
        null=True,
        verbose_name="نوع عضویت",
    )

    national_card_image = models.ImageField(
        upload_to="members/%Y/%m/%d/",
        blank=True,
        null=True,
        verbose_name="تصویر شناسنامه",
    )

    birth_crt_image = models.ImageField(
        upload_to="members/%Y/%m/%d/",
        blank=True,
        null=True,
        verbose_name="تصویر کارت ملی",
    )

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    class Meta:
        verbose_name = "عضو"
        verbose_name_plural = "اعضا"


class OwnedNumber(models.Model):
    member = models.ForeignKey(
        Member,
        on_delete=models.CASCADE,
        related_name="owned_numbers",
        verbose_name="عضو",
    )
    number = models.CharField(max_length=50, verbose_name="شماره")

    class Meta:
        verbose_name = "شماره در اختیار"
        verbose_name_plural = "شماره‌های در اختیار"
        unique_together = ["member", "number"]

    def __str__(self):
        return f"{self.member} - {self.number}"


class TransferDocument(models.Model):
    name = models.CharField(max_length=200, unique=True, verbose_name="عنوان مستند")

    class Meta:
        verbose_name = "مستند تعویض مالکیت"
        verbose_name_plural = "مستندات تعویض مالکیت"

    def __str__(self):
        return self.name


class Contract(models.Model):
    OWNERSHIP_SOURCE_CHOICES = [
        ("power_of_attorney", "وکالتنامه"),
        ("direct", "مستقیم"),
    ]

    member = models.ForeignKey(
        Member,
        on_delete=models.CASCADE,
        related_name="contracts",
        verbose_name="اعضا",
    )

    ownership_source = models.CharField(
        max_length=50,
        choices=OWNERSHIP_SOURCE_CHOICES,
        verbose_name="منشا مالکیت",
    )

    attorney_number = models.CharField(
        max_length=100,
        null=True,
        verbose_name="شماره وکالتنامه",
    )

    attorney_date = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        verbose_name="تاریخ وکالت",
    )

    land_area = models.CharField(max_length=100, verbose_name="مساحت قطعات")

    has_ownership = models.BooleanField(default=False, verbose_name="دارای عضویت")

    transfer_document = models.ForeignKey(
        TransferDocument,
        on_delete=models.SET_NULL,
        related_name="contracts",
        null=True,
        verbose_name="مستند تعویض مالکیت",
    )

    description = models.TextField(blank=True, verbose_name="توضیحات")

    total_contract_price = models.BigIntegerField(
        default=1140000,
        verbose_name="جمع کل پرداختی",
    )

    attorney_image = models.ImageField(
        upload_to="contracts/%Y/%m/%d/",
        blank=True,
        null=True,
        verbose_name="تصویر وکالتنامه",
    )

    payment_list_image = models.ImageField(
        upload_to="contracts/%Y/%m/%d/",
        blank=True,
        null=True,
        verbose_name="تصویر لیست پرداخت ها",
    )

    @admin.display(description="جمع کل قرارداد")
    def formatted_total_contract_price(self):
        return f"{self.total_contract_price:,}"

    @admin.display(description="مجموع پرداختی")
    def total_paid(self):
        total = self.payments.aggregate(total=models.Sum("amount"))["total"] or 0
        return f"{total:,}"

    @admin.display(description="باقیمانده")
    def remaining_amount(self):
        remaining = self.total_contract_price - (self.payments.aggregate(total=models.Sum("amount"))["total"] or 0)
        return f"{remaining:,}"

    def total_paid_value(self):
        return self.payments.aggregate(total=models.Sum("amount"))["total"] or 0

    def remaining_amount_value(self):
        return self.total_contract_price - self.total_paid_value()

    @admin.display(description="وضعیت")
    def payment_status(self):
        if self.remaining_amount_value() == 0:
            return format_html('<span style="color:green;">{}</span>', "تسویه شده")

        return format_html('<span style="color:red;">{}</span>', "بدهکار")

    class Meta:
        verbose_name = "مدعی"
        verbose_name_plural = "مدعیان مالکیت"

    def __str__(self):
        return f"{self.member.first_name} {self.member.last_name}"


class Payment(models.Model):
    contract = models.ForeignKey(
        Contract,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="عضو",
    )

    order = models.PositiveIntegerField(
        default=1,
        verbose_name="شماره پرداخت",
        help_text="شماره ترتیبی پرداخت برای این قرارداد",
    )

    payment_date = models.CharField(
        max_length=20,
        blank=True,
        null=True,
        verbose_name="تاریخ پرداخت",
    )

    amount = models.BigIntegerField(verbose_name="مقدار پرداختی")

    PAYMENT_TARGET_CHOICES = [
        ("cooperative", "در وجه تعاونی"),
        ("development_company", "در وجه شرکت عمران"),
    ]

    payment_target = models.CharField(
        max_length=30,
        choices=PAYMENT_TARGET_CHOICES,
        verbose_name="حساب مقصد",
    )

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ثبت")

    payment_image = models.ImageField(
        upload_to="payments/%Y/%m/%d/",
        blank=True,
        null=True,
        verbose_name="تصویر رسید",
    )

    class Meta:
        verbose_name = "پرداخت"
        verbose_name_plural = "پرداخت‌ها"
        ordering = ["contract", "order"]
        unique_together = ["contract", "order"]

    def __str__(self):
        return f"{self.contract} پرداخت {self.order}"
