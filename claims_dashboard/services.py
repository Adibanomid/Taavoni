from decimal import Decimal

from django.core.exceptions import FieldError, ObjectDoesNotExist, ValidationError
from django.core.paginator import EmptyPage, Paginator
from django.db import IntegrityError
from django.db.models import BooleanField, Count, ExpressionWrapper, Exists, F, OuterRef, Prefetch, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from ownership_claims.models import (
    ClaimAttachment,
    attachments_manager,
    ClaimMembership,
    LandAllocationReference,
    Region,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)

from .forms import (
    MemberForm,
    NotarialTransferDeedForm,
    OwnershipClaimForm,
    PaymentForm,
    PowerOfAttorneyForm,
    RegisteredOwnershipDeedForm,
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


# (model, form_class, related_name, is_many)
DOCUMENT_TYPES = {
    "power-of-attorney": (PowerOfAttorney, PowerOfAttorneyForm, "powers_of_attorney", True),
    "notarial-transfer-deed": (NotarialTransferDeed, NotarialTransferDeedForm, "notarial_transfer_deeds", True),
    # Registered deeds belong to a بنچاق, not to the claim: related_name is None
    # and claim_document_manager() resolves them through their بنچاق.
    "registered-ownership-deed": (RegisteredOwnershipDeed, RegisteredOwnershipDeedForm, None, True),
}


def claim_document_manager(claim, document_type):
    """Queryset of one claim's documents of the given type."""
    model, _form, related_name, _is_many = DOCUMENT_TYPES[document_type]
    if related_name is None:
        return model.objects.filter(notarial_transfer_deed__claim=claim)
    return getattr(claim, related_name).all()

DOCUMENT_TYPE_LABELS = {
    "power-of-attorney": "وکالتنامه",
    "notarial-transfer-deed": "بنچاق",
    "registered-ownership-deed": "سند مالکیت ثبتی",
}

CLAIM_SORT_OPTIONS = [
    ("-updated_at", "آخرین ویرایش"),
    ("file_number", "شماره عضویت - صعودی"),
    ("-file_number", "شماره عضویت - نزولی"),
    ("allocation_reference", "منشاء تفویض وکالت"),
    ("-allocated_area", "مساحت - بیشترین"),
    ("-total_paid", "واریز - بیشترین"),
    ("status", "وضعیت پرونده عضویت"),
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
        "regions": [{"id": "none", "name": "بدون منطقه"}, *list(Region.objects.values("id", "name"))],
        "allocation_references": list(
            LandAllocationReference.objects.order_by("code").values("id", "code")
        ),
        "sorts": [
            {"value": value, "label": label}
            for value, label in CLAIM_SORT_OPTIONS
        ],
        "owner_flags": [{"value": value, "label": label} for value, label in CLAIM_OWNER_FLAG_LABELS],
        "document_flags": [{"value": value, "label": label} for value, label in CLAIM_DOCUMENT_FLAG_LABELS],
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


def claim_queryset():
    attachment_exists = ClaimAttachment.objects.filter(owner_id=OuterRef("pk"))
    return (
        OwnershipClaim.objects.select_related("land_allocation_reference", "region")
        .annotate(
            computed_total_paid_amount=Coalesce(Sum("payments__amount"), Decimal("0")),
            payment_count=Count("payments", distinct=True),
            has_power_of_attorney=Exists(PowerOfAttorney.objects.filter(claim=OuterRef("pk"))),
            has_notarial_transfer_deed=Exists(NotarialTransferDeed.objects.filter(claim=OuterRef("pk"))),
            has_registered_ownership_deed=Exists(
                RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim=OuterRef("pk"))
            ),
            has_any_payment=Exists(Payment.objects.filter(claim=OuterRef("pk"))),
            has_any_attachment=Exists(attachment_exists),
            has_union_card_image=ExpressionWrapper(
                Q(union_card_image__isnull=False) & ~Q(union_card_image=""),
                output_field=BooleanField(),
            ),
        )
    )


def apply_claim_search(queryset, search):
    if not search:
        return queryset
    search = search.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    query = (
        Q(file_number__icontains=search)
        | Q(region__name__icontains=search)
        | Q(members__first_name__icontains=search)
        | Q(members__last_name__icontains=search)
        | Q(members__father_name__icontains=search)
        | Q(members__national_id__icontains=search)
        | Q(members__membership_number__icontains=search)
        | Q(members__birth_certificate_number__icontains=search)
        | Q(land_allocation_reference__code__icontains=search)
        | Q(powers_of_attorney__poa_number__icontains=search)
        | Q(powers_of_attorney__poa_serial__icontains=search)
        | Q(notarial_transfer_deeds__deed_number__icontains=search)
        | Q(notarial_transfer_deeds__deed_serial__icontains=search)
        | Q(notarial_transfer_deeds__registered_ownership_deeds__ownership_booklet_number__icontains=search)
        | Q(notarial_transfer_deeds__registered_ownership_deeds__registration_number__icontains=search)
        | Q(payments__receipt_number__icontains=search)
    )
    from ownership_claims.claim_numbers import split_claim_number
    try:
        number, region_name = split_claim_number(search)
        if region_name:
            query |= Q(file_number=number, region__name=region_name)
    except ValueError:
        pass
    return queryset.filter(query).distinct()


# Options of the combined "flags" filter on the claims list (all AND-ed).
CLAIM_FLAG_FILTERS = {
    "primary": "is_primary_member",
    "ministry": "is_ministry_list_member",
    "card": "has_union_card_image",
    "poa": "has_power_of_attorney",
    "notarial": "has_notarial_transfer_deed",
    "registered": "has_registered_ownership_deed",
}
CLAIM_OWNER_FLAG_LABELS = [
    ("primary", "عضو اصلی"),
    ("ministry", "عضو لیست وزارت تعاون"),
]
CLAIM_DOCUMENT_FLAG_LABELS = [
    ("card", "شامل کارت"),
    ("poa", "شامل وکالتنامه"),
    ("notarial", "شامل بنچاق"),
    ("registered", "شامل سند ثبتی"),
    ("none", "فاقد هرگونه مستند"),
]
CLAIM_FLAG_LABELS = CLAIM_OWNER_FLAG_LABELS + CLAIM_DOCUMENT_FLAG_LABELS


def _param_list(params, key):
    getlist = getattr(params, "getlist", None)
    values = getlist(key) if getlist else params.get(key) or []
    if isinstance(values, str):
        values = [values]
    return [value for value in values if value]


def _requested_flags(params):
    getlist = getattr(params, "getlist", None)
    values = getlist("flag") if getlist else params.get("flag") or []
    if isinstance(values, str):
        values = [values]
    seen = []
    for value in values:
        if (value in CLAIM_FLAG_FILTERS or value == "none") and value not in seen:
            seen.append(value)
    return seen


def apply_claim_filters(queryset, params):
    statuses = _param_list(params, "status")
    if statuses and set(statuses) != {value for value, _ in OwnershipClaimStatus.choices}:
        queryset = queryset.filter(status__in=statuses)
    regions = _param_list(params, "region")
    if regions:
        region_ids = [int(value) for value in regions if str(value).isdigit()]
        condition = Q(region_id__in=region_ids)
        if "none" in regions:
            condition |= Q(region__isnull=True)
        queryset = queryset.filter(condition)
    references = _param_list(params, "allocation_reference")
    if references:
        every_reference = {str(pk) for pk in LandAllocationReference.objects.values_list("pk", flat=True)}
        # Picking every option is the same as not filtering (also keeps claims
        # without a reference in the list).
        if not every_reference or set(references) != every_reference:
            queryset = queryset.filter(land_allocation_reference_id__in=references)
    value = params.get("primary_evidence_type")
    if value:
        queryset = queryset.filter(primary_evidence_type=value)

    bool_filters = {
        "has_card": "has_union_card_image",
        "has_poa": "has_power_of_attorney",
        "has_notarial_deed": "has_notarial_transfer_deed",
        "has_registered_deed": "has_registered_ownership_deed",
        "has_payment": "has_any_payment",
        "has_attachment": "has_any_attachment",
        "is_primary_member": "is_primary_member",
        "is_ministry_list_member": "is_ministry_list_member",
    }
    needs_distinct = False
    for param_name, field_name in bool_filters.items():
        parsed = to_bool(params.get(param_name))
        if parsed is not None:
            queryset = queryset.filter(**{field_name: parsed})

    for flag in _requested_flags(params):
        if flag == "none":
            queryset = queryset.filter(
                has_union_card_image=False,
                has_power_of_attorney=False,
                has_notarial_transfer_deed=False,
                has_registered_ownership_deed=False,
            )
        else:
            queryset = queryset.filter(**{CLAIM_FLAG_FILTERS[flag]: True})

    has_payment_balance = to_bool(params.get("has_payment_balance"))
    if has_payment_balance is True:
        queryset = queryset.filter(expected_total_price__gt=F("computed_total_paid_amount"))
    elif has_payment_balance is False:
        queryset = queryset.filter(expected_total_price__lte=F("computed_total_paid_amount"))

    if to_bool(params.get("missing_all_documents")) is True:
        queryset = queryset.filter(
            has_union_card_image=False,
            has_power_of_attorney=False,
            has_notarial_transfer_deed=False,
            has_registered_ownership_deed=False,
        )
    if to_bool(params.get("risk_status")) is True:
        queryset = queryset.filter(status=OwnershipClaimStatus.SUSPECTED_FORGERY)
    if needs_distinct:
        queryset = queryset.distinct()
    return queryset


CLAIM_SORTS = {
    "file_number": ("file_number", "region__name", "pk"),
    "allocation_reference": "land_allocation_reference__code",
    "allocated_area": "allocated_area_sqm",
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
    field_names = allowed_sorts.get(sort_key, allowed_sorts[default_sort])
    if isinstance(field_names, str):
        field_names = (field_names,)
    if descending:
        field_names = tuple(f"-{name}" for name in field_names)
    return queryset.order_by(*field_names, "pk")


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
        "is_image": attachment.is_image,
        "file_url": file_url,
        "sha256": attachment.sha256,
        "uploaded_by": str(attachment.uploaded_by) if attachment.uploaded_by else None,
        "created_at": attachment.created_at.isoformat(),
        "created_at_display": format_jalali(attachment.created_at),
        "updated_at": attachment.updated_at.isoformat(),
        "updated_at_display": format_jalali(attachment.updated_at),
    }


def identity_images_for(member):
    return [dict(serialize_attachment(image), source_label=member.full_name) for image in member.identity_images.all()]


def attachments_for(instance):
    manager = attachments_manager(instance)
    return [dict(serialize_attachment(item), source_label=str(instance)) for item in manager.all()] if manager is not None else []


def claim_payment_balance(claim):
    if claim.expected_total_price is None:
        return None
    return claim.expected_total_price - claim_total_paid(claim)


def claim_total_paid(claim):
    return getattr(claim, "computed_total_paid_amount", claim.total_paid_amount)


def serialize_member(member, include_claim_counts=False, include_attachments=False):
    try:
        photo_url = member.photo.url if member.photo else None
    except (ValueError, AttributeError):
        photo_url = None
    claim_file_numbers = [str(claim) for claim in member.ownership_claims.select_related("region").all()]
    data = {
        "id": member.id,
        "membership_number": member.membership_number,
        "claim_file_numbers": claim_file_numbers,
        "claim_file_numbers_display": "، ".join(claim_file_numbers) if claim_file_numbers else None,
        "first_name": member.first_name,
        "last_name": member.last_name,
        "full_name": str(member),
        "father_name": member.father_name,
        "birth_date": date_or_none(member.birth_date),
        "birth_date_display": format_jalali(member.birth_date),
        "national_id": member.national_id,
        "birth_certificate_number": member.birth_certificate_number,
        "address": member.address,
        "photo_url": photo_url,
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
        ("نام", member.first_name or "-"),
        ("نام خانوادگی", member.last_name or "-"),
        ("نام پدر", member.father_name or "-"),
        ("شماره شناسنامه", member.birth_certificate_number or "-"),
        ("کد ملی", member.national_id or "-"),
        ("تاریخ تولد", format_jalali(member.birth_date)),
    ]
    if include_attachments:
        data["attachments"] = []
        data["identity_images"] = identity_images_for(member)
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
        "payment_method": payment.payment_method,
        "payment_method_label": payment.get_payment_method_display(),
        "status": payment.status,
        "status_label": payment.get_status_display(),
        "deposit_location": payment.deposit_location,
        "payer_name": payment.payer_name,
        "financial_document_number": payment.financial_document_number,
        "financial_document_year": payment.financial_document_year,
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
        "created_at": document.created_at.isoformat(),
        "created_at_display": format_jalali(document.created_at),
        "updated_at": document.updated_at.isoformat(),
        "updated_at_display": format_jalali(document.updated_at),
    }
    # Match the physical-document order used by authoring forms.
    other_fields = []
    date_entry = None
    for field in document._meta.fields:
        if field.name in {"id", "claim", "notarial_transfer_deed", "created_at", "updated_at"}:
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

        if field.name == "date":
            data["date_display"] = display_value
            date_entry = {"label": "تاریخ", "value": display_value}
        else:
            other_fields.append((field.name, {"label": str(field.verbose_name), "value": display_value}))

    if date_entry:
        other_fields.append(("date", date_entry))
    if isinstance(document, PowerOfAttorney):
        order = ["sequence", "principal_name", "attorney_name", "poa_number", "date", "poa_serial", "notary_office_number", "notary_city"]
    elif isinstance(document, NotarialTransferDeed):
        order = ["transferor_name", "transferee_name", "deed_number", "date", "deed_serial", "notary_office_number", "notary_city"]
    else:
        order = ["ownership_booklet_number", "registration_number", "registry_book_number", "registry_page_number", "based_on_deed_number", "registered_owner_name", "date", "based_on_notary_office_number"]
    rank = {name: index for index, name in enumerate(order)}
    display_fields = [entry for name, entry in sorted(other_fields, key=lambda pair: rank.get(pair[0], len(rank)))]
    data["wide_parties"] = isinstance(document, NotarialTransferDeed)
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
    members = list(claim.members.all())
    data = {
        "id": claim.id,
        "file_number": claim.file_number,
        "file_number_display": str(claim),
        "region": {"id": claim.region_id, "name": claim.region.name} if claim.region_id else None,
        "members": [serialize_member(member) for member in members],
        "members_display": "، ".join(str(member) for member in members),
        "land_allocation_reference": (
            {"id": claim.land_allocation_reference_id, "code": claim.land_allocation_reference.code}
            if claim.land_allocation_reference
            else None
        ),
        "primary_evidence_type": claim.primary_evidence_type,
        "primary_evidence_type_label": choice_label(claim, "primary_evidence_type"),
        "allocated_area_sqm": claim.allocated_area_sqm,
        "status": claim.status,
        "status_label": choice_label(claim, "status"),
        "status_badge": badge_class(claim.status),
        "expected_total_price": claim.expected_total_price,
        "total_paid_amount": claim_total_paid(claim),
        "payment_balance": claim_payment_balance(claim),
        "payment_count": getattr(claim, "payment_count", None),
        "has_union_card": claim.has_union_card,
        "is_primary_member": claim.is_primary_member,
        "is_ministry_list_member": claim.is_ministry_list_member,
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
        ("منطقه", claim.region.name if claim.region_id else "-"),
        ("اشخاص", data["members_display"] or "-"),
        (
            "منشاء تفویض وکالت",
            claim.land_allocation_reference.code if claim.land_allocation_reference else "-",
        ),
        ("مستند اصلی عضویت", choice_label(claim, "primary_evidence_type")),
        ("مساحت واگذار شده", claim.allocated_area_sqm if claim.allocated_area_sqm is not None else "-"),
        ("قیمت کل مورد انتظار به ریال", claim.expected_total_price if claim.expected_total_price is not None else "-"),
        ("عضو اصلی", yes_no(claim.is_primary_member)),
        ("عضو لیست وزارت تعاون", yes_no(claim.is_ministry_list_member)),
        ("کارت تعاونی", yes_no(claim.has_union_card)),
        ("وضعیت پرونده عضویت", choice_label(claim, "status")),
        ("مجموع واریزی به ریال", claim_total_paid(claim)),
        ("مانده بدهی به ریال", claim_payment_balance(claim) if claim_payment_balance(claim) is not None else "-"),
        ("تاریخ ایجاد", format_jalali(claim.created_at)),
        ("آخرین ویرایش", format_jalali(claim.updated_at)),
    ]
    return data


