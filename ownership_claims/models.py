import re
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone


def extract_file_number_sort(file_number):
    """Numeric part of a membership number, used only for ordering. Numbers are
    normally plain digits; duplicates got letters/suffixes ("123-2", "123الف"),
    so the first run of digits is taken ("123"). None when there are no digits."""
    match = re.search(r"\d+", file_number or "")
    return int(match.group()[:15]) if match else None


def evidence_upload_path(instance, filename):
    today = timezone.now()
    return f"evidence/{instance.attachment_type}/{today:%Y/%m/%d}/{filename}"


def coded_upload_path(folder, owner_id, filename):
    suffix = Path(filename).suffix.lower()
    return f"{folder}/{owner_id or 'new'}_{uuid.uuid4().hex}{suffix}"


def member_photo_upload_path(instance, filename):
    return coded_upload_path("members/photos", instance.pk, filename)


def member_identity_upload_path(instance, filename):
    return coded_upload_path("members/identity", instance.member_id, filename)


def union_card_upload_path(instance, filename):
    return coded_upload_path("claims/union_cards", instance.pk, filename)


def attachment_upload_path(instance, filename):
    return coded_upload_path(instance.upload_folder, getattr(instance, instance.owner_field + "_id"), filename)


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="تاریخ ایجاد")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="تاریخ ویرایش")

    class Meta:
        abstract = True


class OwnershipClaimStatus(models.TextChoices):
    INCOMPLETE = "incomplete", "تکمیل نشده"
    UNCONFIRMED = "unconfirmed", "تایید نشده"
    CONFIRMED = "confirmed", "تایید شده"
    SUSPECTED_FORGERY = "suspected_forgery", "مشکوک به جعل"


class Member(TimeStampedModel):
    # Historically labeled "شماره عضویت", which is now reserved for
    # OwnershipClaim.file_number (the claim/case's own membership number).
    # Kept as an internal identifier for the person (used by search and by
    # the Excel import's matching logic) but no longer shown to users under
    # that label — see member_detail.html / members_list.html, which now
    # show the claim(s) this person belongs to instead.
    membership_number = models.CharField(max_length=50, unique=True, verbose_name="شناسه داخلی شخص")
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
    photo = models.ImageField(
        upload_to=member_photo_upload_path,
        null=True,
        blank=True,
        verbose_name="تصویر شخص",
    )

    class Meta:
        verbose_name = "شخص"
        verbose_name_plural = "اشخاص"
        indexes = [
            models.Index(fields=["last_name", "first_name"]),
            models.Index(fields=["national_id"]),
            models.Index(fields=["membership_number"]),
        ]

    def __str__(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def full_name(self):
        return str(self)


class MemberPhone(TimeStampedModel):
    class PhoneType(models.TextChoices):
        MOBILE = "mobile", "موبایل"
        HOME = "home", "منزل"
        WORK = "work", "محل کار"
        OTHER = "other", "سایر"

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name="phones", verbose_name="شخص")
    phone_number = models.CharField(max_length=30, db_index=True, verbose_name="شماره تماس")
    phone_type = models.CharField(
        max_length=20,
        choices=PhoneType.choices,
        default=PhoneType.MOBILE,
        verbose_name="نوع شماره",
    )

    class Meta:
        verbose_name = "شماره تماس شخص"
        verbose_name_plural = "شماره های تماس اشخاص"
        unique_together = [("member", "phone_number")]

    def __str__(self):
        return f"{self.member} - {self.phone_number}"


class AttachmentBase(TimeStampedModel):
    file = models.FileField(upload_to=attachment_upload_path, max_length=255, verbose_name="فایل")
    title = models.CharField(max_length=200, blank=True, verbose_name="عنوان")
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="نام فایل اصلی")
    sha256 = models.CharField(max_length=64, blank=True, db_index=True, verbose_name="هش فایل")
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_uploads",
        verbose_name="بارگذاری توسط",
    )

    class Meta:
        abstract = True
        ordering = ["created_at", "pk"]

    def save(self, *args, **kwargs):
        if self.file and not self.file._committed:
            import hashlib
            self.original_filename = Path(self.file.name).name
            digest = hashlib.sha256()
            for chunk in self.file.chunks():
                digest.update(chunk)
            self.file.seek(0)
            self.sha256 = digest.hexdigest()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = set(kwargs["update_fields"]) | {"original_filename", "sha256"}
        super().save(*args, **kwargs)

    @property
    def is_image(self):
        return Path(self.file.name).suffix.lower() in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".avif"}

    @property
    def selection_key(self):
        return f"{self._meta.model_name}:{self.pk}"

    def __str__(self):
        return self.title or self.original_filename or str(self.file)


