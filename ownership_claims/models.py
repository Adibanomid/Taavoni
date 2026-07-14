from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone


def evidence_upload_path(instance, filename):
    today = timezone.now()
    return f"evidence/{instance.attachment_type}/{today:%Y/%m/%d}/{filename}"


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ ویرایش")

    class Meta:
        abstract = True


class OwnershipClaimStatus(models.TextChoices):
    UNKNOWN = "unknown", "نامشخص"
    CLAIMED = "claimed", "ادعا شده"
    ACCEPTED = "accepted", "پذیرفته شده"
    REJECTED = "rejected", "رد شده"
    DISPUTED = "disputed", "مورد اختلاف"
    NEEDS_REVIEW = "needs_review", "نیازمند بررسی"
    SUSPICIOUS = "suspicious", "مشکوک"
    SUSPECTED_FORGERY = "suspected_forgery", "مشکوک به جعل"
    CONFIRMED_FORGERY = "confirmed_forgery", "جعل تایید شده"


class EvidenceStatus(models.TextChoices):
    UNVERIFIED = "unverified", "راستی آزمایی نشده"
    VERIFIED = "verified", "تایید شده"
    NEEDS_REVIEW = "needs_review", "نیازمند بررسی"
    SUSPICIOUS = "suspicious", "مشکوک"
    SUSPECTED_FORGERY = "suspected_forgery", "مشکوک به جعل"
    CONFIRMED_FORGERY = "confirmed_forgery", "جعل تایید شده"
    DUPLICATE = "duplicate", "تکراری"
    INCONSISTENT = "inconsistent", "ناسازگار"


class Member(TimeStampedModel):
    membership_number = models.CharField(max_length=50, unique=True, verbose_name="شماره عضویت")
    first_name = models.CharField(max_length=50, verbose_name="نام")
    last_name = models.CharField(max_length=50, verbose_name="نام خانوادگی")
    father_name = models.CharField(max_length=50, blank=True, verbose_name="نام پدر")
    birth_date = models.DateField(null=True, blank=True, verbose_name="تاریخ تولد")
    national_id = models.CharField(
        max_length=10,
        null=True,
        blank=True,
        unique=True,
        db_index=True,
        validators=[RegexValidator(r"^\d{10}$", "کد ملی باید ۱۰ رقم باشد.")],
        verbose_name="کد ملی",
    )
    birth_certificate_number = models.CharField(max_length=30, blank=True, verbose_name="شماره شناسنامه")
    address = models.TextField(blank=True, verbose_name="آدرس")
    share_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="میزان سهم",
    )
    is_primary_member = models.BooleanField(default=False, verbose_name="عضو اصلی")
    is_ministry_list_member = models.BooleanField(default=False, verbose_name="عضو لیست وزارت تعاون")
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "عضو"
        verbose_name_plural = "اعضا"
        indexes = [
            models.Index(fields=["last_name", "first_name"]),
            models.Index(fields=["national_id"]),
            models.Index(fields=["membership_number"]),
            models.Index(fields=["is_primary_member"]),
            models.Index(fields=["is_ministry_list_member"]),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name}".strip()


class MemberPhone(TimeStampedModel):
    class PhoneType(models.TextChoices):
        MOBILE = "mobile", "موبایل"
        HOME = "home", "منزل"
        WORK = "work", "محل کار"
        OTHER = "other", "سایر"

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="phones", verbose_name="عضو")
    phone_number = models.CharField(max_length=30, db_index=True, verbose_name="شماره تماس")
    phone_type = models.CharField(
        max_length=20,
        choices=PhoneType.choices,
        default=PhoneType.MOBILE,
        verbose_name="نوع شماره",
    )

    class Meta:
        verbose_name = "شماره تماس عضو"
        verbose_name_plural = "شماره های تماس اعضا"
        unique_together = [("member", "phone_number")]

    def __str__(self):
        return f"{self.member} - {self.phone_number}"


class LandAllocationReference(TimeStampedModel):
    code = models.CharField(max_length=100, unique=True, db_index=True, verbose_name="شناسه تخصیص زمین")
    description = models.TextField(blank=True, verbose_name="توضیحات")

    class Meta:
        verbose_name = "شناسه تخصیص زمین"
        verbose_name_plural = "شناسه های تخصیص زمین"

    def __str__(self):
        return self.code