def serialize_claim_detail(claim):
    data = serialize_claim_row(claim)
    memberships = claim.claim_memberships.select_related("member").order_by("pk")
    members = []
    for membership in memberships:
        member_data = serialize_member(membership.member, include_attachments=True)
        member_data["share"] = membership.share
        member_data["share_percent"] = (
            int((membership.share * 100).to_integral_value()) if membership.share is not None else None
        )
        member_data["phones"] = [
            {
                "id": phone.id,
                "phone_number": phone.phone_number,
                "phone_type": phone.phone_type,
                "phone_type_label": choice_label(phone, "phone_type"),
            }
            for phone in membership.member.phones.all()
        ]
        members.append(member_data)
    data["members"] = members
    data["notes"] = claim.notes
    data["union_card_image_url"] = None
    try:
        if claim.union_card_image:
            data["union_card_image_url"] = claim.union_card_image.url
    except (ValueError, AttributeError):
        pass
    data["documents"] = {}
    data["document_sections"] = []
    for key in ("power-of-attorney", "notarial-transfer-deed"):
        queryset = claim_document_manager(claim, key)
        if key == "power-of-attorney":
            queryset = queryset.order_by("sequence")
        records = [serialize_document(doc, include_attachments=True) for doc in queryset]
        if key == "notarial-transfer-deed":
            # Registered deeds hang off their بنچاق: nest them in each record.
            for record, deed in zip(records, queryset):
                record["registered_deeds"] = [
                    serialize_document(registered, include_attachments=True)
                    for registered in deed.registered_ownership_deeds.all()
                ]
        data["documents"][key] = records
        data["document_sections"].append(
            {
                "type": key,
                "label": DOCUMENT_TYPE_LABELS[key],
                "is_many": True,
                "records": records,
            }
        )
    data["documents"]["registered-ownership-deed"] = [
        registered for record in data["documents"]["notarial-transfer-deed"] for registered in record["registered_deeds"]
    ]
    data["payments"] = [serialize_payment(payment, include_attachments=True) for payment in claim.payments.all()]
    data["attachments"] = attachments_for(claim)
    data["all_attachments"] = [
        {**attachment, "source_label": "عضویت"}
        for attachment in data["attachments"]
    ]
    data["payment_attachments"] = [
        dict(attachment, source_label=payment["receipt_number"] or str(payment["id"]))
        for payment in data["payments"] for attachment in payment["attachments"]
    ]
    for section in data["document_sections"]:
        section["attachments"] = []
        for record in section["records"]:
            section["attachments"].extend(dict(item, source_label=f"{section['label']} {record['id']}") for item in record["attachments"])
            for registered in record.get("registered_deeds", []):
                section["attachments"].extend(dict(item, source_label=f"{DOCUMENT_TYPE_LABELS['registered-ownership-deed']} {registered['id']}") for item in registered["attachments"])
    data["payment_attachment_count"] = sum(len(payment["attachments"]) for payment in data["payments"])
    for document in data["document_sections"]:
        for record in document["records"]:
            data["all_attachments"].extend(
                {**attachment, "source_label": document["label"]}
                for attachment in record["attachments"]
            )
            for registered in record.get("registered_deeds", []):
                data["all_attachments"].extend(
                    {**attachment, "source_label": DOCUMENT_TYPE_LABELS["registered-ownership-deed"]}
                    for attachment in registered["attachments"]
                )
    for payment in data["payments"]:
        data["all_attachments"].extend(
            {**attachment, "source_label": "واریز"}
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
            "claim_memberships__member__phones",
            "powers_of_attorney",
            "notarial_transfer_deeds__registered_ownership_deeds",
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
    claim = get_object_or_404(OwnershipClaim, pk=pk)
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
    ).prefetch_related("ownership_claims")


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
        "claims": [serialize_claim_row(claim) for claim in claim_queryset().filter(members=member)],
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
    data = data.copy()
    if "payer_name" not in data:
        membership = claim.claim_memberships.select_related("member").order_by("pk").first()
        data["payer_name"] = membership.member.full_name if membership else ""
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