class MemberIdentityImage(AttachmentBase):
    upload_folder = "members/identity"
    owner_field = "member"
    """One identity document (scan/photo of a birth certificate, national
    card, ...) that belongs to a person. A person has any number of them; they
    follow the person into every claim the person is part of and are never
    owned by a claim."""

    member = models.ForeignKey(
        Member,
        on_delete=models.CASCADE,
        related_name="identity_images",
        verbose_name="شخص",
    )
    file = models.FileField(upload_to=member_identity_upload_path, verbose_name="پیوست هویتی")
    original_filename = models.CharField(max_length=255, blank=True, verbose_name="نام فایل اصلی")

    class Meta:
        verbose_name = "پیوست هویتی شخص"
        verbose_name_plural = "پیوست‌های هویتی اشخاص"
        ordering = ["member", "pk"]

    def __str__(self):
        return self.original_filename or str(self.file)


class LandAllocationReference(TimeStampedModel):
    code = models.CharField(max_length=100, unique=True, db_index=True, verbose_name="منشاء تفویض وکالت")
    description = models.TextField(blank=True, verbose_name="توضیحات")

    class Meta:
        verbose_name = "منشاء تفویض وکالت"
        verbose_name_plural = "منشاءهای تفویض وکالت"

    def __str__(self):
        return self.code


class Region(TimeStampedModel):
    name = models.CharField(max_length=100, unique=True, verbose_name="نام منطقه")

    class Meta:
        ordering = ["name", "pk"]
        verbose_name = "منطقه"
        verbose_name_plural = "مناطق"

    def __str__(self):
        return self.name


class OwnershipClaim(TimeStampedModel):
    class PrimaryEvidenceType(models.TextChoices):
        UNION_CARD = "union_card", "کارت تعاونی"
        POWER_OF_ATTORNEY = "power_of_attorney", "وکالتنامه"
        NOTARIAL_TRANSFER_DEED = "notarial_transfer_deed", "بنچاق"
        REGISTERED_OWNERSHIP_DEED = "registered_ownership_deed", "سند مالکیت ثبتی"
        MIXED = "mixed", "ترکیبی"
        UNKNOWN = "unknown", "نامشخص"

    file_number = models.PositiveBigIntegerField(verbose_name="شماره عضویت")
    region = models.ForeignKey("Region", on_delete=models.PROTECT, null=True, blank=True,
                               related_name="ownership_claims", verbose_name="منطقه")
    members = models.ManyToManyField(
        Member,
        through="ClaimMembership",
        related_name="ownership_claims",
        verbose_name="اشخاص",
    )
    land_allocation_reference = models.ForeignKey(
        LandAllocationReference,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ownership_claims",
        verbose_name="منشاء تفویض وکالت",
    )
    primary_evidence_type = models.CharField(
        max_length=50,
        choices=PrimaryEvidenceType.choices,
        default=PrimaryEvidenceType.UNKNOWN,
        verbose_name="مستند اصلی عضویت",
    )
    allocated_area_sqm = models.DecimalField(
        max_digits=18,
        decimal_places=0,
        null=True,
        blank=True,
        verbose_name="مساحت واگذار شده",
    )
    is_primary_member = models.BooleanField(default=False, verbose_name="عضو اصلی")
    is_ministry_list_member = models.BooleanField(default=False, verbose_name="عضو لیست وزارت تعاون")
    status = models.CharField(
        max_length=30,
        choices=OwnershipClaimStatus.choices,
        default=OwnershipClaimStatus.INCOMPLETE,
        db_index=True,
        verbose_name="وضعیت پرونده عضویت",
    )
    expected_total_price = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        default=1140000,
        null=True,
        blank=True,
        verbose_name="قیمت کل مورد انتظار به ریال",
    )
    union_card_image = models.ImageField(
        upload_to=union_card_upload_path,
        null=True,
        blank=True,
        verbose_name="تصویر کارت تعاونی",
    )
    notes = models.TextField(blank=True, verbose_name="یادداشت")

    class Meta:
        verbose_name = "پرونده عضویت"
        verbose_name_plural = "پرونده های عضویت"
        constraints = [
            models.UniqueConstraint(fields=["file_number", "region"], name="claim_number_region_unique"),
            models.UniqueConstraint(fields=["file_number"], condition=models.Q(region__isnull=True), name="claim_number_no_region_unique"),
        ]
        indexes = [
            models.Index(fields=["file_number"]),
            models.Index(fields=["status"]),
            models.Index(fields=["allocated_area_sqm"]),
            models.Index(fields=["is_primary_member"]),
            models.Index(fields=["is_ministry_list_member"]),
        ]

    def __str__(self):
        return self.file_number_display

    @property
    def file_number_display(self):
        return f"{self.file_number}-{self.region.name}" if self.region_id else str(self.file_number)

    def clean(self):
        super().clean()
        if self.file_number is not None:
            existing = type(self).objects.filter(file_number=self.file_number, region_id=self.region_id)
            if self.pk:
                existing = existing.exclude(pk=self.pk)
            if existing.exists():
                raise ValidationError({"file_number": "این ترکیب شماره عضویت و منطقه قبلاً ثبت شده است."})

    @property
    def has_union_card(self):
        """There is no separate "has a card" flag any more: a membership has a
        union card exactly when the card image was uploaded."""
        return bool(self.union_card_image)

    @property
    def total_paid_amount(self):
        return self.payments.aggregate(total=models.Sum("amount"))["total"] or 0

    @property
    def payment_balance(self):
        if self.expected_total_price is None:
            return None
        return self.expected_total_price - self.total_paid_amount

    @property
    def members_full_name(self):
        return "، ".join(member.full_name for member in self.members.all())


