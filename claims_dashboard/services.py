from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import FieldError, ObjectDoesNotExist, ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import IntegrityError
from django.db.models import Count, Exists, F, OuterRef, Prefetch, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from ownership_claims.models import (
    Attachment,
    LandAllocationReference,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)

from .forms import (
    MemberForm,
    NotarialTransferDeedForm,
    OwnershipClaimForm,
    PaymentForm,
    PowerOfAttorneyForm,
    RegisteredOwnershipDeedForm,
    UnionCardForm,
)
from .deletion_services import DeletionBlockedError, delete_claim_aggregate, delete_member_aggregate
from .presentation import badge_class, format_jalali, yes_no


DEFAULT_PAGE_SIZE = 100
ALLOWED_PAGE_SIZES = {50, 100, 250, 500}


class ServiceValidationError(Exception):
    def __init__(self, errors, status_code=400):
        self.errors = errors
        self.status_code = status_code
        super().__init__(str(errors))


DOCUMENT_TYPES = {
    "union-card": (UnionCard, UnionCardForm, "union_card"),
    "power-of-attorney": (PowerOfAttorney, PowerOfAttorneyForm, "power_of_attorney"),
    "notarial-transfer-deed": (NotarialTransferDeed, NotarialTransferDeedForm, "notarial_transfer_deed"),
    "registered-ownership-deed": (RegisteredOwnershipDeed, RegisteredOwnershipDeedForm, "registered_ownership_deed"),
}

DOCUMENT_TYPE_LABELS = {
    "union-card": "کارت تعاونی",
    "power-of-attorney": "وکالتنامه",
    "notarial-transfer-deed": "بنچاق",
    "registered-ownership-deed": "سند مالکیت ثبتی",
}

CLAIM_SORT_OPTIONS = [
    ("-updated_at", "آخرین ویرایش"),
    ("file_number", "شماره پرونده - صعودی"),
    ("-file_number", "شماره پرونده - نزولی"),
    ("member", "نام عضو"),
    ("national_id", "کد ملی"),
    ("allocation_reference", "شناسه تخصیص"),
    ("-allocated_area", "مساحت - بیشترین"),
    ("-total_paid", "پرداخت - بیشترین"),
    ("status", "وضعیت ادعا"),
]

def to_bool(value):
    if value in (True, "true", "1", "yes", "on", "بله"):
        return True
    if value in (False, "false", "0", "no", "off", "خیر"):
        return False
    return None


def to_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def clean_page_size(value):
    page_size = to_int(value, DEFAULT_PAGE_SIZE)
    return page_size if page_size in ALLOWED_PAGE_SIZES else DEFAULT_PAGE_SIZE


def claim_filter_options():
    return {
        "statuses": [
            {"value": value, "label": label}
            for value, label in OwnershipClaimStatus.choices
        ],
        "evidence_types": [
            {"value": value, "label": label}
            for value, label in OwnershipClaim.PrimaryEvidenceType.choices
        ],
        "allocation_references": list(
            LandAllocationReference.objects.order_by("code").values("id", "code")
        ),
        "sorts": [
            {"value": value, "label": label}
            for value, label in CLAIM_SORT_OPTIONS
        ],
    }


def form_errors(form):
    return {field: [str(error) for error in errors] for field, errors in form.errors.items()}


def save_model_form(form_class, data, instance=None, extra_fields=None):
    form = form_class(data.copy(), instance=instance)
    if not form.is_valid():
        raise ServiceValidationError(form_errors(form))
    obj = form.save(commit=False)
    for field, value in (extra_fields or {}).items():
        setattr(obj, field, value)
    try:
        obj.full_clean()
        obj.save()
        form.save_m2m()
    except (IntegrityError, ValidationError, FieldError) as exc:
        raise ServiceValidationError({"__all__": [str(exc)]}) from exc
    return obj


def claim_content_type():
    return ContentType.objects.get_for_model(OwnershipClaim)