def get_claim_document(claim_pk, document_type, document_pk=None):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    document_config(document_type)
    manager = claim_document_manager(claim, document_type)
    if document_pk is not None:
        return serialize_document(get_object_or_404(manager, pk=document_pk))
    if document_type == "power-of-attorney":
        manager = manager.order_by("sequence")
    return [serialize_document(doc) for doc in manager]


def _registered_deed_parent(claim, data):
    """The بنچاق a new registered deed is attached to; it must belong to the claim."""
    parent_id = data.get("notarial_transfer_deed")
    parent = claim.notarial_transfer_deeds.filter(pk=parent_id).first() if parent_id else None
    if parent is None:
        raise ServiceValidationError(
            {"notarial_transfer_deed": ["سند مالکیت ثبتی باید به یکی از بنچاق‌های همین عضویت وصل شود."]}
        )
    return parent


def create_claim_document(claim_pk, document_type, data):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    _model, form_class, _related_name, _is_many = document_config(document_type)
    if document_type == "registered-ownership-deed":
        extra = {"notarial_transfer_deed": _registered_deed_parent(claim, data)}
    else:
        extra = {"claim": claim}
    return serialize_document(save_model_form(form_class, data, extra_fields=extra))


def update_claim_document(claim_pk, document_type, data, document_pk=None):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    document_config(document_type)
    if document_pk is None:
        raise ServiceValidationError({"document": ["A document id is required for this document type."]}, status_code=400)
    document = get_object_or_404(claim_document_manager(claim, document_type), pk=document_pk)
    return serialize_document(save_model_form(DOCUMENT_TYPES[document_type][1], data, instance=document))