class ClaimMembership(TimeStampedModel):
    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="claim_memberships",
        verbose_name="عضویت",
    )
    member = models.ForeignKey(
        Member,
        on_delete=models.PROTECT,
        related_name="claim_memberships",
        verbose_name="شخص",
    )
    share = models.DecimalField(
        max_digits=5,
        decimal_places=4,
        validators=[MinValueValidator(0), MaxValueValidator(1)],
        verbose_name="سهم در این عضویت",
    )

    class Meta:
        verbose_name = "رابطه شخص و عضویت"
        verbose_name_plural = "روابط اشخاص و عضویت‌ها"
        unique_together = [("claim", "member")]
        ordering = ["claim", "pk"]

    def __str__(self):
        return f"{self.member} × {self.claim} ({self.share})"


class PowerOfAttorney(TimeStampedModel):
    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="powers_of_attorney",
        verbose_name="پرونده عضویت",
    )
    sequence = models.PositiveIntegerField(verbose_name="ترتیب در زنجیره وکالت")
    principal_name = models.CharField(max_length=200, verbose_name="موکل")
    attorney_name = models.CharField(max_length=200, blank=True, verbose_name="وکیل")
    poa_number = models.CharField(max_length=100, db_index=True, verbose_name="شماره وکالتنامه")
    poa_serial = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="سریال وکالتنامه")
    notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="شماره دفترخانه")
    notary_city = models.CharField(max_length=100, blank=True, verbose_name="شهر دفترخانه")
    date = models.DateField(null=True, blank=True, verbose_name="تاریخ")

    class Meta:
        verbose_name = "وکالتنامه"
        verbose_name_plural = "وکالتنامه ها"
        ordering = ["claim", "sequence"]
        unique_together = [("claim", "sequence")]
        indexes = [
            models.Index(fields=["poa_number"]),
            models.Index(fields=["poa_serial"]),
            models.Index(fields=["notary_office_number"]),
        ]

    def __str__(self):
        return self.poa_number


class NotarialTransferDeed(TimeStampedModel):
    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="notarial_transfer_deeds",
        verbose_name="پرونده عضویت",
    )
    transferor_name = models.CharField(max_length=200, verbose_name="مصالح")
    transferee_name = models.CharField(max_length=200, verbose_name="متصالح")
    deed_number = models.CharField(max_length=100, db_index=True, verbose_name="شماره بنچاق")
    deed_serial = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="سریال سند")
    notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="شماره دفترخانه")
    notary_city = models.CharField(max_length=100, blank=True, verbose_name="شهر دفترخانه")
    date = models.DateField(null=True, blank=True, verbose_name="تاریخ")

    class Meta:
        verbose_name = "بنچاق"
        verbose_name_plural = "بنچاق ها"
        ordering = ["claim", "pk"]
        indexes = [
            models.Index(fields=["deed_number"]),
            models.Index(fields=["deed_serial"]),
            models.Index(fields=["notary_office_number"]),
        ]

    def __str__(self):
        return self.deed_number

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Registered deeds always mirror the number of the بنچاق they hang off.
        self.registered_ownership_deeds.exclude(based_on_deed_number=self.deed_number).update(
            based_on_deed_number=self.deed_number
        )


