import logging

from django.db import transaction

from ownership_claims.models import (
    attachments_manager,
    NotarialTransferDeed,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
)


logger = logging.getLogger(__name__)

# Documents hanging directly off a claim.
DOCUMENT_RELATIONS = (
    ("powers_of_attorney", PowerOfAttorney),
    ("notarial_transfer_deeds", NotarialTransferDeed),
)


class DeletionBlockedError(Exception):
    pass


def attachment_queryset_for_targets(targets):
    rows = []
    for target in targets:
        manager = attachments_manager(target) if target and target.pk else None
        if manager is not None:
            rows.extend(manager.all())
    return rows


def delete_attachment_queryset(queryset):
    attachments = list(queryset)
    for attachment in attachments:
        attachment.delete()
    return len(attachments)


def _delete_identity_files(file_references):
    for storage, file_name in file_references:
        try:
            storage.delete(file_name)
        except Exception:
            logger.exception("Could not remove deleted identity file %s", file_name)


def _claim_related_targets(claim):
    targets = [claim, *claim.payments.all()]
    for related_name, _model in DOCUMENT_RELATIONS:
        targets.extend(getattr(claim, related_name).all())
    # Registered deeds hang off their بنچاق.
    targets.extend(RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim=claim))
    return targets


def _member_related_targets(member):
    return [member, *member.phones.all()]


def _limited_file_numbers(queryset):
    return [str(claim) for claim in queryset.select_related("region").order_by("file_number", "pk")[:5]]


@transaction.atomic
def delete_claim_aggregate(claim):
    file_number = str(claim)
    members_display = claim.members_full_name

    targets = _claim_related_targets(claim)
    deleted_attachments = delete_attachment_queryset(attachment_queryset_for_targets(targets))

    # ClaimMembership rows are removed automatically via CASCADE; the members
    # themselves are independent records (possibly linked to other claims)
    # and are never deleted as a side-effect of deleting a claim.
    claim.delete()

    return {
        "file_number": file_number,
        "members_display": members_display,
        "deleted_attachments": deleted_attachments,
    }


@transaction.atomic
def delete_member_aggregate(member):
    claims = member.ownership_claims.all()
    if claims.exists():
        file_numbers = "، ".join(_limited_file_numbers(claims))
        raise DeletionBlockedError(
            f"حذف شخص انجام نشد؛ ابتدا عضویت‌های وابسته را بررسی یا حذف کنید: {file_numbers}"
        )

    member_name = str(member)
    membership_number = member.membership_number
    deleted_attachments = delete_attachment_queryset(
        attachment_queryset_for_targets(_member_related_targets(member))
    )
    member.delete()
    return {
        "member_name": member_name,
        "membership_number": membership_number,
        "deleted_attachments": deleted_attachments,
    }