def claim_queryset():
    attachment_exists = Attachment.objects.filter(
        content_type=claim_content_type(),
        object_id=OuterRef("pk"),
    )
    return (
        OwnershipClaim.objects.select_related("member", "land_allocation_reference")
        .annotate(
            computed_total_paid_amount=Coalesce(Sum("payments__amount"), Decimal("0")),
            payment_count=Count("payments", distinct=True),
            has_union_card=Exists(UnionCard.objects.filter(claim=OuterRef("pk"))),
            has_power_of_attorney=Exists(PowerOfAttorney.objects.filter(claim=OuterRef("pk"))),
            has_notarial_transfer_deed=Exists(NotarialTransferDeed.objects.filter(claim=OuterRef("pk"))),
            has_registered_ownership_deed=Exists(RegisteredOwnershipDeed.objects.filter(claim=OuterRef("pk"))),
            has_any_payment=Exists(Payment.objects.filter(claim=OuterRef("pk"))),
            has_any_attachment=Exists(attachment_exists),
        )
    )


def apply_claim_search(queryset, search):
    if not search:
        return queryset
    query = (
        Q(file_number__icontains=search)
        | Q(member__first_name__icontains=search)
        | Q(member__last_name__icontains=search)
        | Q(member__father_name__icontains=search)
        | Q(member__national_id__icontains=search)
        | Q(member__membership_number__icontains=search)
        | Q(member__birth_certificate_number__icontains=search)
        | Q(land_allocation_reference__code__icontains=search)
        | Q(union_card__card_number__icontains=search)
        | Q(power_of_attorney__poa_number__icontains=search)
        | Q(power_of_attorney__poa_serial__icontains=search)
        | Q(notarial_transfer_deed__deed_number__icontains=search)
        | Q(notarial_transfer_deed__deed_serial__icontains=search)
        | Q(registered_ownership_deed__registered_reference__icontains=search)
        | Q(registered_ownership_deed__ownership_booklet_number__icontains=search)
        | Q(registered_ownership_deed__registration_number__icontains=search)
        | Q(payments__receipt_number__icontains=search)
    )
    return queryset.filter(query).distinct()


def apply_claim_filters(queryset, params):
    direct_filters = {
        "status": "status",
        "allocation_reference": "land_allocation_reference_id",
        "primary_evidence_type": "primary_evidence_type",
    }
    for param_name, field_name in direct_filters.items():
        value = params.get(param_name)
        if value:
            queryset = queryset.filter(**{field_name: value})

    bool_filters = {
        "has_card": "has_union_card",
        "has_poa": "has_power_of_attorney",
        "has_notarial_deed": "has_notarial_transfer_deed",
        "has_registered_deed": "has_registered_ownership_deed",
        "has_payment": "has_any_payment",
        "has_attachment": "has_any_attachment",
        "is_free_buyer": "is_free_buyer",
        "is_primary_member": "member__is_primary_member",
        "is_ministry_list_member": "member__is_ministry_list_member",
    }
    for param_name, field_name in bool_filters.items():
        parsed = to_bool(params.get(param_name))
        if parsed is not None:
            queryset = queryset.filter(**{field_name: parsed})

    has_payment_balance = to_bool(params.get("has_payment_balance"))
    if has_payment_balance is True:
        queryset = queryset.filter(expected_total_price__gt=F("computed_total_paid_amount"))
    elif has_payment_balance is False:
        queryset = queryset.filter(expected_total_price__lte=F("computed_total_paid_amount"))

    if to_bool(params.get("missing_all_documents")) is True:
        queryset = queryset.filter(
            has_union_card=False,
            has_power_of_attorney=False,
            has_notarial_transfer_deed=False,
            has_registered_ownership_deed=False,
        )
    if to_bool(params.get("risk_status")) is True:
        queryset = queryset.filter(
            status__in=[
                OwnershipClaimStatus.SUSPICIOUS,
                OwnershipClaimStatus.SUSPECTED_FORGERY,
                OwnershipClaimStatus.CONFIRMED_FORGERY,
            ]
        )
    return queryset