class RegisteredOwnershipDeed(TimeStampedModel):
    notarial_transfer_deed = models.ForeignKey(
        NotarialTransferDeed,
        on_delete=models.CASCADE,
        related_name="registered_ownership_deeds",
        verbose_name="بنچاق",
    )
    ownership_booklet_number = models.CharField(
        max_length=100,
        db_index=True,
        verbose_name="شماره دفترچه مالکیت",
    )
    registration_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره ثبت")
    registry_book_number = models.CharField(max_length=100, blank=True, verbose_name="شماره دفتر")
    registry_page_number = models.CharField(max_length=100, blank=True, verbose_name="شماره صفحه")
    registered_owner_name = models.CharField(max_length=200, verbose_name="نام درج شده در سند")
    # Filled automatically from the parent بنچاق's deed_number (see save()).
    based_on_deed_number = models.CharField(
        max_length=100,
        blank=True,
        editable=False,
        db_index=True,
        verbose_name="طبق سند شماره",
    )
    date = models.DateField(null=True, blank=True, verbose_name="تاریخ")
    based_on_notary_office_number = models.CharField(max_length=50, blank=True, verbose_name="شماره دفترخانه")

    class Meta:
        verbose_name = "سند مالکیت ثبتی"
        verbose_name_plural = "اسناد مالکیت ثبتی"
        ordering = ["notarial_transfer_deed", "pk"]
        indexes = [
            models.Index(fields=["ownership_booklet_number"]),
            models.Index(fields=["registration_number"]),
            models.Index(fields=["based_on_deed_number"]),
        ]

    def __str__(self):
        return self.ownership_booklet_number

    @property
    def claim(self):
        return self.notarial_transfer_deed.claim

    @property
    def claim_id(self):
        return self.notarial_transfer_deed.claim_id

    def save(self, *args, **kwargs):
        self.based_on_deed_number = self.notarial_transfer_deed.deed_number
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "notarial_transfer_deed" in update_fields:
            kwargs["update_fields"] = list(update_fields) + ["based_on_deed_number"]
        super().save(*args, **kwargs)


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
    class Method(models.TextChoices):
        CHEQUE = "cheque", "چک"
        CASH = "cash", "نقدی"
        DEPOSIT_SLIP = "deposit_slip", "فیش واریزی"
        OTHER = "other", "سایر"

    class Status(models.TextChoices):
        PENDING = "pending", "در انتظار تایید"
        APPROVED = "approved", "تایید شده"
        REJECTED = "rejected", "رد شده"

    claim = models.ForeignKey(
        OwnershipClaim,
        on_delete=models.CASCADE,
        related_name="payments",
        verbose_name="پرونده عضویت",
    )
    paid_at = models.DateField(null=True, blank=True, verbose_name="تاریخ واریز")
    amount = models.DecimalField(max_digits=18, decimal_places=0, verbose_name="مبلغ به ریال")
    destination_account = models.ForeignKey(
        Account,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payments",
        verbose_name="حساب مقصد",
    )
    receipt_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="شماره رسید")

    payment_method = models.CharField(max_length=20, choices=Method.choices, blank=True, verbose_name="روش واریز")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, blank=True, verbose_name="وضعیت واریز")
    deposit_location = models.CharField(max_length=200, blank=True, verbose_name="محل واریز")
    payer_name = models.CharField(max_length=200, blank=True, verbose_name="نام واریز کننده")
    financial_document_number = models.CharField(max_length=100, blank=True, verbose_name="شماره سند مالی")
    financial_document_year = models.CharField(max_length=4, blank=True, validators=[RegexValidator(r"^\d{4}$", "سال سند مالی باید چهار رقم باشد.")], verbose_name="سال سند مالی")

    class Meta:
        verbose_name = "واریز"
        verbose_name_plural = "واریزها"
        ordering = ["claim", "paid_at", "pk"]
        indexes = [
            models.Index(fields=["claim", "paid_at"]),
            models.Index(fields=["receipt_number"]),
        ]

    def __str__(self):
        return f"{self.claim} - {self.amount}"




class ClaimAttachment(AttachmentBase):
    upload_folder = "claims/general"
    owner_field = "owner"
    owner = models.ForeignKey(OwnershipClaim, on_delete=models.CASCADE, related_name="attachments")


class PowerOfAttorneyAttachment(AttachmentBase):
    upload_folder = "documents/powers_of_attorney"
    owner_field = "owner"
    owner = models.ForeignKey(PowerOfAttorney, on_delete=models.CASCADE, related_name="attachments")


class NotarialTransferDeedAttachment(AttachmentBase):
    upload_folder = "documents/notarial_transfer_deeds"
    owner_field = "owner"
    owner = models.ForeignKey(NotarialTransferDeed, on_delete=models.CASCADE, related_name="attachments")


class RegisteredOwnershipDeedAttachment(AttachmentBase):
    upload_folder = "documents/registered_ownership_deeds"
    owner_field = "owner"
    owner = models.ForeignKey(RegisteredOwnershipDeed, on_delete=models.CASCADE, related_name="attachments")


class PaymentAttachment(AttachmentBase):
    upload_folder = "payments/receipts"
    owner_field = "owner"
    owner = models.ForeignKey(Payment, on_delete=models.CASCADE, related_name="attachments")


ATTACHMENT_MODELS = (MemberIdentityImage, ClaimAttachment, PowerOfAttorneyAttachment,
                     NotarialTransferDeedAttachment, RegisteredOwnershipDeedAttachment, PaymentAttachment)


def attachments_manager(instance):
    if isinstance(instance, Member):
        return instance.identity_images
    return getattr(instance, "attachments", None)
