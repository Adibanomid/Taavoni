import hashlib

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.db.models.fields import DateField

from ownership_claims.models import Attachment

from .authoring_forms import DOCUMENT_FORMS, MemberLinkForm
from .deletion_services import delete_attachment_queryset


def related_or_none(instance, related_name, model):
    if not instance or not instance.pk:
        return None
    try:
        return getattr(instance, related_name)
    except model.DoesNotExist:
        return None


def claim_related_objects(claim):
    if not claim or not claim.pk:
        return []

    objects = [(claim, "پرونده"), (claim.member, "عضو")]
    for _key, (label, form_class, related_name) in DOCUMENT_FORMS.items():
        document = related_or_none(claim, related_name, form_class._meta.model)
        if document:
            objects.append((document, label))
    objects.extend((payment, "پرداخت") for payment in claim.payments.all())
    return objects


def attachment_queryset_for_objects(objects):
    filters = Q(pk__in=[])
    for target, _label in objects:
        content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
        filters |= Q(content_type=content_type, object_id=target.pk)
    return Attachment.objects.filter(filters).select_related("content_type", "uploaded_by").order_by("created_at", "pk")


def claim_attachment_queryset(claim):
    return attachment_queryset_for_objects(claim_related_objects(claim))


def member_attachment_queryset(member):
    if not member or not member.pk:
        return Attachment.objects.none()
    return attachment_queryset_for_objects([(member, "عضو")])


def attachment_rows(objects, queryset=None):
    source_by_key = {}
    for target, label in objects:
        content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
        source_by_key[(content_type.pk, target.pk)] = label

    rows = []
    for attachment in queryset or attachment_queryset_for_objects(objects):
        try:
            file_url = attachment.file.url
        except (ValueError, OSError):
            file_url = None
        rows.append(
            {
                "id": attachment.pk,
                "source_label": source_by_key.get((attachment.content_type_id, attachment.object_id), "نامشخص"),
                "type_label": attachment.get_attachment_type_display(),
                "title": attachment.title or attachment.original_filename or attachment.file.name,
                "original_filename": attachment.original_filename,
                "file_url": file_url,
                "created_at": attachment.created_at,
            }
        )
    return rows


def claim_attachment_rows(claim, queryset=None):
    return attachment_rows(claim_related_objects(claim), queryset=queryset)


def _file_sha256(uploaded_file):
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    return digest.hexdigest()


def create_attachments(target, uploaded_files, attachment_type, user=None):
    created = []
    for uploaded_file in uploaded_files or []:
        created.append(
            Attachment.objects.create(
                content_object=target,
                file=uploaded_file,
                attachment_type=attachment_type,
                title=uploaded_file.name,
                original_filename=uploaded_file.name,
                sha256=_file_sha256(uploaded_file),
                uploaded_by=user if user and user.is_authenticated else None,
            )
        )
    return created


def delete_object_attachments(target):
    if not target or not target.pk:
        return
    content_type = ContentType.objects.get_for_model(target, for_concrete_model=False)
    delete_attachment_queryset(Attachment.objects.filter(content_type=content_type, object_id=target.pk))


def normalize_blank_model_dates(instance):
    for field in instance._meta.fields:
        if isinstance(field, DateField) and getattr(instance, field.attname, None) == "":
            setattr(instance, field.attname, None)


def _save_member(member_form, phone_formset, user):
    member = member_form.save(commit=False)
    normalize_blank_model_dates(member)
    member.save()
    member_form.save_m2m()
    phone_formset.instance = member
    phone_formset.save()
    create_attachments(
        member,
        member_form.cleaned_data.get("attachments"),
        Attachment.AttachmentType.IDENTITY,
        user,
    )
    return member


def _save_payments(claim, payment_formset, user):
    payment_formset.instance = claim
    changed_payments = payment_formset.save(commit=False)

    for payment in payment_formset.deleted_objects:
        delete_object_attachments(payment)
        payment.delete()

    for payment in changed_payments:
        payment.claim = claim
        normalize_blank_model_dates(payment)
        payment.save()
    payment_formset.save_m2m()

    for form in payment_formset.forms:
        if not form.cleaned_data or form.cleaned_data.get("DELETE"):
            continue
        uploaded_files = form.cleaned_data.get("attachments")
        if uploaded_files and form.instance.pk:
            create_attachments(
                form.instance,
                uploaded_files,
                Attachment.AttachmentType.PAYMENT_RECEIPT,
                user,
            )


def _save_documents(claim, document_forms, user):
    for _key, (_label, form_class, _related_name) in DOCUMENT_FORMS.items():
        form = document_forms[_key]["form"]
        if not form.is_enabled:
            if form.instance and form.instance.pk:
                delete_object_attachments(form.instance)
                form.instance.delete()
            continue

        document = form.save(commit=False)
        document.claim = claim
        normalize_blank_model_dates(document)
        document.save()
        form.save_m2m()
        create_attachments(
            document,
            form.cleaned_data.get("attachments"),
            Attachment.AttachmentType.DOCUMENT_SCAN,
            user,
        )


@transaction.atomic
def save_claim_bundle(bundle, user=None):
    if bundle._is_valid is not True:
        raise ValueError("Claim authoring bundle must be validated before saving.")

    if bundle.is_edit:
        member = _save_member(bundle.member_form, bundle.phone_formset, user)
    elif bundle.member_mode == MemberLinkForm.MODE_EXISTING:
        member = bundle.member_link_form.cleaned_data["existing_member"]
        create_attachments(
            member,
            bundle.member_link_form.cleaned_data.get("existing_member_attachments"),
            Attachment.AttachmentType.IDENTITY,
            user,
        )
    else:
        member = _save_member(bundle.member_form, bundle.phone_formset, user)

    claim = bundle.claim_form.save(commit=False)
    claim.member = member
    claim.save()
    bundle.claim_form.save_m2m()
    create_attachments(
        claim,
        bundle.claim_form.cleaned_data.get("attachments"),
        Attachment.AttachmentType.OTHER,
        user,
    )

    _save_payments(claim, bundle.payment_formset, user)
    _save_documents(claim, bundle.document_forms, user)
    delete_attachment_queryset(
        bundle.attachment_deletion_form.cleaned_data.get("delete_attachments", Attachment.objects.none())
    )
    return claim


@transaction.atomic
def save_member_bundle(bundle, user=None):
    member = _save_member(bundle.member_form, bundle.phone_formset, user)
    delete_attachment_queryset(
        bundle.attachment_deletion_form.cleaned_data.get("delete_attachments", Attachment.objects.none())
    )
    return member