CLAIM_SORTS = {
    "file_number": "file_number",
    "member": "member__last_name",
    "national_id": "member__national_id",
    "allocation_reference": "land_allocation_reference__code",
    "allocated_area": "allocated_area_sqm",
    "entitlement_units": "entitlement_units",
    "status": "status",
    "total_paid": "computed_total_paid_amount",
    "updated_at": "updated_at",
}


def apply_sort(queryset, sort_value, allowed_sorts, default_sort):
    descending = False
    sort_key = sort_value or default_sort
    if sort_key.startswith("-"):
        descending = True
        sort_key = sort_key[1:]
    field_name = allowed_sorts.get(sort_key, allowed_sorts[default_sort])
    if descending:
        field_name = f"-{field_name}"
    return queryset.order_by(field_name, "pk")


def paginate(queryset, page, page_size):
    page_size = clean_page_size(page_size)
    paginator = Paginator(queryset, page_size)
    try:
        page_obj = paginator.page(to_int(page, 1))
    except EmptyPage:
        page_obj = paginator.page(paginator.num_pages or 1)
    return {
        "items": page_obj.object_list,
        "pagination": {
            "page": page_obj.number,
            "page_size": page_size,
            "total_pages": paginator.num_pages,
            "total_items": paginator.count,
            "has_next": page_obj.has_next(),
            "has_previous": page_obj.has_previous(),
        },
    }


def date_or_none(value):
    return None if value is None else value.isoformat()


def choice_label(instance, field_name):
    return getattr(instance, f"get_{field_name}_display")()


def serialize_attachment(attachment):
    try:
        file_url = attachment.file.url
    except (ValueError, AttributeError):
        file_url = None
    return {
        "id": attachment.id,
        "title": attachment.title or attachment.original_filename or str(attachment.file),
        "original_filename": attachment.original_filename,
        "attachment_type": attachment.attachment_type,
        "attachment_type_label": choice_label(attachment, "attachment_type"),
        "file_url": file_url,
        "sha256": attachment.sha256,
        "uploaded_by": str(attachment.uploaded_by) if attachment.uploaded_by else None,
        "notes": attachment.notes,
        "created_at": attachment.created_at.isoformat(),
        "created_at_display": format_jalali(attachment.created_at),
        "updated_at": attachment.updated_at.isoformat(),
        "updated_at_display": format_jalali(attachment.updated_at),
    }


def attachments_for(instance):
    content_type = ContentType.objects.get_for_model(instance)
    return [
        serialize_attachment(attachment)
        for attachment in Attachment.objects.filter(
            content_type=content_type,
            object_id=instance.pk,
        ).order_by("attachment_type", "pk")
    ]


def claim_payment_balance(claim):
    if claim.expected_total_price is None:
        return None
    return claim.expected_total_price - claim_total_paid(claim)


def claim_total_paid(claim):
    return getattr(claim, "computed_total_paid_amount", claim.total_paid_amount)


