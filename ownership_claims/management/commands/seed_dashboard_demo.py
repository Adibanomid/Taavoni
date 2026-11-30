import base64
import hashlib
import random
from datetime import date
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ownership_claims.models import (
    Account,
    attachments_manager,
    ClaimMembership,
    LandAllocationReference,
    Member,
    MemberIdentityImage,
    MemberPhone,
    NotarialTransferDeed,
    OwnershipClaim,
    Region,
    OwnershipClaimStatus,
    Payment,
    PowerOfAttorney,
    RegisteredOwnershipDeed,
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
        claims = list(OwnershipClaim.objects.filter(region__name="DEMO"))
        members = list(Member.objects.filter(membership_number__startswith=f"{DEMO_PREFIX}M-"))
        accounts = list(Account.objects.filter(account_number__startswith=DEMO_ACCOUNT_PREFIX))

        related_objects = [*claims, *members, *accounts]
        for model in (
            PowerOfAttorney,
            NotarialTransferDeed,
            Payment,
        ):
            related_objects.extend(model.objects.filter(claim__in=claims))
        related_objects.extend(RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim__in=claims))

        attachments = []
        for instance in related_objects:
            manager = attachments_manager(instance)
            if manager is not None:
                attachments.extend(manager.all())

        attachment_count = len(attachments)
        for attachment in attachments:
            attachment.file.delete(save=False)
            attachment.delete()

        payment_count = Payment.objects.filter(claim__in=claims).count()
        document_count = sum(
            model.objects.filter(claim__in=claims).count()
            for model in (PowerOfAttorney, NotarialTransferDeed)
        )
        document_count += RegisteredOwnershipDeed.objects.filter(notarial_transfer_deed__claim__in=claims).count()
        document_count += sum(1 for claim in claims if claim.union_card_image)
        for claim in claims:
            if claim.union_card_image:
                claim.union_card_image.delete(save=False)
        for image in MemberIdentityImage.objects.filter(member__in=members):
            image.file.delete(save=False)
        claim_count = len(claims)
        member_count = len(members)
        account_count = len(accounts)

        # ClaimMembership rows cascade-delete with the claim; delete claims
        # before members since Member uses PROTECT on that relation.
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
            ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))

            claim_documents = self.create_documents(index, claim, member, rng)
            documents.extend(claim_documents)
            claim_payments = self.create_payments(index, claim, accounts, rng)
            payments.extend(claim_payments)

            if index % 3 != 0:
                attachments.append(self.add_attachment(claim, index))
            if index <= member_count and index % 2 == 0:
                self.add_identity_image(member, index)
            for offset, document in enumerate(claim_documents, start=1):
                if (index + offset) % 4 != 0:
                    attachments.append(
                        self.add_attachment(document, index * 10 + offset)
                    )
            for offset, payment in enumerate(claim_payments, start=1):
                if (index + offset) % 5 != 0:
                    attachments.append(
                        self.add_attachment(payment, index * 10 + offset)
                    )

        # A few claims demonstrate the multi-member case: a second person is
        # linked to the claim with a split share, instead of the old
        # claim-to-claim "partners" relation (removed with phase 2.5).
        for index in range(0, len(claims) - 1, 29):
            primary_claim = claims[index]
            co_member = members[(index + 5) % member_count]
            primary_membership = primary_claim.claim_memberships.first()
            if primary_membership and primary_membership.member_id != co_member.pk:
                primary_membership.share = Decimal("0.5")
                primary_membership.save(update_fields=["share"])
                ClaimMembership.objects.create(claim=primary_claim, member=co_member, share=Decimal("0.5"))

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
        )
        if index % 10 != 0:
            phone_number = f"0912{index % 37:03d}{index % 19:04d}" if index % 23 else "09120000000"
            MemberPhone.objects.create(member=member, phone_number=phone_number, phone_type=MemberPhone.PhoneType.MOBILE)
        if index % 6 == 0:
            MemberPhone.objects.create(member=member, phone_number=f"02144{index:05d}", phone_type=MemberPhone.PhoneType.HOME)
        return member

    def create_claim(self, index, member, references, rng):
        statuses = [
            OwnershipClaimStatus.INCOMPLETE,
            OwnershipClaimStatus.UNCONFIRMED,
            OwnershipClaimStatus.UNCONFIRMED,
            OwnershipClaimStatus.UNCONFIRMED,
            OwnershipClaimStatus.CONFIRMED,
            OwnershipClaimStatus.CONFIRMED,
            OwnershipClaimStatus.CONFIRMED,
            OwnershipClaimStatus.CONFIRMED,
            OwnershipClaimStatus.SUSPECTED_FORGERY,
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
        claim = OwnershipClaim.objects.create(
            file_number=index,
            region=Region.objects.get_or_create(name="DEMO")[0],
            land_allocation_reference=None if index % 31 == 0 else references[(index * 7) % len(references)],
            primary_evidence_type=evidence_types[(index * 5) % len(evidence_types)],
            allocated_area_sqm=areas[(index * 3) % len(areas)],
            is_primary_member=index % 5 != 0,
            is_ministry_list_member=index % 4 == 0,
            status=statuses[(index * 7) % len(statuses)],
            expected_total_price=expected_prices[(index * 5) % len(expected_prices)],
            notes="پرونده ساختگی برای ارزیابی نمودارها" if index % 8 == 0 else "",
        )
        if index % 5 not in {0, 4}:
            claim.union_card_image.save(
                f"demo-card-{index}.png",
                ContentFile(PLACEHOLDER_PNG + f"demo-card-{index}".encode("utf-8")),
                save=True,
            )
        return claim

    def create_documents(self, index, claim, member, rng):
        documents = []
        document_date = date(1997 + (index % 8), 1 + (index % 12), 1 + (index % 27))

        if index % 6 != 0:
            duplicate_number = index - 1 if index % 24 == 0 else index
            documents.append(
                PowerOfAttorney.objects.create(
                    claim=claim,
                    sequence=1,
                    date=None if index % 17 == 0 else document_date,
                    principal_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
                    attorney_name=str(member),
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
                date=None if index % 21 == 0 else date(2002 + (index % 5), 1 + (index % 12), 1 + (index % 27)),
                transferor_name="شرکت تعاونی مسکن کارگران برق منطقه‌ای تهران",
                transferee_name=str(member),
                deed_number=f"{49000 + duplicate_number}",
                deed_serial=f"{980000 + duplicate_number}",
                notary_office_number=str([95, 224, 319][index % 3]),
                notary_city=["تهران", "کرج"][index % 2],
            )
            documents.append(deed)

        if deed is not None and index % 3 != 0:
            documents.append(
                RegisteredOwnershipDeed.objects.create(
                    notarial_transfer_deed=deed,
                    ownership_booklet_number=f"{460000 + index}",
                    registration_number=f"{32000 + index}",
                    registry_book_number=str(280 + index % 15),
                    registry_page_number=str(100 + index % 300),
                    registered_owner_name=str(member),
                    based_on_notary_office_number=str([95, 224, 319][index % 3]),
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
                )
            )
        return payments

    def add_identity_image(self, member, sequence):
        content = PLACEHOLDER_PNG + f"demo-identity-{sequence}".encode("utf-8")
        image = MemberIdentityImage(member=member, original_filename=f"demo-identity-{sequence}.png")
        image.file.save(f"demo-identity-{sequence}.png", ContentFile(content), save=False)
        image.save()
        return image

    def add_attachment(self, instance, sequence):
        content = PLACEHOLDER_PNG + f"demo-{sequence}-{instance._meta.label_lower}".encode("utf-8")
        digest = hashlib.sha256(content).hexdigest()
        attachment = attachments_manager(instance).model(
            title=f"پیوست ساختگی {sequence}",
            original_filename=f"demo-evidence-{sequence}.png",
            sha256=digest,
        )
        setattr(attachment, attachment.owner_field, instance)
        attachment.file.save(f"demo-evidence-{sequence}-{instance._meta.model_name}.png", ContentFile(content), save=False)
        attachment.save()
        return attachment

    def format_counts(self, verb, counts):
        return (
            f"{verb}: {counts['members']} members, {counts['claims']} claims, "
            f"{counts['documents']} documents, {counts['payments']} payments, "
            f"{counts['attachments']} attachments, {counts['accounts']} accounts."
        )
