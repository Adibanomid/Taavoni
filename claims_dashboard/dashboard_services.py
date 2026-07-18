from collections import defaultdict
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Count

from ownership_claims.models import (
    Attachment,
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

from .presentation import format_jalali, gregorian_to_jalali
from .services import apply_claim_filters, apply_claim_search, claim_filter_options, claim_queryset


SUSPICIOUS_STATUSES = {
    OwnershipClaimStatus.SUSPICIOUS,
    OwnershipClaimStatus.SUSPECTED_FORGERY,
    OwnershipClaimStatus.CONFIRMED_FORGERY,
}


def related_or_none(instance, related_name):
    try:
        return getattr(instance, related_name)
    except ObjectDoesNotExist:
        return None


def as_int(value):
    return int(value or 0)


def base_claim_queryset(params):
    queryset = apply_claim_search(claim_queryset(), params.get("q"))
    queryset = apply_claim_filters(queryset, params)
    return queryset.select_related(
        "union_card",
        "power_of_attorney",
        "notarial_transfer_deed",
        "registered_ownership_deed",
    ).order_by("pk")


def claim_row(claim, reason=None, score=None):
    paid = Decimal(claim.computed_total_paid_amount or 0)
    balance = None if claim.expected_total_price is None else Decimal(claim.expected_total_price) - paid
    return {
        "id": claim.pk,
        "file_number": claim.file_number,
        "member": str(claim.member),
        "allocation_reference": claim.land_allocation_reference.code if claim.land_allocation_reference else "-",
        "status": claim.status,
        "status_label": claim.get_status_display(),
        "area": claim.allocated_area_sqm,
        "paid": paid,
        "balance": balance,
        "updated_at": claim.updated_at,
        "updated_at_display": format_jalali(claim.updated_at),
        "reason": reason,
        "score": score,
    }


def document_flags(claim):
    return (
        bool(claim.has_union_card),
        bool(claim.has_power_of_attorney),
        bool(claim.has_notarial_transfer_deed),
        bool(claim.has_registered_ownership_deed),
    )


def document_combination_label(flags):
    known = {
        (False, False, False, False): "بدون مدرک",
        (True, False, False, False): "فقط کارت",
        (False, True, False, False): "فقط وکالتنامه",
        (False, False, True, False): "فقط بنچاق",
        (False, False, False, True): "فقط سند ثبتی",
        (True, True, False, False): "کارت + وکالتنامه",
        (False, True, True, False): "وکالتنامه + بنچاق",
        (False, False, True, True): "بنچاق + سند ثبتی",
        (True, True, True, True): "هر چهار مدرک",
    }
    return known.get(flags, "سایر ترکیب‌ها")


def attachment_coverage_row(label, model, object_ids):
    ids = list(object_ids)
    if not ids:
        return {"label": label, "present": 0, "missing": 0, "total": 0}
    content_type = ContentType.objects.get_for_model(model)
    attached = (
        Attachment.objects.filter(content_type=content_type, object_id__in=ids)
        .values("object_id")
        .distinct()
        .count()
    )
    return {"label": label, "present": attached, "missing": len(ids) - attached, "total": len(ids)}


def duplicate_groups(queryset, field_name, label):
    return [
        {"label": label, "value": row[field_name], "count": row["count"]}
        for row in queryset.exclude(**{field_name: ""})
        .exclude(**{field_name: None})
        .values(field_name)
        .annotate(count=Count("pk"))
        .filter(count__gt=1)
        .order_by("-count", field_name)
    ]


def priority_item(claim):
    reasons = []
    score = 0
    status_scores = {
        OwnershipClaimStatus.CONFIRMED_FORGERY: 100,
        OwnershipClaimStatus.SUSPECTED_FORGERY: 90,
        OwnershipClaimStatus.SUSPICIOUS: 75,
        OwnershipClaimStatus.DISPUTED: 60,
        OwnershipClaimStatus.NEEDS_REVIEW: 45,
    }
    if claim.status in status_scores:
        score += status_scores[claim.status]
        reasons.append(claim.get_status_display())

    registered_deed = related_or_none(claim, "registered_ownership_deed")
    if registered_deed:
        if registered_deed.based_on_match_status == RegisteredOwnershipDeed.MatchStatus.CONFLICTED:
            score += 70
            reasons.append("مغایرت سند مبنا")
        elif registered_deed.based_on_match_status == RegisteredOwnershipDeed.MatchStatus.UNMATCHED:
            score += 50
            reasons.append("فاقد بنچاق مبنا")

    if not any(document_flags(claim)):
        score += 45
        reasons.append("فاقد هرگونه مدرک")
    if not claim.has_any_payment:
        score += 35
        reasons.append("فاقد پرداخت")
    if not claim.has_any_attachment:
        score += 15
        reasons.append("فاقد پیوست پرونده")

    paid = Decimal(claim.computed_total_paid_amount or 0)
    if claim.expected_total_price is not None:
        balance = Decimal(claim.expected_total_price) - paid
        if balance > 0:
            score += 10
            reasons.append("دارای مانده بدهی")
        elif balance < 0:
            score += 20
            reasons.append("اضافه پرداخت")
    return score, "، ".join(reasons[:3]) or "بررسی عمومی"


def build_dashboard(params):
    claims = list(base_claim_queryset(params))
    claim_ids = [claim.pk for claim in claims]
    member_ids = sorted({claim.member_id for claim in claims})
    members = list(Member.objects.filter(pk__in=member_ids))
    payments = list(Payment.objects.filter(claim_id__in=claim_ids).select_related("destination_account"))
    union_cards = list(UnionCard.objects.filter(claim_id__in=claim_ids))
    powers_of_attorney = list(PowerOfAttorney.objects.filter(claim_id__in=claim_ids))
    notarial_deeds = list(NotarialTransferDeed.objects.filter(claim_id__in=claim_ids))
    registered_deeds = list(RegisteredOwnershipDeed.objects.filter(claim_id__in=claim_ids))

    total_claims = len(claims)
    total_paid = sum((Decimal(claim.computed_total_paid_amount or 0) for claim in claims), Decimal("0"))
    total_expected = sum(
        (Decimal(claim.expected_total_price) for claim in claims if claim.expected_total_price is not None),
        Decimal("0"),
    )
    total_area = sum((Decimal(claim.allocated_area_sqm or 0) for claim in claims), Decimal("0"))
    positive_debt = Decimal("0")
    paid_in_full = 0
    overpaid = 0
    missing_expected_price = 0
    for claim in claims:
        if claim.expected_total_price is None:
            missing_expected_price += 1
            continue
        balance = Decimal(claim.expected_total_price) - Decimal(claim.computed_total_paid_amount or 0)
        if balance > 0:
            positive_debt += balance
        elif balance == 0:
            paid_in_full += 1
        else:
            overpaid += 1

    claims_without_documents = sum(1 for claim in claims if not any(document_flags(claim)))
    claims_without_payment = sum(1 for claim in claims if not claim.has_any_payment)
    suspicious_claims = sum(1 for claim in claims if claim.status in SUSPICIOUS_STATUSES)
    needs_review_claims = sum(1 for claim in claims if claim.status == OwnershipClaimStatus.NEEDS_REVIEW)

    summary_cards = [
        {"label": "پرونده‌های ادعا", "value": total_claims, "icon": "ri-folder-search-line", "color": "primary", "query": ""},
        {"label": "اعضای مرتبط", "value": len(members), "icon": "ri-team-line", "color": "info", "query": ""},
        {"label": "نیازمند بررسی", "value": needs_review_claims, "icon": "ri-search-eye-line", "color": "warning", "query": "status=needs_review"},
        {"label": "مشکوک یا جعل", "value": suspicious_claims, "icon": "ri-alarm-warning-line", "color": "danger", "query": "risk_status=true"},
        {"label": "فاقد هرگونه مدرک", "value": claims_without_documents, "icon": "ri-file-warning-line", "color": "warning", "query": "missing_all_documents=true"},
        {"label": "فاقد پرداخت", "value": claims_without_payment, "icon": "ri-bank-card-line", "color": "danger", "query": "has_payment=false"},
        {"label": "مجموع مساحت ادعاشده", "value": as_int(total_area), "suffix": "متر مربع", "icon": "ri-ruler-2-line", "color": "success", "query": ""},
        {"label": "مجموع پرداختی", "value": as_int(total_paid), "suffix": "تومان", "icon": "ri-money-dollar-circle-line", "color": "success", "query": "has_payment=true"},
    ]
    financial_cards = [
        {"label": "قیمت مورد انتظار", "value": as_int(total_expected), "suffix": "تومان", "color": "primary"},
        {"label": "مانده بدهی مثبت", "value": as_int(positive_debt), "suffix": "تومان", "color": "danger"},
        {"label": "تسویه کامل", "value": paid_in_full, "suffix": "پرونده", "color": "success"},
        {"label": "اضافه پرداخت", "value": overpaid, "suffix": "پرونده", "color": "warning"},
        {"label": "قیمت نامشخص", "value": missing_expected_price, "suffix": "پرونده", "color": "secondary"},
    ]

    status_counts = defaultdict(int)
    combination_counts = defaultdict(int)
    for claim in claims:
        status_counts[claim.status] += 1
        combination_counts[document_combination_label(document_flags(claim))] += 1

    status_chart = {
        "categories": [label for _value, label in OwnershipClaimStatus.choices],
        "values": [status_counts[value] for value, _label in OwnershipClaimStatus.choices],
    }
    document_chart = {
        "categories": ["کارت تعاونی", "وکالتنامه", "بنچاق", "سند مالکیت ثبتی"],
        "present": [len(union_cards), len(powers_of_attorney), len(notarial_deeds), len(registered_deeds)],
        "missing": [
            total_claims - len(union_cards),
            total_claims - len(powers_of_attorney),
            total_claims - len(notarial_deeds),
            total_claims - len(registered_deeds),
        ],
    }
    combination_order = [
        "بدون مدرک", "فقط کارت", "فقط وکالتنامه", "فقط بنچاق", "فقط سند ثبتی",
        "کارت + وکالتنامه", "وکالتنامه + بنچاق", "بنچاق + سند ثبتی", "هر چهار مدرک", "سایر ترکیب‌ها",
    ]
    combination_chart = {
        "categories": [label for label in combination_order if combination_counts[label]],
        "values": [combination_counts[label] for label in combination_order if combination_counts[label]],
    }

    allocation_rows = {}
    for claim in claims:
        code = claim.land_allocation_reference.code if claim.land_allocation_reference else "فاقد شناسه"
        row = allocation_rows.setdefault(
            code,
            {"code": code, "claim_count": 0, "area": Decimal("0"), "paid": Decimal("0"), "expected": Decimal("0"), "debt": Decimal("0"), "suspicious": 0, "missing_documents": 0},
        )
        row["claim_count"] += 1
        row["area"] += Decimal(claim.allocated_area_sqm or 0)
        row["paid"] += Decimal(claim.computed_total_paid_amount or 0)
        if claim.expected_total_price is not None:
            row["expected"] += Decimal(claim.expected_total_price)
            row["debt"] += max(Decimal(claim.expected_total_price) - Decimal(claim.computed_total_paid_amount or 0), Decimal("0"))
        if claim.status in SUSPICIOUS_STATUSES:
            row["suspicious"] += 1
        if not any(document_flags(claim)):
            row["missing_documents"] += 1

    allocation_table = sorted(allocation_rows.values(), key=lambda row: (-row["claim_count"], row["code"]))
    for row in allocation_table:
        for key in ("area", "paid", "expected", "debt"):
            row[key] = as_int(row[key])
    allocation_chart_rows = allocation_table[:12]
    allocation_chart = {
        "categories": [row["code"] for row in allocation_chart_rows],
        "claims": [row["claim_count"] for row in allocation_chart_rows],
        "area": [row["area"] for row in allocation_chart_rows],
    }
    financial_chart_rows = sorted(allocation_table, key=lambda row: -row["debt"])[:10]
    financial_chart = {
        "categories": [row["code"] for row in financial_chart_rows],
        "expected": [row["expected"] for row in financial_chart_rows],
        "paid": [row["paid"] for row in financial_chart_rows],
        "debt": [row["debt"] for row in financial_chart_rows],
    }

    payment_months = defaultdict(lambda: {"total": Decimal("0"), "count": 0})
    for payment in payments:
        if not payment.paid_at:
            continue
        jalali_year, jalali_month, _day = gregorian_to_jalali(
            payment.paid_at.year,
            payment.paid_at.month,
            payment.paid_at.day,
        )
        key = (jalali_year, jalali_month)
        payment_months[key]["total"] += Decimal(payment.amount)
        payment_months[key]["count"] += 1
    timeline_keys = sorted(payment_months)
    payment_timeline = {
        "categories": [f"{year:04d}/{month:02d}" for year, month in timeline_keys],
        "totals": [as_int(payment_months[key]["total"]) for key in timeline_keys],
        "counts": [payment_months[key]["count"] for key in timeline_keys],
    }

    match_counts = defaultdict(int)
    for deed in registered_deeds:
        match_counts[deed.based_on_match_status] += 1
    deed_chain_chart = {
        "categories": [label for _value, label in RegisteredOwnershipDeed.MatchStatus.choices],
        "values": [match_counts[value] for value, _label in RegisteredOwnershipDeed.MatchStatus.choices],
    }

    attachment_coverage = [
        attachment_coverage_row("عضو", Member, member_ids),
        attachment_coverage_row("پرونده", OwnershipClaim, claim_ids),
        attachment_coverage_row("کارت تعاونی", UnionCard, [item.pk for item in union_cards]),
        attachment_coverage_row("وکالتنامه", PowerOfAttorney, [item.pk for item in powers_of_attorney]),
        attachment_coverage_row("بنچاق", NotarialTransferDeed, [item.pk for item in notarial_deeds]),
        attachment_coverage_row("سند ثبتی", RegisteredOwnershipDeed, [item.pk for item in registered_deeds]),
        attachment_coverage_row("پرداخت", Payment, [item.pk for item in payments]),
    ]
    attachment_chart = {
        "categories": [row["label"] for row in attachment_coverage],
        "present": [row["present"] for row in attachment_coverage],
        "missing": [row["missing"] for row in attachment_coverage],
    }

    member_profile_chart = {
        "categories": ["عضو اصلی", "فهرست وزارت تعاون", "خریدار آزاد"],
        "values": [
            sum(1 for member in members if member.is_primary_member),
            sum(1 for member in members if member.is_ministry_list_member),
            sum(1 for claim in claims if claim.is_free_buyer),
        ],
    }

    member_phone_ids = set(
        MemberPhone.objects.filter(member_id__in=member_ids).values_list("member_id", flat=True)
    )
    missing_info = [
        {"label": "اعضای فاقد کد ملی", "count": sum(1 for member in members if not member.national_id)},
        {"label": "اعضای فاقد شماره تماس", "count": sum(1 for member in members if member.pk not in member_phone_ids)},
        {"label": "پرونده‌های فاقد شناسه تخصیص", "count": sum(1 for claim in claims if not claim.land_allocation_reference_id)},
        {"label": "پرونده‌های فاقد مساحت", "count": sum(1 for claim in claims if claim.allocated_area_sqm is None)},
        {"label": "منشاء اصلی نامشخص", "count": sum(1 for claim in claims if claim.primary_evidence_type == "unknown")},
        {"label": "فاقد هر چهار مدرک", "count": claims_without_documents},
        {"label": "مدارک فاقد تاریخ", "count": sum(1 for document in [*union_cards, *powers_of_attorney, *notarial_deeds, *registered_deeds] if not document.document_date)},
        {"label": "پرداخت‌های فاقد تاریخ", "count": sum(1 for payment in payments if not payment.paid_at)},
        {"label": "پرداخت‌های فاقد شماره رسید", "count": sum(1 for payment in payments if not payment.receipt_number)},
        {"label": "پرداخت‌های فاقد حساب مقصد", "count": sum(1 for payment in payments if not payment.destination_account_id)},
    ]

    duplicates = []
    duplicates.extend(duplicate_groups(Member.objects.filter(pk__in=member_ids), "national_id", "کد ملی"))
    duplicates.extend(duplicate_groups(MemberPhone.objects.filter(member_id__in=member_ids), "phone_number", "شماره تماس"))
    duplicates.extend(duplicate_groups(UnionCard.objects.filter(claim_id__in=claim_ids), "card_number", "شماره کارت"))
    duplicates.extend(duplicate_groups(PowerOfAttorney.objects.filter(claim_id__in=claim_ids), "poa_number", "شماره وکالتنامه"))
    duplicates.extend(duplicate_groups(PowerOfAttorney.objects.filter(claim_id__in=claim_ids), "poa_serial", "سریال وکالتنامه"))
    duplicates.extend(duplicate_groups(NotarialTransferDeed.objects.filter(claim_id__in=claim_ids), "deed_number", "شماره بنچاق"))
    duplicates.extend(duplicate_groups(RegisteredOwnershipDeed.objects.filter(claim_id__in=claim_ids), "registration_number", "شماره ثبت"))
    duplicates.extend(duplicate_groups(Payment.objects.filter(claim_id__in=claim_ids), "receipt_number", "شماره رسید"))
    duplicates.sort(key=lambda row: (-row["count"], row["label"], str(row["value"])))
    duplicate_summary = {
        "group_count": len(duplicates),
        "record_count": sum(row["count"] for row in duplicates),
        "examples": duplicates[:10],
    }

    priority_rows = []
    for claim in claims:
        score, reason = priority_item(claim)
        if score:
            priority_rows.append(claim_row(claim, reason=reason, score=score))
    priority_rows.sort(key=lambda row: (-row["score"], row["file_number"]))

    recent_rows = [claim_row(claim) for claim in sorted(claims, key=lambda item: item.updated_at, reverse=True)[:10]]
    debt_rows = [claim_row(claim) for claim in claims if claim.expected_total_price is not None and Decimal(claim.expected_total_price) - Decimal(claim.computed_total_paid_amount or 0) > 0]
    debt_rows.sort(key=lambda row: -row["balance"])
    area_rows = [claim_row(claim) for claim in claims if claim.allocated_area_sqm is not None]
    area_rows.sort(key=lambda row: -row["area"])
    paid_rows = [claim_row(claim) for claim in claims]
    paid_rows.sort(key=lambda row: -row["paid"])

    active_filter_count = sum(
        1
        for key, value in params.items()
        if value and key not in {"page", "page_size", "sort"}
    )

    return {
        "summary_cards": summary_cards,
        "financial_cards": financial_cards,
        "filter_options": claim_filter_options(),
        "active_filter_count": active_filter_count,
        "charts": {
            "status": status_chart,
            "documents": document_chart,
            "combinations": combination_chart,
            "allocations": allocation_chart,
            "financial": financial_chart,
            "payments": payment_timeline,
            "deed_chain": deed_chain_chart,
            "attachments": attachment_chart,
            "member_profile": member_profile_chart,
        },
        "allocation_table": allocation_table,
        "attachment_coverage": attachment_coverage,
        "missing_info": missing_info,
        "duplicates": duplicate_summary,
        "priority_rows": priority_rows[:15],
        "recent_rows": recent_rows,
        "largest": {"debt": debt_rows[:7], "area": area_rows[:7], "paid": paid_rows[:7]},
    }
