from collections import defaultdict
from decimal import Decimal

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Count
from django.urls import reverse

from ownership_claims.models import (
    Account,
    Member,
    MemberIdentityImage,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)

from .presentation import format_jalali, gregorian_to_jalali
from .services import apply_claim_filters, apply_claim_search, claim_filter_options, claim_queryset


SUSPICIOUS_STATUSES = {
    OwnershipClaimStatus.SUSPECTED_FORGERY,
}

IRAN_CITY_LOCATIONS = {
    "اراک": (34.0917, 49.6892),
    "اردبیل": (38.2498, 48.2933),
    "ارومیه": (37.5527, 45.0761),
    "اصفهان": (32.6546, 51.6680),
    "اهواز": (31.3183, 48.6706),
    "ایلام": (33.6374, 46.4227),
    "بجنورد": (37.4747, 57.3290),
    "بندرعباس": (27.1832, 56.2666),
    "بوشهر": (28.9234, 50.8203),
    "بیرجند": (32.8649, 59.2262),
    "تبریز": (38.0800, 46.2919),
    "تهران": (35.6892, 51.3890),
    "خرم آباد": (33.4878, 48.3558),
    "رشت": (37.2808, 49.5832),
    "زاهدان": (29.4963, 60.8629),
    "زنجان": (36.6736, 48.4787),
    "ساری": (36.5633, 53.0601),
    "سمنان": (35.5769, 53.3921),
    "سنندج": (35.3219, 46.9862),
    "شهرکرد": (32.3256, 50.8644),
    "شیراز": (29.5918, 52.5837),
    "قزوین": (36.2688, 50.0041),
    "قم": (34.6416, 50.8746),
    "کرج": (35.8400, 50.9391),
    "کرمان": (30.2839, 57.0834),
    "کرمانشاه": (34.3142, 47.0650),
    "گرگان": (36.8427, 54.4439),
    "مشهد": (36.2605, 59.6168),
    "همدان": (34.7989, 48.5150),
    "یاسوج": (30.6682, 51.5879),
    "یزد": (31.8974, 54.3569),
}


def normalize_city_name(value):
    return " ".join(
        (value or "")
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("‌", " ")
        .split()
    )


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
    return queryset.prefetch_related("members").order_by("pk")


def claim_row(claim, reason=None, score=None):
    paid = Decimal(claim.computed_total_paid_amount or 0)
    balance = None if claim.expected_total_price is None else Decimal(claim.expected_total_price) - paid
    return {
        "id": claim.pk,
        "file_number": claim.file_number,
        "file_number_display": str(claim),
        "member": claim.members_full_name,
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
    attached = model.objects.filter(pk__in=ids, attachments__isnull=False).distinct().count()
    return {"label": label, "present": attached, "missing": len(ids) - attached, "total": len(ids)}


def person_documents_coverage_row(members):
    """A person counts as documented when a photo or at least one identity
    image is stored on the person (not on any claim)."""
    ids = [member.pk for member in members]
    if not ids:
        return {"label": "شخص", "present": 0, "missing": 0, "total": 0}
    with_images = set(MemberIdentityImage.objects.filter(member_id__in=ids).values_list("member_id", flat=True))
    present = sum(1 for member in members if member.photo or member.pk in with_images)
    return {"label": "شخص", "present": present, "missing": len(ids) - present, "total": len(ids)}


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
        OwnershipClaimStatus.SUSPECTED_FORGERY: 100,
        OwnershipClaimStatus.UNCONFIRMED: 30,
        OwnershipClaimStatus.INCOMPLETE: 20,
    }
    if claim.status in status_scores:
        score += status_scores[claim.status]
        reasons.append(claim.get_status_display())

    if not any(document_flags(claim)):
        score += 45
        reasons.append("فاقد هرگونه مدرک")
    if not claim.has_any_payment:
        score += 35
        reasons.append("فاقد واریز")
    if not claim.has_any_attachment:
        score += 15
        reasons.append("فاقد پیوست عضویت")

    paid = Decimal(claim.computed_total_paid_amount or 0)
    if claim.expected_total_price is not None:
        balance = Decimal(claim.expected_total_price) - paid
        if balance > 0:
            score += 10
            reasons.append("دارای مانده بدهی")
        elif balance < 0:
            score += 20
            reasons.append("اضافه واریز")
    return score, "، ".join(reasons[:3]) or "بررسی عمومی"