def delete_claim_document(claim_pk, document_type, document_pk=None):
    claim = get_object_or_404(OwnershipClaim, pk=claim_pk)
    document_config(document_type)
    if document_pk is None:
        raise ServiceValidationError({"document": ["A document id is required for this document type."]}, status_code=400)
    get_object_or_404(claim_document_manager(claim, document_type), pk=document_pk).delete()


def dashboard_summary():
    claims = claim_queryset()
    return {
        "total_claims": claims.count(),
        "total_members": Member.objects.count(),
        "needs_review_claims": claims.filter(status=OwnershipClaimStatus.UNCONFIRMED).count(),
        "suspicious_claims": claims.filter(status=OwnershipClaimStatus.SUSPECTED_FORGERY).count(),
        "claims_with_no_document": claims.filter(
            has_union_card_image=False,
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
        "union_card": claims.filter(has_union_card_image=True).count(),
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
    duplicates.extend(duplicate_values(PowerOfAttorney.objects, "poa_number", "poa_number"))
    duplicates.extend(duplicate_values(PowerOfAttorney.objects, "poa_serial", "poa_serial"))
    duplicates.extend(duplicate_values(NotarialTransferDeed.objects, "deed_number", "deed_number"))
    duplicates.extend(duplicate_values(NotarialTransferDeed.objects, "deed_serial", "deed_serial"))
    duplicates.extend(duplicate_values(RegisteredOwnershipDeed.objects, "ownership_booklet_number", "ownership_booklet_number"))
    duplicates.extend(duplicate_values(RegisteredOwnershipDeed.objects, "registration_number", "registration_number"))
    duplicates.extend(duplicate_values(Payment.objects, "receipt_number", "receipt_number"))
    return duplicates


def missing_documents_report():
    claims = claim_queryset().filter(
        Q(has_union_card_image=False)
        | Q(has_power_of_attorney=False)
        | Q(has_notarial_transfer_deed=False)
        | Q(has_registered_ownership_deed=False)
    )
    return [serialize_claim_row(claim) for claim in claims.order_by("file_number")]


def missing_payments_report():
    return [serialize_claim_row(claim) for claim in claim_queryset().filter(has_any_payment=False).order_by("file_number")]
