import hashlib
from decimal import Decimal

from django.db import transaction
from django.db.models.fields import DateField

from ownership_claims.models import ClaimMembership, Member, MemberIdentityImage, attachments_manager

from ownership_claims.models import RegisteredOwnershipDeed

from .authoring_forms import MemberLinkForm
from .deletion_services import delete_attachment_queryset


def claim_related_objects(claim):
    if not claim or not claim.pk:
        return []

    # People are deliberately not listed here: a person's photo and identity
    # documents belong to the person (Member.photo / MemberIdentityImage), not
    # to any membership file.
    objects = [(claim, "عضویت")]
    objects.extend((poa, "وکالتنامه") for poa in claim.powers_of_attorney.all())
    objects.extend((deed, "بنچاق") for deed in claim.notarial_transfer_deeds.all())
    objects.extend(
        (deed, "سند مالکیت ثبتی")
        for deed in RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim=claim)
    )
    objects.extend((payment, "واریز") for payment in claim.payments.all())
    return objects


def attachment_queryset_for_objects(objects):
    rows = []
    for target, label in objects:
        manager = attachments_manager(target)
        if manager is not None:
            for attachment in manager.all().select_related("uploaded_by"):
                attachment.source_label = label
                rows.append(attachment)
    return sorted(rows, key=lambda item: (item.created_at, item.selection_key))


def claim_attachment_queryset(claim):
    objects = claim_related_objects(claim)
    if claim and claim.pk:
        objects += [(member, "شخص") for member in claim.members.all()]
    return attachment_queryset_for_objects(objects)


def member_attachment_queryset(member):
    return attachment_queryset_for_objects([(member, "شخص")]) if member and member.pk else []


def create_identity_images(member, uploaded_files, user=None):
    return create_attachments(member, uploaded_files, user=user)


def attachment_rows(objects, queryset=None):
    from .services import serialize_attachment
    return [dict(serialize_attachment(item), id=item.selection_key,
                 source_label=getattr(item, "source_label", ""),
                 type_label=item._meta.verbose_name, created_at=item.created_at)
            for item in (queryset if queryset is not None else attachment_queryset_for_objects(objects))]


def claim_attachment_rows(claim, queryset=None):
    return attachment_rows(claim_related_objects(claim), queryset=queryset)


def claim_attachment_sections(claim, queryset=None, selected=()):
    """Use one saved-file list per authoring tab, matching claim detail."""
    sections = {key: [] for key in ("people", "general", "poa", "deeds", "payments")}
    section_by_model = {
        "memberidentityimage": "people",
        "claimattachment": "general",
        "powerofattorneyattachment": "poa",
        "notarialtransferdeedattachment": "deeds",
        "registeredownershipdeedattachment": "deeds",
        "paymentattachment": "payments",
    }
    selected = set(selected)
    for item in queryset if queryset is not None else claim_attachment_queryset(claim):
        row = attachment_rows([], queryset=[item])[0]
        row["selected_for_deletion"] = item.selection_key in selected
        owner = item.member if isinstance(item, MemberIdentityImage) else item.owner
        reference = next((getattr(owner, field, "") for field in
                          ("full_name", "file_number", "poa_number", "deed_number",
                           "ownership_booklet_number", "receipt_number")
                          if getattr(owner, field, "")), str(owner.pk))
        if hasattr(owner, "file_number_display"):
            reference = owner.file_number_display
        row["source_label"] = f"{row['source_label']} — {reference}"
        sections[section_by_model[item._meta.model_name]].append(row)
    return sections


def _file_sha256(uploaded_file):
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    return digest.hexdigest()