def serialize_member(member, include_claim_counts=False, include_attachments=False):
    data = {
        "id": member.id,
        "membership_number": member.membership_number,
        "first_name": member.first_name,
        "last_name": member.last_name,
        "full_name": str(member),
        "father_name": member.father_name,
        "birth_date": date_or_none(member.birth_date),
        "birth_date_display": format_jalali(member.birth_date),
        "national_id": member.national_id,
        "birth_certificate_number": member.birth_certificate_number,
        "address": member.address,
        "share_amount": member.share_amount,
        "is_primary_member": member.is_primary_member,
        "is_ministry_list_member": member.is_ministry_list_member,
        "notes": member.notes,
        "created_at": member.created_at.isoformat(),
        "created_at_display": format_jalali(member.created_at),
        "updated_at": member.updated_at.isoformat(),
        "updated_at_display": format_jalali(member.updated_at),
    }
    if include_claim_counts:
        data.update(
            {
                "claim_count": getattr(member, "claim_count", 0),
                "total_claimed_area": getattr(member, "total_claimed_area", None),
                "total_paid_amount": getattr(member, "total_paid_amount", Decimal("0")),
            }
        )
    data["display_fields"] = [
        ("شماره عضویت", member.membership_number or "-"),
        ("نام", member.first_name or "-"),
        ("نام خانوادگی", member.last_name or "-"),
        ("نام پدر", member.father_name or "-"),
        ("تاریخ تولد", format_jalali(member.birth_date)),
        ("کد ملی", member.national_id or "-"),
        ("شماره شناسنامه", member.birth_certificate_number or "-"),
        ("میزان سهم", member.share_amount if member.share_amount is not None else "-"),
        ("عضو اصلی", yes_no(member.is_primary_member)),
        ("عضو فهرست وزارت تعاون", yes_no(member.is_ministry_list_member)),
    ]
    if include_attachments:
        data["attachments"] = attachments_for(member)
    return data


def serialize_payment(payment, include_attachments=False):
    data = {
        "id": payment.id,
        "claim_id": payment.claim_id,
        "paid_at": date_or_none(payment.paid_at),
        "paid_at_display": format_jalali(payment.paid_at),
        "amount": payment.amount,
        "destination_account_id": payment.destination_account_id,
        "destination_account": (
            payment.destination_account.account_name if payment.destination_account_id else None
        ),
        "receipt_number": payment.receipt_number,
        "status": payment.status,
        "status_label": choice_label(payment, "status"),
        "status_badge": badge_class(payment.status),
        "notes": payment.notes,
        "created_at": payment.created_at.isoformat(),
        "created_at_display": format_jalali(payment.created_at),
        "updated_at": payment.updated_at.isoformat(),
        "updated_at_display": format_jalali(payment.updated_at),
    }
    if include_attachments:
        data["attachments"] = attachments_for(payment)
    return data


def serialize_document(document, include_attachments=False):
    if document is None:
        return None
    data = {
        "id": document.id,
        "claim_id": document.claim_id,
        "document_number": document.document_number,
        "document_date": date_or_none(document.document_date),
        "document_date_display": format_jalali(document.document_date),
        "status": document.status,
        "status_label": choice_label(document, "status"),
        "status_badge": badge_class(document.status),
        "notes": document.notes,
        "created_at": document.created_at.isoformat(),
        "created_at_display": format_jalali(document.created_at),
        "updated_at": document.updated_at.isoformat(),
        "updated_at_display": format_jalali(document.updated_at),
    }
    display_fields = []
    for field in document._meta.fields:
        if field.name in {"id", "claim", "created_at", "updated_at"}:
            continue
        if field.name in data or field.name in {"claim", "created_at", "updated_at"}:
            value = data[field.name]
        else:
            value = getattr(document, field.name)
            if field.is_relation:
                value = getattr(document, field.attname)
            elif hasattr(value, "isoformat"):
                value = value.isoformat()
            data[field.name] = value

        display_value = getattr(document, field.name)
        if field.choices:
            display_value = choice_label(document, field.name)
        elif field.get_internal_type() == "DateField":
            display_value = format_jalali(display_value)
        elif field.get_internal_type() == "BooleanField":
            display_value = yes_no(display_value)
        elif field.is_relation:
            display_value = str(display_value) if display_value else "-"
        elif display_value in (None, ""):
            display_value = "-"
        display_fields.append({"label": str(field.verbose_name), "value": display_value})
    data["display_fields"] = display_fields
    data["display_fields"].extend(
        [
            {"label": "تاریخ ایجاد", "value": format_jalali(document.created_at)},
            {"label": "آخرین ویرایش", "value": format_jalali(document.updated_at)},
        ]
    )
    data["attachments"] = attachments_for(document) if include_attachments else []
    return data