class OwnershipClaim(TimeStampedModel):
    class PrimaryEvidenceType(models.TextChoices):
        UNION_CARD = "union_card", "کارت تعاونی"
        POWER_OF_ATTORNEY = "power_of_attorney", "وکالتنامه"
        NOTARIAL_TRANSFER_DEED = "notarial_transfer_deed", "بنچاق"
        REGISTERED_OWNERSHIP_DEED = "registered_ownership_deed", "سند مالکیت ثبتی"
        MIXED = "mixed", "ترکیبی"
        UNKNOWN = "unknown", "نامشخص"

    file_number = models.CharField(max_length=100, unique=True, verbose_name="شماره پرونده")
    member = models.ForeignKey(
        Member,
        on_delete=models.PROTECT,
        related_name="ownership_claims",
        verbose_name="عضو",
    )
    partners = models.ManyToManyField("self", blank=True, symmetrical=True, verbose_name="شرکا")
    land_allocation_reference = models.ForeignKey(
        LandAllocationReference,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ownership_claims",
        verbose_name="شناسه تخصیص زمین",
    )
    primary_evidence_type = models.CharField(
        max_length=50,
        choices=PrimaryEvidenceType.choices,
        default=PrimaryEvidenceType.UNKNOWN,
        verbose_name="منشاء اصلی ادعا",
    )
    allocated_area_sqm = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="مساحت واگذار شده",
    )
    entitlement_units = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        null=True,
        blank=True,
        verbose_name="تعداد سهم/امتیاز",
    )
    is_free_buyer = models.BooleanField(default=False, verbose_name="خریدار آزاد/غیرعضو")
    status = models.CharField(
        max_length=30,
        choices=OwnershipClaimStatus.choices,
        default=OwnershipClaimStatus.UNKNOWN,
        db_index=True,
        verbose_name="وضعیت ادعا",
    )
    expected_total_price = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=1140000,
        null=True,
        blank=True,
        verbose_name="قیمت کل مورد انتظار به تومان",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "پرونده ادعای مالکیت"
        verbose_name_plural = "پرونده های ادعای مالکیت"
        indexes = [
            models.Index(fields=["file_number"]),
            models.Index(fields=["member", "land_allocation_reference"]),
            models.Index(fields=["status"]),
            models.Index(fields=["allocated_area_sqm"]),
            models.Index(fields=["is_free_buyer"]),
        ]

    def __str__(self):
        return f"{self.file_number} - {self.member}"

    @property
    def total_paid_amount(self):
        return self.payments.aggregate(total=models.Sum("amount"))["total"] or 0

    @property
    def payment_balance(self):
        if self.expected_total_price is None:
            return None
        return self.expected_total_price - self.total_paid_amount


class ClaimDocumentBase(TimeStampedModel):
    claim = models.OneToOneField(OwnershipClaim, on_delete=models.CASCADE, verbose_name="پرونده ادعای مالکیت")
    document_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره مدرک")
    document_date = models.DateField(null=True, blank=True, verbose_name="تاریخ مدرک")
    status = models.CharField(
        max_length=30,
        choices=EvidenceStatus.choices,
        default=EvidenceStatus.UNVERIFIED,
        db_index=True,
        verbose_name="وضعیت مدرک",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        abstract = True


class UnionCard(ClaimDocumentBase):
    claim = models.OneToOneField(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="union_card",
        verbose_name="پرونده ادعای مالکیت",
    )
    card_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره کارت")
    holder_name = models.CharField(max_length=200, blank=True, verbose_name="نام دارنده کارت")
    prepaid_amount = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name="مبلغ پیش پرداخت به تومان",
    )

    class Meta:
        verbose_name = "کارت تعاونی"
        verbose_name_plural = "کارت های تعاونی"

    def __str__(self):
        return self.card_number or str(self.claim)