def create_attachments(target, uploaded_files, user=None):
    created = []
    for uploaded_file in uploaded_files or []:
        created.append(
            attachments_manager(target).create(
                file=uploaded_file,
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
    manager = attachments_manager(target)
    if manager is not None:
        delete_attachment_queryset(manager.all())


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
    create_identity_images(member, member_form.cleaned_data.get("attachments"), user)
    return member


def _save_memberships(claim, primary_member, bundle, user):
    primary_share = bundle.primary_share_form.cleaned_data.get("share")
    if primary_share is None:
        primary_share = Decimal("1")

    if bundle.primary_membership is not None:
        membership = bundle.primary_membership
        membership.member = primary_member
    else:
        membership = ClaimMembership(claim=claim, member=primary_member)
    membership.share = primary_share
    membership.save()

    bundle.membership_formset.instance = claim
    changed = bundle.membership_formset.save(commit=False)
    for obj in bundle.membership_formset.deleted_objects:
        obj.delete()
    for obj in changed:
        obj.claim = claim
        obj.save()
    bundle.membership_formset.save_m2m()


def _unique_membership_number(base, reserved):
    """Internal person identifier for a person created on the create page:
    the claim's file number for the first new person, then "<file>-2",
    "<file>-3", ... -- skipping anything already used in the database or
    earlier in the same save."""
    base = (base or "").strip() or "P"
    candidate = base
    counter = 1
    while candidate in reserved or Member.objects.filter(membership_number=candidate).exists():
        counter += 1
        candidate = f"{base}-{counter}"
    reserved.add(candidate)
    return candidate


def _save_partner_member(entry, claim, reserved_numbers, user):
    member = entry.member_form.save(commit=False)
    if not member.pk or not member.membership_number:
        member.membership_number = _unique_membership_number(str(claim.file_number), reserved_numbers)
    normalize_blank_model_dates(member)
    member.save()
    entry.member_form.save_m2m()
    entry.phone_formset.instance = member
    entry.phone_formset.save()
    create_identity_images(member, entry.member_form.cleaned_data.get("attachments"), user)
    return member


def _save_partners(claim, partners, user):
    """Create page: resolve every active "شخص شریک" entry to a person (new,
    edited-in-draft, or existing) and rebuild this claim's memberships from
    them in entry order. Memberships carry no dependent records, so replacing
    them avoids transient (claim, member) uniqueness clashes when people are
    swapped between entries. People removed from the claim are kept, as the
    claim-deletion flow does."""
    reserved_numbers = set()
    resolved = []
    for entry in partners.active:
        if entry.mode == MemberLinkForm.MODE_EXISTING:
            member = entry.link_form.cleaned_data["existing_member"]
            create_identity_images(member, entry.link_form.cleaned_data.get("existing_member_attachments"), user)
        else:
            member = _save_partner_member(entry, claim, reserved_numbers, user)
        resolved.append((member, entry.share))

    claim.claim_memberships.all().delete()
    for member, share in resolved:
        ClaimMembership.objects.create(claim=claim, member=member, share=share)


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
                user,
            )


def _save_formset_documents(claim, formset, user):
    formset.instance = claim
    changed = formset.save(commit=False)

    for obj in formset.deleted_objects:
        delete_object_attachments(obj)
        obj.delete()

    for obj in changed:
        obj.claim = claim
        normalize_blank_model_dates(obj)
        obj.save()
    formset.save_m2m()

    for form in formset.forms:
        if not form.cleaned_data or form.cleaned_data.get("DELETE"):
            continue
        uploaded_files = form.cleaned_data.get("attachments")
        if uploaded_files and form.instance.pk:
            create_attachments(
                form.instance,
                uploaded_files,
                user,
            )


def _save_deeds(claim, deed_formset, user):
    """Save the بنچاق rows and, inside each, its registered ownership deeds."""
    deed_formset.instance = claim
    changed = deed_formset.save(commit=False)

    for deed in deed_formset.deleted_objects:
        # Deleting a بنچاق removes its registered deeds too (CASCADE), so their
        # attachments go with it.
        for registered in deed.registered_ownership_deeds.all():
            delete_object_attachments(registered)
        delete_object_attachments(deed)
        deed.delete()

    for deed in changed:
        deed.claim = claim
        normalize_blank_model_dates(deed)
        deed.save()
    deed_formset.save_m2m()

    for form in deed_formset.forms:
        if not form.instance.pk or not form.cleaned_data or form.cleaned_data.get("DELETE"):
            continue
        uploaded_files = form.cleaned_data.get("attachments")
        if uploaded_files:
            create_attachments(form.instance, uploaded_files, user)
        _save_registered_deeds(form.instance, form.registered_formset, user)


def _save_registered_deeds(deed, registered_formset, user):
    registered_formset.instance = deed
    changed = registered_formset.save(commit=False)

    for registered in registered_formset.deleted_objects:
        delete_object_attachments(registered)
        registered.delete()

    for registered in changed:
        registered.notarial_transfer_deed = deed
        registered.save()
    registered_formset.save_m2m()

    for form in registered_formset.forms:
        if not form.instance.pk or form.cleaned_data.get("DELETE"):
            continue
        uploaded_files = form.cleaned_data.get("attachments")
        if uploaded_files:
            create_attachments(form.instance, uploaded_files, user)


@transaction.atomic
def save_claim_bundle(bundle, user=None):
    if bundle._is_valid is not True:
        raise ValueError("Claim authoring bundle must be validated before saving.")

    if bundle.partner_mode:
        return _save_claim_with_partners(bundle, user)

    if bundle.is_edit:
        member = _save_member(bundle.member_form, bundle.phone_formset, user)
    elif bundle.member_mode == MemberLinkForm.MODE_EXISTING:
        member = bundle.member_link_form.cleaned_data["existing_member"]
        create_identity_images(member, bundle.member_link_form.cleaned_data.get("existing_member_attachments"), user)
    else:
        member = _save_member(bundle.member_form, bundle.phone_formset, user)

    claim = bundle.claim_form.save(commit=False)
    claim.save()
    bundle.claim_form.save_m2m()
    create_attachments(
        claim,
        bundle.claim_form.cleaned_data.get("attachments"),
        user,
    )

    _save_memberships(claim, member, bundle, user)
    _save_payments(claim, bundle.payment_formset, user)
    _save_formset_documents(claim, bundle.poa_formset, user)
    _save_deeds(claim, bundle.deed_formset, user)
    delete_attachment_queryset(
        bundle.attachment_deletion_form.cleaned_data.get("delete_attachments", [])
    )
    return claim


def _save_claim_core_and_related(claim_form, bundle, user):
    claim = claim_form.save(commit=False)
    claim.save()
    claim_form.save_m2m()
    create_attachments(
        claim,
        claim_form.cleaned_data.get("attachments"),
        user,
    )
    return claim


def _save_claim_with_partners(bundle, user):
    claim = _save_claim_core_and_related(bundle.claim_form, bundle, user)
    _save_partners(claim, bundle.partners, user)
    _save_payments(claim, bundle.payment_formset, user)
    _save_formset_documents(claim, bundle.poa_formset, user)
    _save_deeds(claim, bundle.deed_formset, user)
    delete_attachment_queryset(
        bundle.attachment_deletion_form.cleaned_data.get("delete_attachments", [])
    )
    return claim


@transaction.atomic
def save_member_bundle(bundle, user=None):
    member = _save_member(bundle.member_form, bundle.phone_formset, user)
    delete_attachment_queryset(
        bundle.attachment_deletion_form.cleaned_data.get("delete_attachments", [])
    )
    return member
