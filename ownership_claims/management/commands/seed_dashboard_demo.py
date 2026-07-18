import base64
import hashlib
import random
from datetime import date
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ownership_claims.models import (
    Account,
    Attachment,
    EvidenceStatus,
    LandAllocationReference,
    Member,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
    UnionCard,
)


DEMO_PREFIX = "DEMO-"
DEMO_ACCOUNT_PREFIX = "DEMO-ACCOUNT-"
IRAN_MAJOR_CITIES = (
    "تهران",
    "مشهد",
    "اصفهان",
    "شیراز",
    "تبریز",
    "کرج",
    "قم",
    "اهواز",
    "کرمانشاه",
    "رشت",
    "ارومیه",
    "زاهدان",
    "کرمان",
    "یزد",
    "بندرعباس",
    "همدان",
    "ساری",
    "قزوین",
    "اردبیل",
    "سنندج",
)
PLACEHOLDER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUB"
    "AScY42YAAAAASUVORK5CYII="
)


class Command(BaseCommand):
    help = "Create or remove deterministic fabricated ownership-claims data for dashboard evaluation."

    def add_arguments(self, parser):
        parser.add_argument("--clear", action="store_true", help="Remove only records created by this command.")
        parser.add_argument("--count", type=int, default=180, help="Number of fabricated claim files to create.")
        parser.add_argument("--seed", type=int, default=14030512, help="Deterministic random seed.")

    def handle(self, *args, **options):
        if options["clear"]:
            counts = self.clear_demo_data()
            self.stdout.write(self.style.SUCCESS(self.format_counts("Removed", counts)))
            return

        count = options["count"]
        if count < 20:
            raise CommandError("Use --count 20 or greater so dashboard distributions remain meaningful.")

        references = list(LandAllocationReference.objects.order_by("pk"))
        if not references:
            raise CommandError("No land allocation references exist. Create the employer-approved references first.")

        self.clear_demo_data()
        counts = self.create_demo_data(references, count, options["seed"])
        self.stdout.write(self.style.SUCCESS(self.format_counts("Created", counts)))
        self.stdout.write(
            self.style.WARNING(
                f"Used {len(references)} existing allocation references; created 0 allocation references."
            )
        )

    @transaction.atomic
    def clear_demo_data(self):
        claims = list(OwnershipClaim.objects.filter(file_number__startswith=f"{DEMO_PREFIX}C-"))
        members = list(Member.objects.filter(membership_number__startswith=f"{DEMO_PREFIX}M-"))
        accounts = list(Account.objects.filter(account_number__startswith=DEMO_ACCOUNT_PREFIX))

        related_objects = [*claims, *members, *accounts]
        for model in (
            UnionCard,
            PowerOfAttorney,
            NotarialTransferDeed,
            RegisteredOwnershipDeed,
            Payment,
        ):
            related_objects.extend(model.objects.filter(claim__in=claims))

        attachments = []
        for instance in related_objects:
            content_type = ContentType.objects.get_for_model(instance)
            attachments.extend(
                Attachment.objects.filter(content_type=content_type, object_id=instance.pk)
            )

        attachment_count = len(attachments)
        for attachment in attachments:
            attachment.file.delete(save=False)
            attachment.delete()

        payment_count = Payment.objects.filter(claim__in=claims).count()
        document_count = sum(
            model.objects.filter(claim__in=claims).count()
            for model in (UnionCard, PowerOfAttorney, NotarialTransferDeed, RegisteredOwnershipDeed)
        )
        claim_count = len(claims)
        member_count = len(members)
        account_count = len(accounts)

        OwnershipClaim.objects.filter(pk__in=[claim.pk for claim in claims]).delete()
        Member.objects.filter(pk__in=[member.pk for member in members]).delete()
        Account.objects.filter(pk__in=[account.pk for account in accounts]).delete()

        return {
            "members": member_count,
            "claims": claim_count,
            "documents": document_count,
            "payments": payment_count,
            "attachments": attachment_count,
            "accounts": account_count,
        }

    @transaction.atomic
    def create_demo_data(self, references, claim_count, seed):
        rng = random.Random(seed)
        accounts = self.create_accounts()
        member_count = max(20, int(claim_count * 0.82))
        members = [self.create_member(index, rng) for index in range(1, member_count + 1)]
        claims = []
        documents = []
        payments = []
        attachments = []

        for index in range(1, claim_count + 1):
            member = members[(index - 1) % member_count]
            claim = self.create_claim(index, member, references, rng)
            claims.append(claim)

            claim_documents = self.create_documents(index, claim, rng)
            documents.extend(claim_documents)
            claim_payments = self.create_payments(index, claim, accounts, rng)
            payments.extend(claim_payments)

            if index % 3 != 0:
                attachments.append(self.add_attachment(claim, Attachment.AttachmentType.DOCUMENT_SCAN, index))
            if index <= member_count and index % 2 == 0:
                attachments.append(self.add_attachment(member, Attachment.AttachmentType.IDENTITY, index))
            for offset, document in enumerate(claim_documents, start=1):
                if (index + offset) % 4 != 0:
                    attachments.append(
                        self.add_attachment(document, Attachment.AttachmentType.DOCUMENT_SCAN, index * 10 + offset)
                    )
            for offset, payment in enumerate(claim_payments, start=1):
                if (index + offset) % 5 != 0:
                    attachments.append(
                        self.add_attachment(payment, Attachment.AttachmentType.PAYMENT_RECEIPT, index * 10 + offset)
                    )

        for index in range(0, len(claims) - 1, 29):
            claims[index].partners.add(claims[index + 1])

        return {
            "members": len(members),
            "claims": len(claims),
            "documents": len(documents),
            "payments": len(payments),
            "attachments": len(attachments),
            "accounts": len(accounts),
        }

    def create_accounts(self):
        definitions = [
            ("حساب آزمایشی تعاونی", Account.AccountType.UNION, "بانک ملی"),
            ("حساب آزمایشی شرکت عمران", Account.AccountType.DEVELOPMENT_COMPANY, "بانک تجارت"),
            ("حساب آزمایشی شخص واسط", Account.AccountType.INDIVIDUAL, "بانک صادرات"),
            ("حساب آزمایشی نامشخص", Account.AccountType.UNKNOWN, ""),
        ]
        accounts = []
        for index, (name, account_type, bank) in enumerate(definitions, start=1):
            accounts.append(
                Account.objects.create(
                    account_name=name,
                    bank_name=bank,
                    account_number=f"{DEMO_ACCOUNT_PREFIX}{index:02d}",
                    iban=f"IR{index:02d}{'7' * 22}",
                    owner_name=name,
                    account_type=account_type,
                    notes="داده ساختگی برای ارزیابی داشبورد",
                )
            )
        return accounts

    def create_member(self, index, rng):
        first_names = [
            "احمد", "محمد", "علی", "رضا", "حسین", "مهدی", "سعید", "هادی",
            "مریم", "فاطمه", "زهرا", "مژگان", "نسرین", "لیلا", "سمیه", "پروین",
        ]
        last_names = [
            "حسینی", "محمدی", "بهمن پور", "زین الدینی", "محمودی", "نائینی",
            "فردوسی", "خسروان", "حکمت پور", "جمالی", "کریمی", "مرادی",
            "صادقی", "رستمی", "کاظمی", "توکلی", "نوری", "شریفی",
        ]
        first_name = first_names[(index * 7) % len(first_names)]
        last_name = last_names[(index * 11) % len(last_names)]
        national_id = None if index % 13 == 0 else f"8{index:09d}"
        member = Member.objects.create(
            membership_number=f"{DEMO_PREFIX}M-{index:04d}",
            first_name=first_name,
            last_name=last_name,
            father_name=first_names[(index * 3) % 8],
            birth_date=None if index % 17 == 0 else date(1948 + (index % 37), 1 + (index % 12), 1 + (index % 27)),
            national_id=national_id,
            birth_certificate_number="" if index % 9 == 0 else f"ش-{30000 + index}",
            address="" if index % 11 == 0 else f"تهران، منطقه {1 + index % 20}، نشانی آزمایشی {index}",
            share_amount=Decimal(str([1, 1.5, 2, 2.5, 3][index % 5])),
            is_primary_member=index % 5 != 0,
            is_ministry_list_member=index % 4 == 0,
            notes="داده ساختگی داشبورد" if index % 7 == 0 else "",
        )
        if index % 10 != 0:
            phone_number = f"0912{index % 37:03d}{index % 19:04d}" if index % 23 else "09120000000"
            MemberPhone.objects.create(member=member, phone_number=phone_number, phone_type=MemberPhone.PhoneType.MOBILE)
        if index % 6 == 0:
            MemberPhone.objects.create(member=member, phone_number=f"02144{index:05d}", phone_type=MemberPhone.PhoneType.HOME)
        return member

    def create_claim(self, index, member, references, rng):
        statuses = [
            OwnershipClaimStatus.UNKNOWN,
            OwnershipClaimStatus.CLAIMED,
            OwnershipClaimStatus.CLAIMED,
            OwnershipClaimStatus.ACCEPTED,
            OwnershipClaimStatus.ACCEPTED,
            OwnershipClaimStatus.REJECTED,
            OwnershipClaimStatus.DISPUTED,
            OwnershipClaimStatus.NEEDS_REVIEW,
            OwnershipClaimStatus.NEEDS_REVIEW,
            OwnershipClaimStatus.SUSPICIOUS,
            OwnershipClaimStatus.SUSPECTED_FORGERY,
            OwnershipClaimStatus.CONFIRMED_FORGERY,
        ]
        evidence_types = [
            OwnershipClaim.PrimaryEvidenceType.POWER_OF_ATTORNEY,
            OwnershipClaim.PrimaryEvidenceType.POWER_OF_ATTORNEY,
            OwnershipClaim.PrimaryEvidenceType.UNION_CARD,
            OwnershipClaim.PrimaryEvidenceType.NOTARIAL_TRANSFER_DEED,
            OwnershipClaim.PrimaryEvidenceType.REGISTERED_OWNERSHIP_DEED,
            OwnershipClaim.PrimaryEvidenceType.MIXED,
            OwnershipClaim.PrimaryEvidenceType.UNKNOWN,
        ]
        areas = [225, 300, 450, 450, 450, 600, 900, 1350, 1800, None]
        expected_prices = [1140000, 1140000, 1500000, 2280000, 3000000, None]
        return OwnershipClaim.objects.create(
            file_number=f"{DEMO_PREFIX}C-{index:04d}",
            member=member,
            land_allocation_reference=None if index % 31 == 0 else references[(index * 7) % len(references)],
            primary_evidence_type=evidence_types[(index * 5) % len(evidence_types)],
            allocated_area_sqm=areas[(index * 3) % len(areas)],
            entitlement_units=None if index % 14 == 0 else Decimal(str([0.5, 1, 1.5, 2, 3][index % 5])),
            is_free_buyer=index % 9 == 0,
            status=statuses[(index * 7) % len(statuses)],
            expected_total_price=expected_prices[(index * 5) % len(expected_prices)],
            notes="پرونده ساختگی برای ارزیابی نمودارها" if index % 8 == 0 else "",
        )

    def create_documents(self, index, claim, rng):
        documents = []
        evidence_statuses = list(EvidenceStatus.values)
        document_date = date(1997 + (index % 8), 1 + (index % 12), 1 + (index % 27))

        if index % 5 not in {0, 4}:
            documents.append(
                UnionCard.objects.create(
                    claim=claim,
                    document_number=f"UC-DOC-{index:05d}",
                    document_date=None if index % 19 == 0 else document_date,
                    status=evidence_statuses[index % len(evidence_statuses)],
                    card_number=f"CARD-{(index if index % 22 else index - 1):05d}",
                    holder_name=str(claim.member),
                    prepaid_amount=[350000, 500000, 740000][index % 3],
                )
            )

        if index % 6 != 0:
            duplicate_number = index - 1 if index % 24 == 0 else index
            documents.append(
                PowerOfAttorney.objects.create(
                    claim=claim,
                    document_number=f"POA-DOC-{index:05d}",
                    document_date=None if index % 17 == 0 else document_date,
                    status=evidence_statuses[(index + 1) % len(evidence_statuses)],
                    principal_name="شرکت تعاونی برق",
                    attorney_name=str(claim.member),
                    poa_number=f"{97000 + duplicate_number}",
                    poa_serial=f"{220000 + (duplicate_number if index % 27 else duplicate_number - 1)}",
                    notary_office_number=str([95, 117, 224, 319][index % 4]),
                    notary_city=IRAN_MAJOR_CITIES[(index * 7) % len(IRAN_MAJOR_CITIES)],
                )
            )

        deed = None
        if index % 4 in {0, 1, 2}:
            duplicate_number = index - 1 if index % 28 == 0 else index
            deed = NotarialTransferDeed.objects.create(
                claim=claim,
                document_number=f"NTD-DOC-{index:05d}",
                document_date=None if index % 21 == 0 else date(2002 + (index % 5), 1 + (index % 12), 1 + (index % 27)),
                status=evidence_statuses[(index + 2) % len(evidence_statuses)],
                transferor_name="شرکت تعاونی برق",
                transferee_name=str(claim.member),
                deed_number=f"{49000 + duplicate_number}",
                deed_serial=f"{980000 + duplicate_number}",
                notary_office_number=str([95, 224, 319][index % 3]),
                notary_city=["تهران", "کرج"][index % 2],
            )
            documents.append(deed)

        if index % 3 != 0:
            match_statuses = list(RegisteredOwnershipDeed.MatchStatus.values)
            match_status = match_statuses[index % len(match_statuses)]
            based_on_deed = deed if deed and match_status in {
                RegisteredOwnershipDeed.MatchStatus.MATCHED,
                RegisteredOwnershipDeed.MatchStatus.CONFLICTED,
            } else None
            based_on_number = deed.deed_number if deed else f"{49500 + index}"
            if match_status == RegisteredOwnershipDeed.MatchStatus.CONFLICTED:
                based_on_number = f"{int(based_on_number) + 7}"
            documents.append(
                RegisteredOwnershipDeed.objects.create(
                    claim=claim,
                    document_number=f"ROD-DOC-{index:05d}",
                    document_date=None if index % 23 == 0 else date(2003 + (index % 5), 1 + (index % 12), 1 + (index % 27)),
                    status=evidence_statuses[(index + 3) % len(evidence_statuses)],
                    registered_reference=f"{316 + index % 5}/{1400 + index}",
                    ownership_booklet_number=f"{460000 + index}",
                    registration_number=f"{32000 + index}",
                    registry_book_number=str(280 + index % 15),
                    registry_page_number=str(100 + index % 300),
                    registered_owner_name=str(claim.member),
                    based_on_deed_number=based_on_number,
                    based_on_notary_office_number=str([95, 224, 319][index % 3]),
                    based_on_transfer_deed=based_on_deed,
                    based_on_match_status=match_status,
                )
            )
        return documents

    def create_payments(self, index, claim, accounts, rng):
        payment_count = [0, 1, 1, 2, 2, 3, 4, 5][index % 8]
        if payment_count == 0:
            return []

        expected = int(claim.expected_total_price or 1140000)
        relation = index % 5
        if relation == 0:
            total = expected
        elif relation == 1:
            total = int(expected * 0.45)
        elif relation == 2:
            total = int(expected * 0.75)
        elif relation == 3:
            total = int(expected * 1.12)
        else:
            total = int(expected * 0.92)

        base_amount = total // payment_count
        payments = []
        for offset in range(payment_count):
            amount = base_amount if offset < payment_count - 1 else total - (base_amount * (payment_count - 1))
            duplicate_receipt = index - 1 if index % 26 == 0 else index
            payments.append(
                Payment.objects.create(
                    claim=claim,
                    paid_at=None if (index + offset) % 29 == 0 else date(1997 + ((index + offset) % 10), 1 + ((index * 3 + offset) % 12), 1 + ((index + offset) % 27)),
                    amount=amount,
                    destination_account=None if (index + offset) % 17 == 0 else accounts[(index + offset) % len(accounts)],
                    receipt_number="" if (index + offset) % 19 == 0 else f"REC-{duplicate_receipt:05d}-{offset + 1}",
                    status=list(EvidenceStatus.values)[(index + offset) % len(EvidenceStatus.values)],
                    notes="پرداخت ساختگی داشبورد" if offset == 0 and index % 12 == 0 else "",
                )
            )
        return payments

    def add_attachment(self, instance, attachment_type, sequence):
        content = PLACEHOLDER_PNG + f"demo-{sequence}-{instance._meta.label_lower}".encode("utf-8")
        digest = hashlib.sha256(content).hexdigest()
        attachment = Attachment(
            content_object=instance,
            attachment_type=attachment_type,
            title=f"پیوست ساختگی {sequence}",
            original_filename=f"demo-evidence-{sequence}.png",
            sha256=digest,
            notes="فایل ساختگی قابل حذف با seed_dashboard_demo --clear",
        )
        attachment.file.save(f"demo-evidence-{sequence}-{instance._meta.model_name}.png", ContentFile(content), save=False)
        attachment.save()
        return attachment

    def format_counts(self, verb, counts):
        return (
            f"{verb}: {counts['members']} members, {counts['claims']} claims, "
            f"{counts['documents']} documents, {counts['payments']} payments, "
            f"{counts['attachments']} attachments, {counts['accounts']} accounts."
        )