class PowerOfAttorney(ClaimDocumentBase):
    claim = models.OneToOneField(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="power_of_attorney",
        verbose_name="پرونده ادعای مالکیت",
    )
    principal_name = models.CharField(max_length=200, verbose_name="موکل")
    attorney_name = models.CharField(max_length=200, verbose_name="وکیل")
    poa_number = models.CharField(max_length=100, db_index=True, verbose_name="شماره وکالتنامه")
    poa_serial = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="سریال وکالتنامه")
    notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="شماره دفترخانه")
    notary_city = models.CharField(max_length=100, blank=True, verbose_name="شهر دفترخانه")

    class Meta:
        verbose_name = "وکالتنامه"
        verbose_name_plural = "وکالتنامه ها"
        indexes = [
            models.Index(fields=["poa_number"]),
            models.Index(fields=["poa_serial"]),
            models.Index(fields=["notary_office_number"]),
        ]

    def __str__(self):
        return self.poa_number


class NotarialTransferDeed(ClaimDocumentBase):
    claim = models.OneToOneField(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="notarial_transfer_deed",
        verbose_name="پرونده ادعای مالکیت",
    )
    transferor_name = models.CharField(max_length=200, verbose_name="مصالح")
    transferee_name = models.CharField(max_length=200, verbose_name="متصالح")
    deed_number = models.CharField(max_length=100, db_index=True, verbose_name="شماره سند")
    deed_serial = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="سریال سند")
    notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="شماره دفترخانه")
    notary_city = models.CharField(max_length=100, blank=True, verbose_name="شهر دفترخانه")

    class Meta:
        verbose_name = "بنچاق"
        verbose_name_plural = "بنچاق ها"
        indexes = [
            models.Index(fields=["deed_number"]),
            models.Index(fields=["deed_serial"]),
            models.Index(fields=["notary_office_number"]),
        ]

    def __str__(self):
        return self.deed_number


class RegisteredOwnershipDeed(ClaimDocumentBase):
    class MatchStatus(models.TextChoices):
        UNCHECKED = "unchecked", "بررسی نشده"
        MATCHED = "matched", "منطبق"
        UNMATCHED = "unmatched", "بدون مدرک مبنا"
        CONFLICTED = "conflicted", "دارای مغایرت"

    claim = models.OneToOneField(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="registered_ownership_deed",
        verbose_name="پرونده ادعای مالکیت",
    )
    registered_reference = models.CharField(max_length=100, db_index=True, verbose_name="شناسه ثبتی")
    ownership_booklet_number = models.CharField(
        max_length=100,
        blank=True,
        db_index=True,
        verbose_name="شماره دفترچه مالکیت",
    )
    registration_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره ثبت")
    registry_book_number = models.CharField(max_length=100, blank=True, verbose_name="شماره دفتر")
    registry_page_number = models.CharField(max_length=100, blank=True, verbose_name="شماره صفحه")
    registered_owner_name = models.CharField(max_length=200, verbose_name="نام مالک در سند")
    based_on_deed_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="طبق سند شماره")
    based_on_notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="دفترخانه سند مبنا")
    based_on_transfer_deed = models.ForeignKey(
        NotarialTransferDeed,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="registered_deeds",
        verbose_name="بنچاق مبنا",
    )
    based_on_match_status = models.CharField(
        max_length=30,
        choices=MatchStatus.choices,
        default=MatchStatus.UNCHECKED,
        verbose_name="وضعیت تطبیق سند مبنا",
    )

    class Meta:
        verbose_name = "سند مالکیت ثبتی"
        verbose_name_plural = "اسناد مالکیت ثبتی"
        indexes = [
            models.Index(fields=["registered_reference"]),
            models.Index(fields=["ownership_booklet_number"]),
            models.Index(fields=["registration_number"]),
            models.Index(fields=["based_on_deed_number"]),
        ]

    def __str__(self):
        return self.ownership_booklet_number or self.registered_reference