def build_dashboard(params):
    claims = list(base_claim_queryset(params))
    claim_ids = [claim.pk for claim in claims]
    member_ids = sorted({member.pk for claim in claims for member in claim.members.all()})
    members = list(Member.objects.filter(pk__in=member_ids))
    payments = list(Payment.objects.filter(claim_id__in=claim_ids).select_related("destination_account"))
    powers_of_attorney = list(PowerOfAttorney.objects.filter(claim_id__in=claim_ids))
    notarial_deeds = list(NotarialTransferDeed.objects.filter(claim_id__in=claim_ids))
    registered_deeds = list(RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim_id__in=claim_ids).select_related("notarial_transfer_deed"))
    union_card_present_count = sum(1 for claim in claims if claim.has_union_card)

    registered_deeds_by_claim = defaultdict(list)
    for deed in registered_deeds:
        registered_deeds_by_claim[deed.claim_id].append(deed)
    for claim in claims:
        claim._registered_deeds = registered_deeds_by_claim.get(claim.pk, [])

    poa_city_counts = defaultdict(int)
    poas_without_city = 0
    for power_of_attorney in powers_of_attorney:
        city = normalize_city_name(power_of_attorney.notary_city)
        if city:
            poa_city_counts[city] += 1
        else:
            poas_without_city += 1

    poa_city_rows = [
        {
            "name": city,
            "count": count,
            "mapped": city in IRAN_CITY_LOCATIONS,
        }
        for city, count in sorted(poa_city_counts.items(), key=lambda item: (-item[1], item[0]))
    ]
    poa_city_markers = [
        {
            "name": row["name"],
            "count": row["count"],
            "coords": list(IRAN_CITY_LOCATIONS[row["name"]]),
        }
        for row in poa_city_rows
        if row["mapped"]
    ]
    poa_city_map = {
        "markers": poa_city_markers,
        "top_cities": poa_city_rows[:10],
        "with_city": sum(poa_city_counts.values()),
        "without_city": poas_without_city,
        "unmapped": sum(row["count"] for row in poa_city_rows if not row["mapped"]),
    }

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
    needs_review_claims = sum(1 for claim in claims if claim.status == OwnershipClaimStatus.UNCONFIRMED)

    claims_url = reverse("claims_dashboard:claims_page")
    members_url = reverse("claims_dashboard:members_page")

    summary_cards = [
        {"label": "عضویت‌ها", "value": total_claims, "icon": "ri-file-search-line", "color": "primary", "href": claims_url, "create_url": f"{claims_url}new/", "create_label": "ساخت عضویت جدید"},
        {"label": "اشخاص", "value": len(members), "icon": "ri-team-line", "color": "info", "href": members_url, "create_url": f"{members_url}new/", "create_label": "ساخت شخص جدید"},
        {"label": "نیازمند بررسی", "value": needs_review_claims, "icon": "ri-search-eye-line", "color": "warning", "href": f"{claims_url}?status=unconfirmed"},
        {"label": "مشکوک یا جعل", "value": suspicious_claims, "icon": "ri-alarm-warning-line", "color": "danger", "href": f"{claims_url}?risk_status=true"},
        {"label": "فاقد هرگونه مدرک", "value": claims_without_documents, "icon": "ri-file-warning-line", "color": "warning", "href": f"{claims_url}?missing_all_documents=true"},
        {"label": "فاقد واریز", "value": claims_without_payment, "icon": "ri-bank-card-line", "color": "danger", "href": f"{claims_url}?has_payment=false"},
        {"label": "مجموع مساحت ادعاشده", "value": as_int(total_area), "suffix": "متر مربع", "icon": "ri-ruler-2-line", "color": "success", "href": claims_url},
        {"label": "مجموع واریزی", "value": as_int(total_paid), "suffix": "ریال", "icon": "ri-money-dollar-circle-line", "color": "secondary", "href": f"{claims_url}?has_payment=true"},
    ]
    financial_cards = [
        {"label": "قیمت مورد انتظار", "value": as_int(total_expected), "suffix": "ریال", "color": "primary"},
        {"label": "مانده بدهی مثبت", "value": as_int(positive_debt), "suffix": "ریال", "color": "danger"},
        {"label": "تسویه کامل", "value": paid_in_full, "suffix": "عضویت", "color": "success"},
        {"label": "اضافه واریز", "value": overpaid, "suffix": "عضویت", "color": "warning"},
        {"label": "قیمت نامشخص", "value": missing_expected_price, "suffix": "عضویت", "color": "secondary"},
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
        "present": [union_card_present_count, len(powers_of_attorney), len(notarial_deeds), len(registered_deeds)],
        "missing": [
            total_claims - union_card_present_count,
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
            {"code": code, "claim_count": 0, "area": Decimal("0"), "paid": Decimal("0"), "expected": Decimal("0"), "debt": Decimal("0"), "suspicious": 0, "missing_documents": 0, "card_count": 0, "poa_count": 0, "notarial_deed_count": 0, "registered_deed_count": 0},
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
        row["card_count"] += int(claim.has_union_card)
        row["poa_count"] += int(claim.has_power_of_attorney)
        row["notarial_deed_count"] += int(claim.has_notarial_transfer_deed)
        row["registered_deed_count"] += int(claim.has_registered_ownership_deed)

    allocation_table = sorted(allocation_rows.values(), key=lambda row: (-row["claim_count"], row["code"]))
    for row in allocation_table:
        for key in ("area", "paid", "expected", "debt"):
            row[key] = as_int(row[key])
    allocation_chart_rows = allocation_table
    allocation_chart = {
        "categories": [row["code"] for row in allocation_chart_rows],
        "claims": [row["claim_count"] for row in allocation_chart_rows],
        "area": [row["area"] for row in allocation_chart_rows],
    }
    allocation_evidence_chart = {
        "categories": [row["code"] for row in allocation_chart_rows],
        "series": [
            {"name": "کارت تعاونی", "values": [row["card_count"] for row in allocation_chart_rows]},
            {"name": "وکالتنامه", "values": [row["poa_count"] for row in allocation_chart_rows]},
            {"name": "بنچاق", "values": [row["notarial_deed_count"] for row in allocation_chart_rows]},
            {"name": "سند مالکیت ثبتی", "values": [row["registered_deed_count"] for row in allocation_chart_rows]},
        ],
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

    account_totals = defaultdict(lambda: {"total": Decimal("0"), "count": 0})
    for payment in payments:
        account_totals[payment.destination_account_id]["total"] += Decimal(payment.amount)
        account_totals[payment.destination_account_id]["count"] += 1
    payment_account_rows = []
    for account in Account.objects.order_by("bank_name", "account_name", "pk"):
        label = " - ".join(part for part in (account.bank_name, account.account_name) if part)
        values = account_totals[account.pk]
        payment_account_rows.append(
            {"label": label or str(account), "total": as_int(values["total"]), "count": values["count"]}
        )
    if account_totals[None]["count"]:
        payment_account_rows.append(
            {
                "label": "فاقد حساب مقصد",
                "total": as_int(account_totals[None]["total"]),
                "count": account_totals[None]["count"],
            }
        )
    payment_accounts_chart = {
        "categories": [row["label"] for row in payment_account_rows],
        "totals": [row["total"] for row in payment_account_rows],
        "counts": [row["count"] for row in payment_account_rows],
    }

    attachment_coverage = [
        person_documents_coverage_row(members),
        attachment_coverage_row("عضویت", OwnershipClaim, claim_ids),
        {
            "label": "کارت تعاونی",
            "present": union_card_present_count,
            "missing": total_claims - union_card_present_count,
            "total": total_claims,
        },
        attachment_coverage_row("وکالتنامه", PowerOfAttorney, [item.pk for item in powers_of_attorney]),
        attachment_coverage_row("بنچاق", NotarialTransferDeed, [item.pk for item in notarial_deeds]),
        attachment_coverage_row("سند ثبتی", RegisteredOwnershipDeed, [item.pk for item in registered_deeds]),
        attachment_coverage_row("واریز", Payment, [item.pk for item in payments]),
    ]
    attachment_chart = {
        "categories": [row["label"] for row in attachment_coverage],
        "present": [row["present"] for row in attachment_coverage],
        "missing": [row["missing"] for row in attachment_coverage],
    }

    member_profile_chart = {
        "categories": ["عضو اصلی", "فهرست وزارت تعاون"],
        "values": [
            sum(1 for claim in claims if claim.is_primary_member),
            sum(1 for claim in claims if claim.is_ministry_list_member),
        ],
    }

    member_phone_ids = set(
        MemberPhone.objects.filter(member_id__in=member_ids).values_list("member_id", flat=True)
    )
    missing_info = [
        {"label": "اشخاص فاقد کد ملی", "count": sum(1 for member in members if not member.national_id)},
        {"label": "اشخاص فاقد شماره تماس", "count": sum(1 for member in members if member.pk not in member_phone_ids)},
        {"label": "عضویت‌های فاقد منشاء تفویض وکالت", "count": sum(1 for claim in claims if not claim.land_allocation_reference_id)},
        {"label": "عضویت‌های فاقد مساحت", "count": sum(1 for claim in claims if claim.allocated_area_sqm is None)},
        {"label": "مستند اصلی نامشخص", "count": sum(1 for claim in claims if claim.primary_evidence_type == "unknown")},
        {"label": "فاقد هر چهار مدرک", "count": claims_without_documents},
        {"label": "واریزهای فاقد تاریخ", "count": sum(1 for payment in payments if not payment.paid_at)},
        {"label": "واریزهای فاقد شماره رسید", "count": sum(1 for payment in payments if not payment.receipt_number)},
        {"label": "واریزهای فاقد حساب مقصد", "count": sum(1 for payment in payments if not payment.destination_account_id)},
    ]

    duplicates = []
    duplicates.extend(duplicate_groups(Member.objects.filter(pk__in=member_ids), "national_id", "کد ملی"))
    duplicates.extend(duplicate_groups(MemberPhone.objects.filter(member_id__in=member_ids), "phone_number", "شماره تماس"))
    duplicates.extend(duplicate_groups(PowerOfAttorney.objects.filter(claim_id__in=claim_ids), "poa_number", "شماره وکالتنامه"))
    duplicates.extend(duplicate_groups(PowerOfAttorney.objects.filter(claim_id__in=claim_ids), "poa_serial", "سریال وکالتنامه"))
    duplicates.extend(duplicate_groups(NotarialTransferDeed.objects.filter(claim_id__in=claim_ids), "deed_number", "شماره بنچاق"))
    duplicates.extend(duplicate_groups(RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim_id__in=claim_ids), "registration_number", "شماره ثبت"))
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
            "allocation_evidence": allocation_evidence_chart,
            "financial": financial_chart,
            "payments": payment_timeline,
            "payment_accounts": payment_accounts_chart,
            "attachments": attachment_chart,
            "member_profile": member_profile_chart,
            "poa_cities": poa_city_map,
        },
        "allocation_table": allocation_table,
        "attachment_coverage": attachment_coverage,
        "missing_info": missing_info,
        "duplicates": duplicate_summary,
        "priority_rows": priority_rows[:15],
        "recent_rows": recent_rows,
        "largest": {"debt": debt_rows[:7], "area": area_rows[:7], "paid": paid_rows[:7]},
    }