def get_related_or_none(obj, related_name):
    try:
        return getattr(obj, related_name)
    except ObjectDoesNotExist:
        return None


def serialize_claim_row(claim):
    data = {
        "id": claim.id,
        "file_number": claim.file_number,
        "member": serialize_member(claim.member),
        "land_allocation_reference": (
            {"id": claim.land_allocation_reference_id, "code": claim.land_allocation_reference.code}
            if claim.land_allocation_reference
            else None
        ),
        "primary_evidence_type": claim.primary_evidence_type,
        "primary_evidence_type_label": choice_label(claim, "primary_evidence_type"),
        "allocated_area_sqm": claim.allocated_area_sqm,
        "entitlement_units": claim.entitlement_units,
        "is_free_buyer": claim.is_free_buyer,
        "is_free_buyer_label": yes_no(claim.is_free_buyer),
        "status": claim.status,
        "status_label": choice_label(claim, "status"),
        "status_badge": badge_class(claim.status),
        "expected_total_price": claim.expected_total_price,
        "total_paid_amount": claim_total_paid(claim),
        "payment_balance": claim_payment_balance(claim),
        "payment_count": getattr(claim, "payment_count", None),
        "has_union_card": getattr(claim, "has_union_card", False),
        "has_power_of_attorney": getattr(claim, "has_power_of_attorney", False),
        "has_notarial_transfer_deed": getattr(claim, "has_notarial_transfer_deed", False),
        "has_registered_ownership_deed": getattr(claim, "has_registered_ownership_deed", False),
        "has_any_payment": getattr(claim, "has_any_payment", False),
        "has_any_attachment": getattr(claim, "has_any_attachment", False),
        "created_at": claim.created_at.isoformat(),
        "created_at_display": format_jalali(claim.created_at),
        "updated_at": claim.updated_at.isoformat(),
        "updated_at_display": format_jalali(claim.updated_at),
    }
    data["display_fields"] = [
        ("شماره پرونده", claim.file_number or "-"),
        ("عضو", str(claim.member)),
        (
            "شناسه تخصیص زمین",
            claim.land_allocation_reference.code if claim.land_allocation_reference else "-",
        ),
        ("منشاء اصلی ادعا", choice_label(claim, "primary_evidence_type")),
        ("مساحت واگذار شده", claim.allocated_area_sqm if claim.allocated_area_sqm is not None else "-"),
        ("تعداد سهم/امتیاز", claim.entitlement_units if claim.entitlement_units is not None else "-"),
        ("خریدار آزاد/غیرعضو", yes_no(claim.is_free_buyer)),
        ("وضعیت ادعا", choice_label(claim, "status")),
        ("قیمت کل مورد انتظار به تومان", claim.expected_total_price if claim.expected_total_price is not None else "-"),
        ("مجموع پرداختی به تومان", claim_total_paid(claim)),
        ("مانده بدهی به تومان", claim_payment_balance(claim) if claim_payment_balance(claim) is not None else "-"),
        ("تاریخ ایجاد", format_jalali(claim.created_at)),
        ("آخرین ویرایش", format_jalali(claim.updated_at)),
    ]
    return data


