import django.db.models.deletion
from django.db import migrations, models


def attach_registered_deeds_to_notarial_deeds(apps, schema_editor):
    """Registered deeds used to hang off the claim directly; they now hang off
    a بنچاق. Each existing registered deed joins its claim's first بنچاق. A
    claim that has registered deeds but no بنچاق gets one empty بنچاق record
    (only the number already recorded on the deed, if any) so no deed is lost."""
    NotarialTransferDeed = apps.get_model("ownership_claims", "NotarialTransferDeed")
    RegisteredOwnershipDeed = apps.get_model("ownership_claims", "RegisteredOwnershipDeed")
    for deed in RegisteredOwnershipDeed.objects.all().order_by("pk"):
        parent = NotarialTransferDeed.objects.filter(claim_id=deed.claim_id).order_by("pk").first()
        if parent is None:
            parent = NotarialTransferDeed.objects.create(
                claim_id=deed.claim_id,
                transferor_name="",
                transferee_name="",
                deed_number=deed.based_on_deed_number or "",
            )
        deed.notarial_transfer_deed_id = parent.pk
        deed.based_on_deed_number = parent.deed_number
        deed.save(update_fields=["notarial_transfer_deed", "based_on_deed_number"])


class Migration(migrations.Migration):

    dependencies = [
        ("ownership_claims", "0006_claim_file_number_sort"),
    ]

    operations = [
        # --- claim fields removed
        migrations.RemoveIndex(model_name="ownershipclaim", name="ownership_c_is_free_caec7e_idx"),
        migrations.RemoveField(model_name="ownershipclaim", name="entitlement_units"),
        migrations.RemoveField(model_name="ownershipclaim", name="is_free_buyer"),
        migrations.AlterField(
            model_name="ownershipclaim",
            name="primary_evidence_type",
            field=models.CharField(
                choices=[
                    ("union_card", "کارت تعاونی"),
                    ("power_of_attorney", "وکالتنامه"),
                    ("notarial_transfer_deed", "بنچاق"),
                    ("registered_ownership_deed", "سند مالکیت ثبتی"),
                    ("mixed", "ترکیبی"),
                    ("unknown", "نامشخص"),
                ],
                default="unknown",
                max_length=50,
                verbose_name="مستند اصلی عضویت",
            ),
        ),
        # --- ClaimDocumentBase removed
        migrations.RenameField("powerofattorney", "document_date", "date"),
        migrations.RenameField("notarialtransferdeed", "document_date", "date"),
        migrations.AlterField(
            model_name="powerofattorney",
            name="date",
            field=models.DateField(blank=True, null=True, verbose_name="تاریخ"),
        ),
        migrations.AlterField(
            model_name="notarialtransferdeed",
            name="date",
            field=models.DateField(blank=True, null=True, verbose_name="تاریخ"),
        ),
        migrations.RemoveField(model_name="registeredownershipdeed", name="document_date"),
        migrations.RemoveField(model_name="powerofattorney", name="document_number"),
        migrations.RemoveField(model_name="notarialtransferdeed", name="document_number"),
        migrations.RemoveField(model_name="registeredownershipdeed", name="document_number"),
        # --- a claim now has many بنچاق
        migrations.AlterField(
            model_name="notarialtransferdeed",
            name="claim",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="notarial_transfer_deeds",
                to="ownership_claims.ownershipclaim",
                verbose_name="پرونده عضویت",
            ),
        ),
        migrations.AlterField(
            model_name="notarialtransferdeed",
            name="deed_number",
            field=models.CharField(db_index=True, max_length=100, verbose_name="شماره بنچاق"),
        ),
        migrations.AlterModelOptions(
            name="notarialtransferdeed",
            options={"ordering": ["claim", "pk"], "verbose_name": "بنچاق", "verbose_name_plural": "بنچاق ها"},
        ),
        # --- a بنچاق now has many registered deeds
        migrations.AddField(
            model_name="registeredownershipdeed",
            name="notarial_transfer_deed",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name="registered_ownership_deeds",
                to="ownership_claims.notarialtransferdeed",
                verbose_name="بنچاق",
            ),
        ),
        migrations.RunPython(attach_registered_deeds_to_notarial_deeds, migrations.RunPython.noop),
        migrations.RemoveField(model_name="registeredownershipdeed", name="claim"),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="notarial_transfer_deed",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name="registered_ownership_deeds",
                to="ownership_claims.notarialtransferdeed",
                verbose_name="بنچاق",
            ),
        ),
        migrations.AlterModelOptions(
            name="registeredownershipdeed",
            options={
                "ordering": ["notarial_transfer_deed", "pk"],
                "verbose_name": "سند مالکیت ثبتی",
                "verbose_name_plural": "اسناد مالکیت ثبتی",
            },
        ),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="registered_reference",
            field=models.CharField(blank=True, db_index=True, max_length=100, verbose_name="پلاک ثبتی"),
        ),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="ownership_booklet_number",
            field=models.CharField(db_index=True, max_length=100, verbose_name="شماره دفترچه مالکیت"),
        ),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="registered_owner_name",
            field=models.CharField(max_length=200, verbose_name="نام درج شده در سند"),
        ),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="based_on_deed_number",
            field=models.CharField(blank=True, db_index=True, editable=False, max_length=100, verbose_name="طبق سند شماره"),
        ),
        migrations.AlterField(
            model_name="registeredownershipdeed",
            name="based_on_notary_office_number",
            field=models.CharField(blank=True, max_length=50, verbose_name="شماره دفترخانه"),
        ),
        # --- label renames
        migrations.AlterField(
            model_name="landallocationreference",
            name="code",
            field=models.CharField(db_index=True, max_length=100, unique=True, verbose_name="منشاء تفویض وکالت"),
        ),
        migrations.AlterField(
            model_name="ownershipclaim",
            name="land_allocation_reference",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="ownership_claims",
                to="ownership_claims.landallocationreference",
                verbose_name="منشاء تفویض وکالت",
            ),
        ),
        migrations.AlterModelOptions(
            name="landallocationreference",
            options={"verbose_name": "منشاء تفویض وکالت", "verbose_name_plural": "منشاءهای تفویض وکالت"},
        ),
    ]
