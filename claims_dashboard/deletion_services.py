import logging

from django.contrib.contenttypes.models import ContentType
from django.db import transaction

from ownership_claims.models import (
    Attachment,
    NotarialTransferDeed,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)


logger = logging.getLogger(__name__)

DOCUMENT_RELATIONS = (
    ("union_card", UnionCard),
    ("power_of_attorney", PowerOfAttorney),
    ("notarial_transfer_deed", NotarialTransferDeed),
    ("registered_ownership_deed", RegisteredOwnershipDeed),
)


class DeletionBlockedError(Exception):
    pass


def _related_or_none(instance, related_name, model):
    try:
        return getattr(instance, related_name)
    except model.DoesNotExist:
        return None


def attachment_queryset_for_targets(targets):
    target_keys = []
    for target in targets:
        if target and target.pk:
            content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
            target_keys.append((content_type.pk, target.pk))

    if not target_keys:
        return Attachment.objects.none()

    content_type_ids = {content_type_id for content_type_id, _object_id in target_keys}
    object_ids = {object_id for _content_type_id, object_id in target_keys}
    candidates = Attachment.objects.filter(content_type_id__in=content_type_ids, object_id__in=object_ids)
    attachment_ids = [
        attachment.pk
        for attachment in candidates.only("pk", "content_type_id", "object_id")
        if (attachment.content_type_id, attachment.object_id) in target_keys
    ]
    return Attachment.objects.filter(pk__in=attachment_ids)


def _delete_stored_files(file_references):
    for storage, file_name in file_references.values():
        try:
            if not Attachment.objects.filter(file=file_name).exists():
                storage.delete(file_name)
        except Exception:
            logger.exception("Could not remove deleted attachment file %s", file_name)


def delete_attachment_queryset(queryset):
    attachments = list(queryset.select_related(None).only("pk", "file"))
    file_references = {}
    for attachment in attachments:
        if attachment.file and attachment.file.name:
            key = (id(attachment.file.storage), attachment.file.name)
            file_references[key] = (attachment.file.storage, attachment.file.name)

    deleted_count, _details = Attachment.objects.filter(pk__in=[item.pk for item in attachments]).delete()
    if file_references:
        transaction.on_commit(lambda: _delete_stored_files(file_references))
    return deleted_count


def _claim_related_targets(claim):
    targets = [claim, *claim.payments.all()]
    for related_name, model in DOCUMENT_RELATIONS:
        document = _related_or_none(claim, related_name, model)
        if document:
            targets.append(document)
    return targets


def _member_related_targets(member):
    return [member, *member.phones.all()]


def _limited_file_numbers(queryset):
    return list(queryset.order_by("file_number").values_list("file_number", flat=True)[:5])


@transaction.atomic
def delete_claim_aggregate(claim, delete_member=False):
    member = claim.member
    file_number = claim.file_number
    member_name = str(member)

    if delete_member:
        other_claims = member.ownership_claims.exclude(pk=claim.pk)
        if other_claims.exists():
            file_numbers = "، ".join(_limited_file_numbers(other_claims))
            raise DeletionBlockedError(
                f"حذف انجام نشد؛ عضو در پرونده‌های دیگری استفاده شده است: {file_numbers}"
            )

        partner_claims = claim.partners.all()
        if partner_claims.exists():
            file_numbers = "، ".join(_limited_file_numbers(partner_claims))
            raise DeletionBlockedError(
                f"حذف انجام نشد؛ این عضو از طریق پرونده فعلی با پرونده‌های شریک مرتبط است: {file_numbers}"
            )

    targets = _claim_related_targets(claim)
    if delete_member:
        targets.extend(_member_related_targets(member))
    deleted_attachments = delete_attachment_queryset(attachment_queryset_for_targets(targets))

    claim.delete()
    if delete_member:
        member.delete()

    return {
        "file_number": file_number,
        "member_name": member_name,
        "member_deleted": delete_member,
        "deleted_attachments": deleted_attachments,
    }


@transaction.atomic
def delete_member_aggregate(member):
    claims = member.ownership_claims.all()
    if claims.exists():
        file_numbers = "، ".join(_limited_file_numbers(claims))
        raise DeletionBlockedError(
            f"حذف عضو انجام نشد؛ ابتدا پرونده‌های وابسته را بررسی یا حذف کنید: {file_numbers}"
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