def serialize_claim_detail(claim):
    data = serialize_claim_row(claim)
    member = serialize_member(claim.member, include_attachments=True)
    member["phones"] = [
        {
            "id": phone.id,
            "phone_number": phone.phone_number,
            "phone_type": phone.phone_type,
            "phone_type_label": choice_label(phone, "phone_type"),
        }
        for phone in claim.member.phones.all()
    ]
    data["member"] = member
    data["notes"] = claim.notes
    data["partners"] = [serialize_claim_row(partner) for partner in claim.partners.all()]
    data["documents"] = {}
    data["document_sections"] = []
    for key, (_model, _form, related_name) in DOCUMENT_TYPES.items():
        document = serialize_document(
            get_related_or_none(claim, related_name),
            include_attachments=True,
        )
        data["documents"][key] = document
        data["document_sections"].append(
            {
                "type": key,
                "label": DOCUMENT_TYPE_LABELS[key],
                "record": document,
            }
        )
    data["payments"] = [serialize_payment(payment, include_attachments=True) for payment in claim.payments.all()]
    data["attachments"] = attachments_for(claim)
    data["all_attachments"] = [
        {**attachment, "source_label": "پرونده"}
        for attachment in data["attachments"]
    ]
    data["all_attachments"].extend(
        {**attachment, "source_label": "عضو"}
        for attachment in member["attachments"]
    )
    for document in data["document_sections"]:
        if document["record"]:
            data["all_attachments"].extend(
                {**attachment, "source_label": document["label"]}
                for attachment in document["record"]["attachments"]
            )
    for payment in data["payments"]:
        data["all_attachments"].extend(
            {**attachment, "source_label": "پرداخت"}
            for attachment in payment["attachments"]
        )
    return data


def list_claims(params):
    queryset = apply_claim_search(claim_queryset(), params.get("q"))
    queryset = apply_claim_filters(queryset, params)
    queryset = apply_sort(queryset, params.get("sort", "-updated_at"), CLAIM_SORTS, "updated_at")
    paged = paginate(queryset, params.get("page"), params.get("page_size"))
    return {
        "results": [serialize_claim_row(claim) for claim in paged["items"]],
        "pagination": paged["pagination"],
    }


def get_claim_detail(pk):
    claim = get_object_or_404(
        claim_queryset().prefetch_related(
            "partners",
            "member__phones",
            Prefetch("payments", queryset=Payment.objects.select_related("destination_account")),
        ),
        pk=pk,
    )
    return serialize_claim_detail(claim)


def create_claim(data):
    claim = save_model_form(OwnershipClaimForm, data)
    return serialize_claim_detail(claim_queryset().get(pk=claim.pk))


def update_claim(pk, data):
    claim = get_object_or_404(OwnershipClaim, pk=pk)
    updated = save_model_form(OwnershipClaimForm, data, instance=claim)
    return serialize_claim_detail(claim_queryset().get(pk=updated.pk))


def delete_claim(pk):
    claim = get_object_or_404(OwnershipClaim.objects.select_related("member"), pk=pk)
    try:
        return delete_claim_aggregate(claim)
    except DeletionBlockedError as exc:
        raise ServiceValidationError({"delete": [str(exc)]}, status_code=409) from exc


MEMBER_SORTS = {
    "membership_number": "membership_number",
    "last_name": "last_name",
    "national_id": "national_id",
    "claim_count": "claim_count",
    "total_claimed_area": "total_claimed_area",
    "total_paid": "total_paid_amount",
    "updated_at": "updated_at",
}


def member_queryset():
    return Member.objects.annotate(
        claim_count=Count("ownership_claims", distinct=True),
        total_claimed_area=Sum("ownership_claims__allocated_area_sqm"),
        total_paid_amount=Coalesce(Sum("ownership_claims__payments__amount"), Decimal("0")),
    )


def apply_member_filters(queryset, params):
    search = params.get("q")
    if search:
        queryset = queryset.filter(
            Q(first_name__icontains=search)
            | Q(last_name__icontains=search)
            | Q(father_name__icontains=search)
            | Q(national_id__icontains=search)
            | Q(membership_number__icontains=search)
            | Q(birth_certificate_number__icontains=search)
            | Q(phones__phone_number__icontains=search)
        ).distinct()

    for param_name, field_name in {
        "is_primary_member": "is_primary_member",
        "is_ministry_list_member": "is_ministry_list_member",
    }.items():
        parsed = to_bool(params.get(param_name))
        if parsed is not None:
            queryset = queryset.filter(**{field_name: parsed})

    has_claim = to_bool(params.get("has_claim"))
    if has_claim is True:
        queryset = queryset.filter(claim_count__gt=0)
    elif has_claim is False:
        queryset = queryset.filter(claim_count=0)

    if to_bool(params.get("has_multiple_claims")) is True:
        queryset = queryset.filter(claim_count__gt=1)
    return queryset


