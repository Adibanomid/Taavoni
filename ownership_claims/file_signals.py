"""Remove files only after database changes commit, including cascading deletes."""
import logging
from django.db import transaction
from django.db.models.signals import post_delete, pre_save
from .models import ATTACHMENT_MODELS, Member, OwnershipClaim

logger = logging.getLogger(__name__)
FILE_FIELDS = {**{model: "file" for model in ATTACHMENT_MODELS}, Member: "photo", OwnershipClaim: "union_card_image"}


def remove_after_commit(instance, field_name, using):
    field = getattr(instance, field_name)
    if not field or not field.name:
        return
    storage, name = field.storage, field.name
    def cleanup():
        # Do not remove a file still referenced by any supported field.
        if any(model.objects.using(using).filter(**{attribute: name}).exists()
               for model, attribute in FILE_FIELDS.items()):
            return
        try:
            storage.delete(name)
        except Exception:
            logger.exception("Could not remove stored file %s", name)
    transaction.on_commit(cleanup, using=using)


def deleted(sender, instance, using, **kwargs):
    remove_after_commit(instance, FILE_FIELDS[sender], using)


def replacing(sender, instance, using, **kwargs):
    if not instance.pk:
        return
    old = sender.objects.using(using).filter(pk=instance.pk).first()
    field = FILE_FIELDS[sender]
    if old and getattr(old, field).name != getattr(instance, field).name:
        remove_after_commit(old, field, using)


for model in FILE_FIELDS:
    post_delete.connect(deleted, sender=model, weak=False)
    pre_save.connect(replacing, sender=model, weak=False)
