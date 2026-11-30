from decimal import Decimal

from django.db import transaction
from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404

from ownership_claims.models import Account, LandAllocationReference, Region

from .deletion_services import attachment_queryset_for_targets, delete_attachment_queryset
from .presentation import format_jalali
from .services import paginate


class LookupDeletionBlockedError(Exception):
    pass


PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _persian_number(value):
    return str(value).translate(PERSIAN_DIGITS)


ACCOUNT_SORTS = {
    "account_name": "account_name",
    "bank_name": "bank_name",
    "account_type": "account_type",
    "payment_count": "payment_count",
    "total_received": "total_received",
    "updated_at": "updated_at",
}

ALLOCATION_SORTS = {
    "code": "code",
    "claim_count": "claim_count",
    "total_claimed_area": "total_claimed_area",
    "updated_at": "updated_at",
}


def _sort(queryset, requested_sort, allowed, default):
    requested_sort = requested_sort or default
    descending = requested_sort.startswith("-")
    key = requested_sort[1:] if descending else requested_sort
    field_name = allowed.get(key, allowed[default])
    return queryset.order_by(f"-{field_name}" if descending else field_name, "pk")


def list_accounts(params):
    money_field = DecimalField(max_digits=18, decimal_places=0)
    queryset = Account.objects.annotate(
        payment_count=Count("payments", distinct=True),
        total_received=Coalesce(Sum("payments__amount"), Value(Decimal("0")), output_field=money_field),
    )

    search = params.get("q", "").strip()
    if search:
        queryset = queryset.filter(
            Q(account_name__icontains=search)
            | Q(bank_name__icontains=search)
            | Q(account_number__icontains=search)
            | Q(iban__icontains=search)
            | Q(owner_name__icontains=search)
        )

    account_type = params.get("account_type", "")
    if account_type in Account.AccountType.values:
        queryset = queryset.filter(account_type=account_type)

    usage = params.get("usage", "")
    if usage == "used":
        queryset = queryset.filter(payment_count__gt=0)
    elif usage == "unused":
        queryset = queryset.filter(payment_count=0)

    queryset = _sort(queryset, params.get("sort"), ACCOUNT_SORTS, "account_name")
    return paginate(queryset, params.get("page"), params.get("page_size", 50))


def list_allocation_references(params):
    area_field = DecimalField(max_digits=18, decimal_places=0)
    queryset = LandAllocationReference.objects.annotate(
        claim_count=Count("ownership_claims", distinct=True),
        total_claimed_area=Coalesce(
            Sum("ownership_claims__allocated_area_sqm"),
            Value(Decimal("0")),
            output_field=area_field,
        ),
    )

    search = params.get("q", "").strip()
    if search:
        queryset = queryset.filter(Q(code__icontains=search) | Q(description__icontains=search))

    usage = params.get("usage", "")
    if usage == "used":
        queryset = queryset.filter(claim_count__gt=0)
    elif usage == "unused":
        queryset = queryset.filter(claim_count=0)

    queryset = _sort(queryset, params.get("sort"), ALLOCATION_SORTS, "code")
    paged = paginate(queryset, params.get("page"), params.get("page_size", 50))
    for reference in paged["items"]:
        reference.updated_at_display = format_jalali(reference.updated_at)
    return paged


@transaction.atomic
def delete_account(account):
    payment_count = account.payments.count()
    if payment_count:
        raise LookupDeletionBlockedError(
            f"این حساب در {_persian_number(payment_count)} واریز استفاده شده است و قابل حذف نیست."
        )
    delete_attachment_queryset(attachment_queryset_for_targets([account]))
    account_name = account.account_name
    account.delete()
    return account_name


@transaction.atomic
def delete_allocation_reference(reference):
    claim_count = reference.ownership_claims.count()
    if claim_count:
        raise LookupDeletionBlockedError(
            f"این منشاء تفویض وکالت در {_persian_number(claim_count)} عضویت استفاده شده است و قابل حذف نیست."
        )
    delete_attachment_queryset(attachment_queryset_for_targets([reference]))
    code = reference.code
    reference.delete()
    return code


def get_account(pk):
    return get_object_or_404(Account, pk=pk)


def get_allocation_reference(pk):
    return get_object_or_404(LandAllocationReference, pk=pk)


def list_regions(params):
    query = Region.objects.annotate(claim_count=Count("ownership_claims"))
    if params.get("q"):
        query = query.filter(name__icontains=params["q"].strip())
    if params.get("usage") == "used":
        query = query.filter(claim_count__gt=0)
    elif params.get("usage") == "unused":
        query = query.filter(claim_count=0)
    query = _sort(query, params.get("sort"), {"name": "name", "claim_count": "claim_count", "updated_at": "updated_at"}, "name")
    paged = paginate(query, params.get("page"), params.get("page_size", 50))
    for region in paged["items"]:
        region.updated_at_display = format_jalali(region.updated_at)
    return paged


@transaction.atomic
def delete_region(region):
    if region.ownership_claims.exists():
        raise LookupDeletionBlockedError("این منطقه در عضویت‌ها استفاده شده و قابل حذف نیست.")
    name = region.name
    region.delete()
    return name