def list_members(params):
    queryset = apply_member_filters(member_queryset(), params)
    queryset = apply_sort(queryset, params.get("sort", "last_name"), MEMBER_SORTS, "last_name")
    paged = paginate(queryset, params.get("page"), params.get("page_size"))
    return {
        "results": [serialize_member(member, include_claim_counts=True) for member in paged["items"]],
        "pagination": paged["pagination"],
    }


def get_member_detail(pk):
    member = get_object_or_404(member_queryset(), pk=pk)
    return {
        **serialize_member(member, include_claim_counts=True, include_attachments=True),
        "phones": [
            {
                "id": phone.id,
                "phone_number": phone.phone_number,
                "phone_type": phone.phone_type,
                "phone_type_label": choice_label(phone, "phone_type"),
            }
            for phone in member.phones.all()
        ],
        "claims": [serialize_claim_row(claim) for claim in claim_queryset().filter(member=member)],
    }


def create_member(data):
    return get_member_detail(save_model_form(MemberForm, data).pk)


def update_member(pk, data):
    member = get_object_or_404(Member, pk=pk)
    return get_member_detail(save_model_form(MemberForm, data, instance=member).pk)


def delete_member(pk):
    member = get_object_or_404(Member, pk=pk)
    try:
        return delete_member_aggregate(member)
    except DeletionBlockedError as exc:
        raise ServiceValidationError({"delete": [str(exc)]}, status_code=409) from exc


def list_claim_payments(claim_pk):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    return [serialize_payment(payment) for payment in claim.payments.all()]


def get_payment_detail(pk):
    return serialize_payment(get_object_or_404(Payment, pk=pk))


def create_payment(claim_pk, data):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    return serialize_payment(save_model_form(PaymentForm, data, extra_fields={"claim": claim}))


def update_payment(pk, data):
    payment = get_object_or_404(Payment, pk=pk)
    return serialize_payment(save_model_form(PaymentForm, data, instance=payment))


def delete_payment(pk):
    get_object_or_404(Payment, pk=pk).delete()


def document_config(document_type):
    config = DOCUMENT_TYPES.get(document_type)
    if not config:
        raise ServiceValidationError({"document_type": ["Unknown document type."]}, status_code=404)
    return config


def get_claim_document(claim_pk, document_type):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    _model, _form, related_name = document_config(document_type)
    return serialize_document(get_related_or_none(claim, related_name))


def create_claim_document(claim_pk, document_type, data):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    _model, form_class, related_name = document_config(document_type)
    if get_related_or_none(claim, related_name) is not None:
        raise ServiceValidationError({"document": ["This claim already has this document type."]}, status_code=409)
    return serialize_document(save_model_form(form_class, data, extra_fields={"claim": claim}))


def update_claim_document(claim_pk, document_type, data):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    _model, form_class, related_name = document_config(document_type)
    document = get_related_or_none(claim, related_name)
    if document is None:
        raise ServiceValidationError({"document": ["Document does not exist."]}, status_code=404)
    return serialize_document(save_model_form(form_class, data, instance=document))


def delete_claim_document(claim_pk, document_type):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    _model, _form, related_name = document_config(document_type)
    document = get_related_or_none(claim, related_name)
    if document is None:
        raise ServiceValidationError({"document": ["Document does not exist."]}, status_code=404)
    document.delete()


