import re

from django.db import migrations, models


def fill_file_number_sort(apps, schema_editor):
    Claim = apps.get_model("ownership_claims", "OwnershipClaim")
    batch = []
    for claim in Claim.objects.only("pk", "file_number").iterator():
        match = re.search(r"\d+", claim.file_number or "")
        claim.file_number_sort = int(match.group()[:15]) if match else None
        batch.append(claim)
        if len(batch) >= 500:
            Claim.objects.bulk_update(batch, ["file_number_sort"])
            batch = []
    if batch:
        Claim.objects.bulk_update(batch, ["file_number_sort"])


class Migration(migrations.Migration):

    dependencies = [
        ("ownership_claims", "0005_phase_2_9_claim_flags_identity_images"),
    ]

    operations = [
        migrations.AddField(
            model_name="ownershipclaim",
            name="file_number_sort",
            field=models.BigIntegerField(
                blank=True,
                db_index=True,
                editable=False,
                help_text="فقط برای مرتب‌سازی؛ از شماره عضویت به‌طور خودکار ساخته می‌شود.",
                null=True,
                verbose_name="بخش عددی شماره عضویت",
            ),
        ),
        migrations.RunPython(fill_file_number_sort, migrations.RunPython.noop),
    ]