class Account(TimeStampedModel):
    class AccountType(models.TextChoices):
        UNION = "union", "تعاونی"
        DEVELOPMENT_COMPANY = "development_company", "شرکت عمران"
        INDIVIDUAL = "individual", "شخص حقیقی"
        UNKNOWN = "unknown", "نامشخص"

    account_name = models.CharField(max_length=200, verbose_name="نام حساب")
    bank_name = models.CharField(max_length=100, blank=True, verbose_name="نام بانک")
    account_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره حساب")
    iban = models.CharField(max_length=34, blank=True, db_index=True, verbose_name="شبا")
    owner_name = models.CharField(max_length=200, blank=True, verbose_name="نام صاحب حساب")
    account_type = models.CharField(
        max_length=40,
        choices=AccountType.choices,
        default=AccountType.UNKNOWN,
        verbose_name="نوع حساب",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "حساب مقصد"
        verbose_name_plural = "حساب های مقصد"

    def __str__(self):
        return self.account_name


class Payment(TimeStampedModel):
    class PaymentSource(models.TextChoices):
        RECEIPT = "receipt", "فیش/رسید"
        CARD_AMOUNT = "card_amount", "مبلغ کارت"
        BANK_STATEMENT = "bank_statement", "صورت حساب بانکی"
        IMPORTED_EXCEL = "imported_excel", "وارد شده از اکسل"
        UNKNOWN = "unknown", "نامشخص"

    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="پرونده ادعای مالکیت",
    )
    order = models.PositiveIntegerField(null=True, blank=True, verbose_name="ترتیب پرداخت")
    paid_at = models.DateField(null=True, blank=True, verbose_name="تاریخ پرداخت")
    amount = models.DecimalField(max_digits=18, decimal_places=2, verbose_name="مبلغ به تومان")
    destination_account = models.ForeignKey(
        Account,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payments",
        verbose_name="حساب مقصد",
    )
    destination_name = models.CharField(max_length=200, blank=True, verbose_name="مقصد")
    receipt_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره رسید")
    payment_source = models.CharField(
        max_length=40,
        choices=PaymentSource.choices,
        default=PaymentSource.UNKNOWN,
        verbose_name="منبع پرداخت",
    )
    is_apparent_or_fictitious = models.BooleanField(default=False, verbose_name="مبلغ صوری/ظاهری")
    is_extra_collected = models.BooleanField(default=False, verbose_name="اضافه دریافتی")
    status = models.CharField(
        max_length=30,
        choices=EvidenceStatus.choices,
        default=EvidenceStatus.UNVERIFIED,
        db_index=True,
        verbose_name="وضعیت پرداخت",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "پرداخت"
        verbose_name_plural = "پرداخت ها"
        ordering = ["claim", "order", "paid_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["claim", "order"],
                condition=Q(order__isnull=False),
                name="unique_payment_order_per_claim",
            ),
        ]
        indexes = [
            models.Index(fields=["claim", "paid_at"]),
            models.Index(fields=["receipt_number"]),
            models.Index(fields=["status"]),
            models.Index(fields=["is_apparent_or_fictitious"]),
            models.Index(fields=["is_extra_collected"]),
        ]

    def __str__(self):
        return f"{self.claim} - {self.amount}"


class Attachment(TimeStampedModel):
    class AttachmentType(models.TextChoices):
        IDENTITY = "identity", "هویتی"
        DOCUMENT_SCAN = "document_scan", "تصویر مدرک"
        PAYMENT_RECEIPT = "payment_receipt", "رسید پرداخت"
        IMPORT_SOURCE = "import_source", "فایل ورودی"
        NOTE = "note", "یادداشت"
        OTHER = "other", "سایر"

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey("content_type", "object_id")
    file = models.FileField(upload_to=evidence_upload_path, verbose_name="فایل")
    attachment_type = models.CharField(
        max_length=40,
        choices=AttachmentType.choices,
        default=AttachmentType.OTHER,
        verbose_name="نوع پیوست",
    )
    title = models.CharField(max_length=200, blank=True, verbose_name="عنوان")
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="نام فایل اصلی")
    sha256 = models.CharField(max_length=64, blank=True, db_index=True, verbose_name="هش فایل")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_attachments",
        verbose_name="بارگذاری توسط",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "پیوست"
        verbose_name_plural = "پیوست ها"
        indexes = [
            models.Index(fields=["content_type", "object_id"]),
            models.Index(fields=["attachment_type"]),
            models.Index(fields=["sha256"]),
        ]

    def __str__(self):
        return self.title or self.original_filename or str(self.file)