def dashboard_summary():
    claims = claim_queryset()
    return {
        "total_claims": claims.count(),
        "total_members": Member.objects.count(),
        "needs_review_claims": claims.filter(status=OwnershipClaimStatus.NEEDS_REVIEW).count(),
        "suspicious_claims": claims.filter(
            status__in=[
                OwnershipClaimStatus.SUSPICIOUS,
                OwnershipClaimStatus.SUSPECTED_FORGERY,
                OwnershipClaimStatus.CONFIRMED_FORGERY,
            ]
        ).count(),
        "claims_with_no_document": claims.filter(
            has_union_card=False,
            has_power_of_attorney=False,
            has_notarial_transfer_deed=False,
            has_registered_ownership_deed=False,
        ).count(),
        "claims_with_no_payment": claims.filter(has_any_payment=False).count(),
        "total_claimed_area": claims.aggregate(total=Sum("allocated_area_sqm"))["total"] or Decimal("0"),
        "total_paid_amount": Payment.objects.aggregate(total=Sum("amount"))["total"] or Decimal("0"),
    }


def status_distribution():
    counts = dict(OwnershipClaim.objects.values_list("status").annotate(count=Count("id")))
    return [
        {"status": value, "label": label, "count": counts.get(value, 0)}
        for value, label in OwnershipClaimStatus.choices
    ]


def document_coverage():
    claims = claim_queryset()
    return {
        "total_claims": claims.count(),
        "union_card": claims.filter(has_union_card=True).count(),
        "power_of_attorney": claims.filter(has_power_of_attorney=True).count(),
        "notarial_transfer_deed": claims.filter(has_notarial_transfer_deed=True).count(),
        "registered_ownership_deed": claims.filter(has_registered_ownership_deed=True).count(),
    }


def allocation_reference_distribution(limit=20):
    return list(
        LandAllocationReference.objects.annotate(claim_count=Count("ownership_claims"))
        .filter(claim_count__gt=0)
        .order_by("-claim_count", "code")
        .values("id", "code", "claim_count")[:limit]
    )


def payment_timeline():
    return list(
        Payment.objects.exclude(paid_at__isnull=True)
        .values("paid_at__year", "paid_at__month")
        .annotate(total=Sum("amount"), count=Count("id"))
        .order_by("paid_at__year", "paid_at__month")
    )


def duplicate_values(queryset, field_name, label):
    return [
        {"field": label, "value": row[field_name], "count": row["count"]}
        for row in queryset.exclude(**{field_name: ""})
        .exclude(**{field_name: None})
        .values(field_name)
        .annotate(count=Count("id"))
        .filter(count__gt=1)
        .order_by(field_name)
    ]


def duplicate_report():
    duplicates = []
    duplicates.extend(duplicate_values(Member.objects, "national_id", "national_id"))
    duplicates.extend(duplicate_values(MemberPhone.objects, "phone_number", "phone_number"))
    duplicates.extend(duplicate_values(UnionCard.objects, "card_number", "card_number"))
    duplicates.extend(duplicate_values(PowerOfAttorney.objects, "poa_number", "poa_number"))
    duplicates.extend(duplicate_values(PowerOfAttorney.objects, "poa_serial", "poa_serial"))
    duplicates.extend(duplicate_values(NotarialTransferDeed.objects, "deed_number", "deed_number"))
    duplicates.extend(duplicate_values(NotarialTransferDeed.objects, "deed_serial", "deed_serial"))
    duplicates.extend(duplicate_values(RegisteredOwnershipDeed.objects, "registered_reference", "registered_reference"))
    duplicates.extend(duplicate_values(RegisteredOwnershipDeed.objects, "ownership_booklet_number", "ownership_booklet_number"))
    duplicates.extend(duplicate_values(RegisteredOwnershipDeed.objects, "registration_number", "registration_number"))
    duplicates.extend(duplicate_values(Payment.objects, "receipt_number", "receipt_number"))
    return duplicates


def missing_documents_report():
    claims = claim_queryset().filter(
        Q(has_union_card=False)
        | Q(has_power_of_attorney=False)
        | Q(has_notarial_transfer_deed=False)
        | Q(has_registered_ownership_deed=False)
    )
    return [serialize_claim_row(claim) for claim in claims.order_by("file_number")]


def missing_payments_report():
    return [serialize_claim_row(claim) for claim in claim_queryset().filter(has_any_payment=False).order_by("file_number")]
