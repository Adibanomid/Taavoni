# contracts/migrations/000X_transfer_documents.py

from django.db import migrations

def create_transfer_documents(apps, schema_editor):
    TransferDocument = apps.get_model(
        "contracts",
        "TransferDocument"
    )

    documents = [
        "66316",
        "31031",
        "11 هکتاری 316 اصلی",
        "1447 از 316 اصلی",
        "30 هکتار 316 اصلی",
        "316 اصلی",
        "32 هکتار از 316 اصلی",
        "3 هکتار 316 اصلی",
        "4 هکتار 316",
        "چندوکالتی",
        "کارتی",
        "متفرقه 28 کرج",
        "66318",
        "30427",
        "10471",
        "8142",
        "7394",
    ]

    for name in documents:
        TransferDocument.objects.get_or_create(name=name)


class Migration(migrations.Migration):

    dependencies = [
        ('contracts', '0010_contract_attorney_image_contract_payment_list_image_and_more'),
    ]

    operations = [
        migrations.RunPython(create_transfer_documents),
    ]