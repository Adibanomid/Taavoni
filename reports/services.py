from contracts.models import (
    Member,
    Contract,
    Payment,
    TransferDocument,
)

from django.db.models import Sum



def document_distribution():

    data = []

    for doc in TransferDocument.objects.all():

        count = Contract.objects.filter(
            transfer_document=doc
        ).count()

        if count:
            data.append({
                "name": doc.name,
                "count": count,
            })

    return data


def document_amounts():

    data = []

    for doc in TransferDocument.objects.all():

        contracts = Contract.objects.filter(
            transfer_document=doc
        )

        amount = sum(
            c.total_paid_value()
            for c in contracts
        )

        if amount:
            data.append({
                "name": doc.name,
                "amount": amount,
            })

    return data


def recent_payments():

    return Payment.objects.select_related(
        "contract",
        "contract__member"
    ).order_by("-payment_date")[:10]


def top_debtors():

    result = []

    members = Member.objects.all()

    for member in members:

        debt = sum(
            c.remaining_amount_value()
            for c in member.contracts.all()
        )

        if debt > 0:

            result.append({
                "member": member,
                "debt": debt,
            })

    result.sort(
        key=lambda x: x["debt"],
        reverse=True
    )

    return result[:10]

def dashboard_stats():

    contracts = Contract.objects.all()

    total_paid = sum(
        c.total_paid_value()
        for c in contracts
    )

    total_remaining = sum(
        c.remaining_amount_value()
        for c in contracts
    )

    return {
        "total_members": Member.objects.count(),
        "total_contracts": Contract.objects.count(),
        "total_payments": Payment.objects.count(),
        "total_paid": total_paid,
        "total_remaining": total_remaining,
    }

# def dashboard_stats():

#     contracts = Contract.objects.all()

#     total_paid = sum(
#         c.total_paid_value()
#         for c in contracts
#     )

#     total_remaining = sum(
#         c.remaining_amount_value()
#         for c in contracts
#     )

#     return {
#         "members": Member.objects.count(),
#         "contracts": contracts.count(),
#         "payments": Payment.objects.count(),
#         "paid": total_paid,
#         "remaining": total_remaining,
#     }


def build_overall_report():

    rows = []

    for document in TransferDocument.objects.all():

        contracts = Contract.objects.filter(
            transfer_document=document
        )

        count = contracts.count()

        amount = sum(
            c.total_paid_value()
            for c in contracts
        )

        rows.append({
            "document": document.name,
            "count": count,
            "amount": amount,
        })

    return rows


def build_member_report(member):

    rows = []

    for document in TransferDocument.objects.all():

        contracts = member.contracts.filter(
            transfer_document=document
        )

        count = contracts.count()

        amount = sum(
            c.total_paid_value()
            for c in contracts
        )

        rows.append({
            "document": document.name,
            "count": count,
            "amount": amount,
        })

    return rows