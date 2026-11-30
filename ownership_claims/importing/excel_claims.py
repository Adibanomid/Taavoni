from ownership_claims.claim_numbers import split_claim_number
import csv
import hashlib
import json
import re
import sqlite3
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.db import connections, transaction
from django.db.models import Sum
from django.utils import timezone

from ownership_claims.jalali import gregorian_to_jalali, jalali_to_gregorian
from ownership_claims.models import (
    Account,
    ClaimMembership,
    LandAllocationReference,
    Member,
    OwnershipClaim,
    Region,
    OwnershipClaimStatus,
    Payment,
)


DIGIT_TRANSLATION = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
FALSE_VALUES = {"", "0", "-", "---", "خیر", "ندارد", "فاقد", "false", "no"}
PAYMENT_ORDINALS = ("اولین", "دومین", "سومین", "چهارمین", "پنجمین", "ششمین", "هفتمین", "هشتمین")


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    header: str
    destination: str
    policy: str
    required: bool = False
    aliases: tuple[str, ...] = ()


COLUMN_SPECS = (
    ColumnSpec("source_sequence", "ردیف", "Import report only", "Compared with the physical Excel row."),
    ColumnSpec("ministry_marker", "عضو اصلی", "OwnershipClaim.is_ministry_list_member", "True when the cell mentions the Ministry of Cooperatives list."),
    ColumnSpec(
        "membership_number",
        "id",
        "Member.membership_number",
        "Required text identifier; Persian digits are normalized.",
        True,
        aliases=("شماره عضویت",),
    ),
    ColumnSpec("pieces", "قطعات", "OwnershipClaim.notes", "Preserved as a legacy note when present."),
    ColumnSpec("last_name", "نام خانوادگی", "Member.last_name", "Required trimmed text.", True),
    ColumnSpec("first_name", "نام", "Member.first_name", "Required trimmed text.", True),
    ColumnSpec("primary_evidence", "منشاء مالکیت", "OwnershipClaim.primary_evidence_type", "Mapped through an explicit evidence vocabulary."),
    ColumnSpec("poa_number", "شماره وکالتنامه", "OwnershipClaim.notes", "POA record is not created because principal and attorney fields are absent."),
    ColumnSpec("poa_date", "تاریخ وکالت", "OwnershipClaim.notes", "Jalali date is normalized when valid; incomplete POA remains unstructured."),
    ColumnSpec("allocated_area", "مساحت قطعات واگذاری", "OwnershipClaim.allocated_area_sqm", "Unit text is removed; whole square metres are stored."),
    ColumnSpec("primary_member_marker", "عضویت برابر اساسنامه تعاونی", "OwnershipClaim.is_primary_member", "True only for an explicit primary-member value."),
    ColumnSpec("allocation_reference", "مستند تفویض وکالت قانونی یا فاقدوجاهت قانونی", "OwnershipClaim.land_allocation_reference", "Must match an existing reference; unknown values block import.", True),
    ColumnSpec("free_buyer", "خریدار آزاد (غیر عضو- عدم وجود زمین)", "Ignored", "The free-buyer flag was removed from the data model (phase 2.12); the column is accepted and not imported."),
    ColumnSpec("card_paid_amount", "مبلغ واریزی هر کارت (امتیاز قطعات) به حساب تعاونی", "OwnershipClaim.notes", "Preserved in notes; no UnionCard is fabricated without card identity."),
    ColumnSpec("card_paid_unit", "واحد", "Validation only", "Expected to be Rial when an amount exists."),
    ColumnSpec("extra_collected", "اضافه دریافتی متهمان بابت هر کارت از خریداران", "OwnershipClaim.notes", "Preserved as legacy investigation data."),
    ColumnSpec("extra_collected_unit", "واحد", "Validation only", "Second repeated unit column, resolved by column order."),
    ColumnSpec("fictional_amount", "مبالغ صوری اعمال شده برای هر کارت در حساب های تعاونی", "OwnershipClaim.notes", "Preserved as legacy investigation data."),
    ColumnSpec("ownership_text", "توضیحات (دارای مالکیت /فاقد مالکیت)", "OwnershipClaim.notes", "Preserved verbatim; claim status remains needs-review."),
    ColumnSpec("membership_text", "عضویت", "OwnershipClaim.notes", "Preserved when it contains meaningful text."),
    ColumnSpec("declared_total_paid", "جمع کل واریزی عضو واریزی", "Reconciliation", "Must equal the sum of imported installment amounts."),
    ColumnSpec("balance", "کسر یا مازاد واریز از قیمت کل", "OwnershipClaim.expected_total_price", "Expected price is derived as declared total plus this signed difference."),
    ColumnSpec("last_person_first_name", "نام نفر آخر", "OwnershipClaim.notes", "Preserved as legacy transfer-chain information."),
    ColumnSpec("last_person_last_name", "فامیلی نفر آخر", "OwnershipClaim.notes", "Preserved as legacy transfer-chain information."),
    ColumnSpec("paid_to_union", "در وجه تعاونی", "Payment account policy", "Used only to classify the explicit account mapping."),
    ColumnSpec("paid_to_development", "در وجه شرکت عمران", "Payment account policy", "Used only to classify the explicit account mapping."),
)


@dataclass
class ImportIssue:
    severity: str
    code: str
    message: str
    excel_row: int | None = None
    source_sequence: str = ""
    field: str = ""
    source_value: str = ""
    normalized_value: str = ""
    destination: str = ""


@dataclass
class PaymentPlan:
    position: int
    paid_at: date | None
    amount: Decimal
    destination_account_id: int | None


@dataclass
class RowPlan:
    excel_row: int
    source_sequence: str
    membership_number: str
    first_name: str
    last_name: str
    claim_file_number: str
    member_id: int | None
    claim_id: int | None
    action: str
    is_primary_member: bool
    is_ministry_list_member: bool
    land_allocation_reference_id: int | None
    land_allocation_reference_code: str
    primary_evidence_type: str
    allocated_area_sqm: Decimal | None
    expected_total_price: Decimal | None
    declared_total_paid: Decimal | None
    notes: str
    payments: list[PaymentPlan] = field(default_factory=list)
    issues: list[ImportIssue] = field(default_factory=list)

    @property
    def payment_total(self):
        return sum((payment.amount for payment in self.payments), Decimal("0"))

    @property
    def blocking_count(self):
        return sum(issue.severity == "blocking" for issue in self.issues)


@dataclass
class ImportPreview:
    source_path: str
    source_fingerprint: str
    source_key: str
    sheet_name: str
    claim_prefix: str
    rows: list[RowPlan]
    global_issues: list[ImportIssue]
    column_mapping: list[dict]
    options: dict
    reconciliation: dict = field(default_factory=dict)

    @property
    def issues(self):
        return [*self.global_issues, *(issue for row in self.rows for issue in row.issues)]

    @property
    def blocking_count(self):
        return sum(issue.severity == "blocking" for issue in self.issues)

    @property
    def warning_count(self):
        return sum(issue.severity == "warning" for issue in self.issues)

    @property
    def valid_rows(self):
        return [row for row in self.rows if not row.blocking_count]

    def summary(self):
        return {
            "source_rows": len(self.rows),
            "valid_rows": len(self.valid_rows),
            "blocked_rows": sum(bool(row.blocking_count) for row in self.rows),
            "blocking_issues": self.blocking_count,
            "warnings": self.warning_count,
            "planned_creates": sum(row.action == "create" and not row.blocking_count for row in self.rows),
            "planned_skips": sum(row.action == "skip" and not row.blocking_count for row in self.rows),
            "planned_payments": sum(len(row.payments) for row in self.valid_rows if row.action == "create"),
            "planned_payment_total": sum(
                (row.payment_total for row in self.valid_rows if row.action == "create"), Decimal("0")
            ),
        }


def json_value(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if value is None:
        return ""
    return str(value)


def normalize_text(value):
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).translate(DIGIT_TRANSLATION)
    text = text.replace("ي", "ی").replace("ك", "ک").replace("\u200c", " ")
    return " ".join(text.split())


def normalize_header(value):
    # UI terminology changed; spreadsheets using the legacy wording remain valid.
    text = normalize_text(value).lower().replace("پرداخت", "واریز")
    return re.sub(r"[\s‌]+", " ", text).strip()


def normalize_identifier(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    return normalize_text(value)


def parse_decimal(value):
    if value is None or normalize_text(value) == "":
        return None, "blank"
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number = Decimal(str(value))
    else:
        text = normalize_text(value).replace(",", "").replace("٬", "").replace("٫", ".")
        text = re.sub(r"(?:تومان|ریال|مترمربع|متر مربع|متر|m2|㎡)", "", text, flags=re.IGNORECASE).strip()
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = f"-{text[1:-1]}"
        try:
            number = Decimal(text)
        except (InvalidOperation, ValueError):
            return None, "invalid"
    return number, "zero" if number == 0 else "value"


def parse_jalali_or_gregorian_date(value):
    if value is None or normalize_text(value) == "":
        return None, "blank", ""
    if isinstance(value, datetime):
        return value.date(), "value", value.date().isoformat()
    if isinstance(value, date):
        return value, "value", value.isoformat()

    text = normalize_text(value)
    if text in FALSE_VALUES:
        return None, "zero", text
    match = re.fullmatch(r"(\d{2,4})[./-](\d{1,2})[./-](\d{1,2})", text)
    if not match:
        return None, "invalid", text
    year, month, day = (int(part) for part in match.groups())
    if year < 100:
        year += 1300
    try:
        if 1300 <= year <= 1499:
            gy, gm, gd = jalali_to_gregorian(year, month, day)
            parsed = date(gy, gm, gd)
            if gregorian_to_jalali(parsed.year, parsed.month, parsed.day) != (year, month, day):
                raise ValueError
        elif 1900 <= year <= 2100:
            parsed = date(year, month, day)
        else:
            raise ValueError
    except ValueError:
        return None, "invalid", text
    return parsed, "value", parsed.isoformat()


def truthy_marker(value):
    return normalize_text(value).lower() not in FALSE_VALUES


def evidence_type(value):
    text = normalize_text(value)
    if "وکالت" in text:
        return OwnershipClaim.PrimaryEvidenceType.POWER_OF_ATTORNEY
    if "بنچاق" in text:
        return OwnershipClaim.PrimaryEvidenceType.NOTARIAL_TRANSFER_DEED
    if "سند" in text and ("ثبت" in text or "مالکیت" in text):
        return OwnershipClaim.PrimaryEvidenceType.REGISTERED_OWNERSHIP_DEED
    if "کارت" in text:
        return OwnershipClaim.PrimaryEvidenceType.UNION_CARD
    if text:
        return OwnershipClaim.PrimaryEvidenceType.UNKNOWN
    return OwnershipClaim.PrimaryEvidenceType.UNKNOWN


def slug_source_key(value):
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", normalize_identifier(value).upper()).strip("-")
    return cleaned[:40] or "WORKBOOK"


class ExcelClaimImporter:
    def __init__(
        self,
        source_path,
        *,
        sheet_name=None,
        source_key=None,
        claim_prefix=None,
        allow_unknown_accounts=False,
        allow_demo_data=False,
        default_account_id=None,
        union_account_id=None,
        development_account_id=None,
    ):
        self.source_path = Path(source_path).resolve()
        self.requested_sheet_name = sheet_name
        self.source_key = slug_source_key(source_key or self.source_path.stem)
        self.claim_prefix = slug_source_key(claim_prefix or f"IMPORT-{self.source_key}")
        self.allow_unknown_accounts = allow_unknown_accounts
        self.allow_demo_data = allow_demo_data
        self.account_ids = {
            "default": default_account_id,
            "union": union_account_id,
            "development": development_account_id,
        }

    def preview(self):
        from openpyxl import load_workbook

        global_issues = []
        if not self.source_path.is_file():
            raise FileNotFoundError(self.source_path)
        fingerprint = hashlib.sha256(self.source_path.read_bytes()).hexdigest()
        workbook = load_workbook(self.source_path, read_only=True, data_only=True)
        if self.requested_sheet_name:
            if self.requested_sheet_name not in workbook.sheetnames:
                raise ValueError(f"Worksheet '{self.requested_sheet_name}' does not exist.")
            worksheet = workbook[self.requested_sheet_name]
        else:
            worksheet = workbook[workbook.sheetnames[0]]
        resolved_sheet_name = worksheet.title

        rows = worksheet.iter_rows(values_only=True)
        try:
            headers = next(rows)
        except StopIteration:
            raise ValueError("The workbook is empty.")
        column_indexes, mapping, header_issues = self._resolve_columns(headers)
        global_issues.extend(header_issues)
        account_map = self._resolve_accounts(global_issues)
        allocation_reference_map = {
            normalize_text(reference.code).casefold(): reference
            for reference in LandAllocationReference.objects.all()
        }

        demo_claim_count = OwnershipClaim.objects.filter(region__name="DEMO").count()
        if demo_claim_count and not self.allow_demo_data:
            global_issues.append(
                ImportIssue(
                    severity="blocking",
                    code="demo_data_present",
                    message=(
                        f"{demo_claim_count} fabricated claim records are present. Clear them first or use "
                        "--allow-demo-data explicitly for a non-production test."
                    ),
                    destination="OwnershipClaim",
                )
            )

        plans = []
        seen_memberships = {}
        seen_names = {}
        seen_claim_identities = {}
        for excel_row, values in enumerate(rows, start=2):
            if not any(value not in (None, "") for value in values):
                continue
            plan = self._build_row_plan(
                excel_row,
                values,
                column_indexes,
                account_map,
                allocation_reference_map,
            )
            try:
                identity = split_claim_number(plan.claim_file_number)
                if identity in seen_claim_identities:
                    plan.issues.append(self._issue("blocking", "duplicate_claim_number", "Claim number and region already appear in this workbook.", plan, "claim_file_number", plan.claim_file_number, "", "OwnershipClaim"))
                else:
                    seen_claim_identities[identity] = excel_row
            except ValueError:
                pass
            if plan.membership_number:
                if plan.membership_number in seen_memberships:
                    plan.issues.append(
                        self._issue(
                            "blocking",
                            "duplicate_source_member",
                            f"Membership number already appeared on Excel row {seen_memberships[plan.membership_number]}.",
                            plan,
                            "membership_number",
                            plan.membership_number,
                            plan.membership_number,
                            "Member.membership_number",
                        )
                    )
                else:
                    seen_memberships[plan.membership_number] = excel_row
            name_key = (normalize_text(plan.first_name).casefold(), normalize_text(plan.last_name).casefold())
            if all(name_key):
                previous_name = seen_names.get(name_key)
                if previous_name and previous_name[0] != plan.membership_number:
                    severity = "warning" if self.allow_demo_data else "blocking"
                    code = "source_name_collision_allowed" if self.allow_demo_data else "duplicate_source_name"
                    plan.issues.append(
                        self._issue(
                            severity,
                            code,
                            f"The same normalized name uses another membership number on Excel row {previous_name[1]}; the identities remain separate.",
                            plan,
                            "member_name",
                            f"{plan.first_name} {plan.last_name}",
                            f"{plan.first_name} {plan.last_name}",
                            "Member",
                        )
                    )
                else:
                    seen_names[name_key] = (plan.membership_number, excel_row)
            plans.append(plan)

        workbook.close()
        preview = ImportPreview(
            source_path=str(self.source_path),
            source_fingerprint=fingerprint,
            source_key=self.source_key,
            sheet_name=resolved_sheet_name,
            claim_prefix=self.claim_prefix,
            rows=plans,
            global_issues=global_issues,
            column_mapping=mapping,
            options={
                "allow_unknown_accounts": self.allow_unknown_accounts,
                "allow_demo_data": self.allow_demo_data,
                **self.account_ids,
            },
        )
        preview.reconciliation = self._predicted_reconciliation(preview)
        return preview

    def _resolve_columns(self, headers):
        normalized_headers = [normalize_header(header) for header in headers]
        indexes = {}
        mapping = []
        issues = []
        used_indexes = set()
        for spec in COLUMN_SPECS:
            candidates = {normalize_header(spec.header), *(normalize_header(alias) for alias in spec.aliases)}
            matching = [
                index for index, header in enumerate(normalized_headers) if header in candidates and index not in used_indexes
            ]
            if matching:
                index = matching[0]
                indexes[spec.key] = index
                used_indexes.add(index)
                actual_header = headers[index]
            else:
                actual_header = ""
                if spec.required:
                    issues.append(
                        ImportIssue(
                            severity="blocking",
                            code="missing_required_column",
                            message=f"Required Excel column '{spec.header}' was not found.",
                            field=spec.key,
                            destination=spec.destination,
                        )
                    )
            mapping.append(
                {
                    "source_header": spec.header,
                    "actual_header": json_value(actual_header),
                    "canonical_key": spec.key,
                    "destination": spec.destination,
                    "policy": spec.policy,
                    "required": spec.required,
                }
            )

        for position, ordinal in enumerate(PAYMENT_ORDINALS, start=1):
            date_header = normalize_header(f"{ordinal} تاریخ واریز")
            amount_header = normalize_header(f"مبلغ {ordinal} واریزی به حساب تعاونی")
            date_indexes = [index for index, value in enumerate(normalized_headers) if value == date_header]
            amount_indexes = [index for index, value in enumerate(normalized_headers) if value == amount_header]
            date_key = f"payment_{position}_date"
            amount_key = f"payment_{position}_amount"
            if date_indexes:
                indexes[date_key] = date_indexes[0]
            if amount_indexes:
                indexes[amount_key] = amount_indexes[0]
            mapping.extend(
                [
                    {
                        "source_header": f"{ordinal} تاریخ واریز",
                        "actual_header": headers[date_indexes[0]] if date_indexes else "",
                        "canonical_key": date_key,
                        "destination": "Payment.paid_at",
                        "policy": "Jalali/Gregorian date; blank or zero remains unknown.",
                        "required": position == 1,
                    },
                    {
                        "source_header": f"مبلغ {ordinal} واریزی به حساب تعاونی",
                        "actual_header": headers[amount_indexes[0]] if amount_indexes else "",
                        "canonical_key": amount_key,
                        "destination": "Payment.amount",
                        "policy": "Positive Rial values become repeatable Payment records; zero means no payment.",
                        "required": position == 1,
                    },
                ]
            )
            if position == 1 and (not date_indexes or not amount_indexes):
                issues.append(
                    ImportIssue(
                        severity="blocking",
                        code="missing_payment_columns",
                        message="The first payment date/amount column pair is required.",
                        field=f"payment_{position}",
                        destination="Payment",
                    )
                )
        return indexes, mapping, issues

    def _resolve_accounts(self, issues):
        resolved = {}
        for key, account_id in self.account_ids.items():
            if account_id is None:
                resolved[key] = None
                continue
            account = Account.objects.filter(pk=account_id).first()
            if not account:
                issues.append(
                    ImportIssue(
                        severity="blocking",
                        code="unknown_account_option",
                        message=f"Configured {key} account id {account_id} does not exist.",
                        field=f"{key}_account_id",
                        source_value=str(account_id),
                        destination="Payment.destination_account",
                    )
                )
                resolved[key] = None
            else:
                resolved[key] = account
        return resolved

    @staticmethod
    def _cell(values, indexes, key):
        index = indexes.get(key)
        return values[index] if index is not None and index < len(values) else None

    def _build_row_plan(self, excel_row, values, indexes, account_map, allocation_reference_map):
        source_sequence = normalize_identifier(self._cell(values, indexes, "source_sequence"))
        membership_number = normalize_identifier(self._cell(values, indexes, "membership_number"))
        first_name = normalize_text(self._cell(values, indexes, "first_name"))
        last_name = normalize_text(self._cell(values, indexes, "last_name"))
        # claim_file_number = f"{self.claim_prefix}-{membership_number}"[:100] if membership_number else ""
        claim_file_number = membership_number if membership_number else ""
        plan = RowPlan(
            excel_row=excel_row,
            source_sequence=source_sequence,
            membership_number=membership_number,
            first_name=first_name,
            last_name=last_name,
            claim_file_number=claim_file_number,
            member_id=None,
            claim_id=None,
            action="create",
            is_primary_member="عضو اصلی" in normalize_text(self._cell(values, indexes, "primary_member_marker")),
            is_ministry_list_member="وزارت تعاون" in normalize_text(self._cell(values, indexes, "ministry_marker")),
            land_allocation_reference_id=None,
            land_allocation_reference_code="",
            primary_evidence_type=evidence_type(self._cell(values, indexes, "primary_evidence")),
            allocated_area_sqm=None,
            expected_total_price=None,
            declared_total_paid=None,
            notes="",
        )

        evidence_source = normalize_text(self._cell(values, indexes, "primary_evidence"))
        if evidence_source and plan.primary_evidence_type == OwnershipClaim.PrimaryEvidenceType.UNKNOWN:
            plan.issues.append(
                self._issue(
                    "warning",
                    "unknown_evidence_type",
                    "Primary evidence wording is not in the approved vocabulary and was mapped to unknown.",
                    plan,
                    "primary_evidence",
                    evidence_source,
                    OwnershipClaim.PrimaryEvidenceType.UNKNOWN,
                    "OwnershipClaim.primary_evidence_type",
                )
            )

        if source_sequence and source_sequence != str(excel_row - 1):
            plan.issues.append(
                self._issue("warning", "source_sequence_mismatch", "Source sequence differs from physical row order.", plan, "source_sequence", source_sequence, str(excel_row - 1), "Import report")
            )
        for field_name, value in (
            ("membership_number", membership_number),
            ("first_name", first_name),
            ("last_name", last_name),
        ):
            if not value:
                plan.issues.append(
                    self._issue("blocking", "missing_required_value", f"Required value '{field_name}' is blank.", plan, field_name, "", "", f"Member.{field_name}")
                )
        plan.issues.append(
            self._issue(
                "warning",
                "national_id_unavailable",
                "The workbook has no national ID column; matching falls back to the unique membership number and never to name alone.",
                plan,
                "national_id",
                "",
                "",
                "Member.national_id",
            )
        )

        allocation_code = normalize_text(self._cell(values, indexes, "allocation_reference"))
        plan.land_allocation_reference_code = allocation_code
        if allocation_code:
            reference = allocation_reference_map.get(allocation_code.casefold())
            if reference:
                plan.land_allocation_reference_id = reference.pk
            else:
                plan.issues.append(
                    self._issue("blocking", "unknown_allocation_reference", "Allocation reference does not match an existing approved value.", plan, "allocation_reference", json_value(self._cell(values, indexes, "allocation_reference")), allocation_code, "OwnershipClaim.land_allocation_reference")
                )
        else:
            plan.issues.append(
                self._issue("warning", "blank_allocation_reference", "Allocation reference is blank; the claim would have no allocation reference.", plan, "allocation_reference", "", "", "OwnershipClaim.land_allocation_reference")
            )

        area, area_state = parse_decimal(self._cell(values, indexes, "allocated_area"))
        if area_state == "invalid" or (area is not None and area != area.to_integral_value()):
            plan.issues.append(
                self._issue("blocking", "invalid_land_area", "Land area must be a whole numeric square-metre value.", plan, "allocated_area", json_value(self._cell(values, indexes, "allocated_area")), json_value(area), "OwnershipClaim.allocated_area_sqm")
            )
        elif area is not None:
            if area < 0:
                plan.issues.append(self._issue("blocking", "negative_land_area", "Land area cannot be negative.", plan, "allocated_area", json_value(area), json_value(area), "OwnershipClaim.allocated_area_sqm"))
            else:
                plan.allocated_area_sqm = area.quantize(Decimal("1"))

        plan.payments = self._payment_plans(plan, values, indexes, account_map)
        self._validate_money_units(plan, values, indexes)
        declared_total, declared_state = parse_decimal(self._cell(values, indexes, "declared_total_paid"))
        if declared_state == "invalid":
            plan.issues.append(self._issue("blocking", "invalid_declared_total", "Declared payment total is not numeric.", plan, "declared_total_paid", json_value(self._cell(values, indexes, "declared_total_paid")), "", "Reconciliation"))
        elif declared_total is not None:
            plan.declared_total_paid = declared_total
            if declared_total != plan.payment_total:
                plan.issues.append(
                    self._issue("blocking", "payment_total_mismatch", "Declared total does not equal the sum of the eight payment columns.", plan, "declared_total_paid", json_value(declared_total), json_value(plan.payment_total), "Payment aggregate")
                )

        balance, balance_state = parse_decimal(self._cell(values, indexes, "balance"))
        if balance_state == "invalid":
            plan.issues.append(self._issue("blocking", "invalid_balance", "Payment difference is not numeric.", plan, "balance", json_value(self._cell(values, indexes, "balance")), "", "OwnershipClaim.expected_total_price"))
        elif balance is not None and plan.declared_total_paid is not None:
            expected = plan.declared_total_paid + balance
            if expected < 0:
                plan.issues.append(self._issue("blocking", "negative_expected_price", "Derived expected price cannot be negative.", plan, "balance", json_value(balance), json_value(expected), "OwnershipClaim.expected_total_price"))
            else:
                plan.expected_total_price = expected
                plan.issues.append(self._issue("warning", "derived_expected_price", "Expected total price is derived from declared payments plus the workbook difference column; confirm this interpretation with the employer.", plan, "balance", json_value(balance), json_value(expected), "OwnershipClaim.expected_total_price"))

        plan.notes = self._legacy_notes(plan, values, indexes)
        self._validate_partial_documents(plan, values, indexes)
        self._resolve_identity(plan)
        return plan

    def _payment_plans(self, plan, values, indexes, account_map):
        payments = []
        union_source = self._cell(values, indexes, "paid_to_union")
        development_source = self._cell(values, indexes, "paid_to_development")
        union_total, union_state = parse_decimal(union_source)
        development_total, development_state = parse_decimal(development_source)
        for key, source, state in (
            ("paid_to_union", union_source, union_state),
            ("paid_to_development", development_source, development_state),
        ):
            if state == "invalid":
                plan.issues.append(
                    self._issue(
                        "blocking",
                        "invalid_account_total",
                        "The payment-account classification total is not numeric.",
                        plan,
                        key,
                        json_value(source),
                        "",
                        "Payment.destination_account reconciliation",
                    )
                )
        destination = account_map.get("default")
        category = "default"
        if destination is None:
            if union_total and not development_total:
                destination = account_map.get("union")
                category = "union"
            elif development_total and not union_total:
                destination = account_map.get("development")
                category = "development"
            else:
                category = "unknown"

        for position in range(1, 9):
            amount_source = self._cell(values, indexes, f"payment_{position}_amount")
            date_source = self._cell(values, indexes, f"payment_{position}_date")
            amount, amount_state = parse_decimal(amount_source)
            paid_at, date_state, normalized_date = parse_jalali_or_gregorian_date(date_source)
            if amount_state == "invalid" or (amount is not None and amount != amount.to_integral_value()):
                plan.issues.append(self._issue("blocking", "invalid_payment_amount", f"Payment {position} amount must be a whole Rial value.", plan, f"payment_{position}_amount", json_value(amount_source), json_value(amount), "Payment.amount"))
                continue
            if amount is not None and amount < 0:
                plan.issues.append(self._issue("blocking", "negative_payment_amount", f"Payment {position} amount cannot be negative.", plan, f"payment_{position}_amount", json_value(amount), json_value(amount), "Payment.amount"))
                continue
            if date_state == "invalid":
                plan.issues.append(self._issue("blocking", "invalid_payment_date", f"Payment {position} date is not a supported Jalali or Gregorian date.", plan, f"payment_{position}_date", json_value(date_source), normalized_date, "Payment.paid_at"))
            if amount in (None, Decimal("0")):
                if date_state == "value":
                    plan.issues.append(self._issue("warning", "date_without_payment", f"Payment {position} has a date but no positive amount, so no Payment record will be created.", plan, f"payment_{position}_date", json_value(date_source), normalized_date, "Payment"))
                continue
            if date_state in {"blank", "zero"}:
                plan.issues.append(self._issue("warning", "payment_date_unknown", f"Payment {position} has an amount but no usable date; paid_at will remain blank.", plan, f"payment_{position}_date", json_value(date_source), "", "Payment.paid_at"))
            if destination is None:
                severity = "warning" if self.allow_unknown_accounts else "blocking"
                plan.issues.append(self._issue(severity, "unknown_payment_account", f"Payment destination is {category}; provide an explicit account option or use --allow-unknown-accounts.", plan, f"payment_{position}_amount", json_value(amount_source), json_value(amount), "Payment.destination_account"))
            payments.append(PaymentPlan(position=position, paid_at=paid_at, amount=amount.quantize(Decimal("1")), destination_account_id=destination.pk if destination else None))

        classified_total = (union_total or Decimal("0")) + (development_total or Decimal("0"))
        if classified_total and classified_total != sum((payment.amount for payment in payments), Decimal("0")):
            plan.issues.append(self._issue("blocking", "account_total_mismatch", "Union/development destination totals do not equal the installment sum.", plan, "payment_accounts", json_value(classified_total), json_value(sum((payment.amount for payment in payments), Decimal("0"))), "Payment.destination_account reconciliation"))
        return payments

    def _validate_money_units(self, plan, values, indexes):
        for amount_key, unit_key in (
            ("card_paid_amount", "card_paid_unit"),
            ("extra_collected", "extra_collected_unit"),
        ):
            amount, amount_state = parse_decimal(self._cell(values, indexes, amount_key))
            unit = normalize_text(self._cell(values, indexes, unit_key))
            if amount_state == "value" and unit and "ریال" not in unit:
                plan.issues.append(
                    self._issue(
                        "warning",
                        "unexpected_money_unit",
                        "The workbook unit is not Rial; the amount will still be interpreted as Rial by project policy.",
                        plan,
                        unit_key,
                        unit,
                        "ریال",
                        "Import validation",
                    )
                )

    def _legacy_notes(self, plan, values, indexes):
        notes = []
        text_fields = (
            ("pieces", "قطعات"),
            ("ownership_text", "وضعیت درج‌شده در فایل اکسل"),
            ("membership_text", "عضویت درج‌شده"),
        )
        for key, label in text_fields:
            value = normalize_text(self._cell(values, indexes, key))
            if value and value not in FALSE_VALUES:
                notes.append(f"{label}: {value}")

        money_fields = (
            ("card_paid_amount", "مبلغ واریزی کارت"),
            ("extra_collected", "اضافه دریافتی درج‌شده"),
            ("fictional_amount", "مبلغ صوری درج‌شده"),
            ("paid_to_union", "جمع در وجه تعاونی"),
            ("paid_to_development", "جمع در وجه شرکت عمران"),
        )
        for key, label in money_fields:
            value, state = parse_decimal(self._cell(values, indexes, key))
            if state == "value":
                notes.append(f"{label}: {value:.0f} ریال")
            elif state == "invalid":
                source_value = normalize_text(self._cell(values, indexes, key))
                notes.append(f"{label} (متن اصلی): {source_value}")
                plan.issues.append(
                    self._issue(
                        "warning",
                        "legacy_amount_not_numeric",
                        "A legacy investigation amount is not numeric; its original text is preserved in notes.",
                        plan,
                        key,
                        source_value,
                        source_value,
                        "OwnershipClaim.notes",
                    )
                )

        last_person = " ".join(
            value for value in (
                normalize_text(self._cell(values, indexes, "last_person_first_name")),
                normalize_text(self._cell(values, indexes, "last_person_last_name")),
            ) if value
        )
        if last_person:
            notes.append(f"نام نفر آخر: {last_person}")
        return "\n".join(notes)

    def _validate_partial_documents(self, plan, values, indexes):
        poa_number = normalize_identifier(self._cell(values, indexes, "poa_number"))
        poa_date, poa_date_state, normalized_date = parse_jalali_or_gregorian_date(self._cell(values, indexes, "poa_date"))
        if poa_date_state == "invalid":
            plan.issues.append(self._issue("warning", "invalid_partial_poa_date", "POA date is invalid, but no POA object is created from this incomplete source.", plan, "poa_date", json_value(self._cell(values, indexes, "poa_date")), normalized_date, "OwnershipClaim.notes/import report"))
        if poa_number or poa_date:
            details = []
            if poa_number:
                details.append(f"شماره {poa_number}")
            if poa_date:
                jy, jm, jd = gregorian_to_jalali(poa_date.year, poa_date.month, poa_date.day)
                details.append(f"تاریخ {jy:04d}/{jm:02d}/{jd:02d}")
            suffix = "، ".join(details)
            plan.notes = "\n".join(value for value in (plan.notes, f"وکالتنامه ناقص در اکسل: {suffix}") if value)
            plan.issues.append(self._issue("warning", "partial_poa_not_created", "POA number/date exist, but required principal and attorney details are absent; no PowerOfAttorney record will be fabricated.", plan, "power_of_attorney", suffix, suffix, "OwnershipClaim.notes/import report"))

        card_amount, card_state = parse_decimal(self._cell(values, indexes, "card_paid_amount"))
        if card_state == "value":
            plan.issues.append(self._issue("warning", "partial_union_card_not_created", "A card-related amount exists without a card number or holder details; no UnionCard record will be fabricated.", plan, "card_paid_amount", json_value(card_amount), json_value(card_amount), "OwnershipClaim.notes/import report"))

        if normalize_text(self._cell(values, indexes, "ownership_text")):
            plan.issues.append(self._issue("warning", "legacy_ownership_label_preserved", "Workbook ownership wording is preserved in notes; claim status remains needs-review pending legal assessment.", plan, "ownership_text", normalize_text(self._cell(values, indexes, "ownership_text")), OwnershipClaimStatus.UNCONFIRMED, "OwnershipClaim.status/notes"))

    def _resolve_identity(self, plan):
        if not plan.membership_number or not plan.first_name or not plan.last_name:
            return
        member = Member.objects.filter(membership_number=plan.membership_number).first()
        if member:
            plan.member_id = member.pk
            if normalize_text(member.first_name).casefold() != plan.first_name.casefold() or normalize_text(member.last_name).casefold() != plan.last_name.casefold():
                plan.issues.append(self._issue("blocking", "member_identity_conflict", "Membership number exists with a different normalized name; the importer will not overwrite it.", plan, "member", f"{plan.first_name} {plan.last_name}", str(member), "Member"))
        else:
            name_matches = Member.objects.filter(first_name__iexact=plan.first_name, last_name__iexact=plan.last_name)
            demo_name_matches = name_matches.filter(membership_number__startswith="DEMO-M-")
            protected_name_matches = name_matches.exclude(membership_number__startswith="DEMO-M-")
            if protected_name_matches.exists():
                plan.issues.append(self._issue("blocking", "ambiguous_name_match", "A member with this name exists under another membership number; name-only merging is prohibited.", plan, "member", f"{plan.first_name} {plan.last_name}", ", ".join(protected_name_matches.values_list("membership_number", flat=True)[:5]), "Member"))
            elif self.allow_demo_data and demo_name_matches.exists():
                plan.issues.append(
                    self._issue(
                        "warning",
                        "demo_name_collision_ignored",
                        "The same name exists only in fabricated demo members; presentation mode keeps both identities separate.",
                        plan,
                        "member",
                        f"{plan.first_name} {plan.last_name}",
                        ", ".join(demo_name_matches.values_list("membership_number", flat=True)[:5]),
                        "Member",
                    )
                )
            elif demo_name_matches.exists():
                plan.issues.append(self._issue("blocking", "ambiguous_name_match", "A fabricated member has this name under another membership number; enable demo-data mode only for a presentation import.", plan, "member", f"{plan.first_name} {plan.last_name}", ", ".join(demo_name_matches.values_list("membership_number", flat=True)[:5]), "Member"))

        try:
            number, region_name = split_claim_number(plan.claim_file_number)
        except ValueError as exc:
            plan.issues.append(self._issue("blocking", "invalid_claim_number", str(exc), plan, "claim_file_number", plan.claim_file_number, "", "OwnershipClaim"))
            return
        identity = {"file_number": number, "region__name": region_name} if region_name else {"file_number": number, "region__isnull": True}
        existing_claim = OwnershipClaim.objects.filter(**identity).first()
        if existing_claim:
            plan.claim_id = existing_claim.pk
            if plan.member_id and not existing_claim.members.filter(pk=plan.member_id).exists():
                plan.issues.append(self._issue("blocking", "claim_identity_conflict", "Derived claim number already belongs to another member.", plan, "claim_file_number", plan.claim_file_number, existing_claim.members_full_name, "OwnershipClaim.members"))
                return
            differences = self._claim_differences(existing_claim, plan)
            if differences:
                plan.issues.append(self._issue("blocking", "existing_claim_conflict", "Existing derived claim differs from the workbook: " + "; ".join(differences), plan, "claim", plan.claim_file_number, plan.claim_file_number, "OwnershipClaim"))
            else:
                plan.action = "skip"
                plan.issues.append(self._issue("warning", "existing_claim_skipped", "The same derived claim and payment total already exist; the entire row will be skipped for repeatability.", plan, "claim", plan.claim_file_number, plan.claim_file_number, "OwnershipClaim"))
            return

        if member:
            suspected = member.ownership_claims.filter(
                land_allocation_reference_id=plan.land_allocation_reference_id,
                allocated_area_sqm=plan.allocated_area_sqm,
            ).prefetch_related("payments")
            suspected = suspected.filter(region__name=region_name) if region_name else suspected.filter(region__isnull=True)
            if suspected.exists():
                equivalent_claim = next(
                    (claim for claim in suspected if not self._claim_differences(claim, plan)),
                    None,
                )
                if equivalent_claim:
                    proposed_file_number = plan.claim_file_number
                    plan.claim_id = equivalent_claim.pk
                    plan.claim_file_number = str(equivalent_claim)
                    plan.action = "skip"
                    plan.issues.append(
                        self._issue(
                            "warning",
                            "equivalent_claim_skipped",
                            "An equivalent imported claim already exists under another source filename; this row will be skipped.",
                            plan,
                            "claim_file_number",
                            proposed_file_number,
                            equivalent_claim.file_number,
                            "OwnershipClaim",
                        )
                    )
                else:
                    plan.issues.append(self._issue("blocking", "suspected_duplicate_claim", "Member already has another claim with the same allocation reference and area, but its core values or payments differ.", plan, "claim", plan.claim_file_number, ", ".join(str(claim) for claim in suspected[:5]), "OwnershipClaim"))

    @staticmethod
    def _claim_differences(existing_claim, plan):
        differences = []
        comparisons = (
            ("land_allocation_reference", existing_claim.land_allocation_reference_id, plan.land_allocation_reference_id),
            ("allocated_area_sqm", existing_claim.allocated_area_sqm, plan.allocated_area_sqm),
            ("primary_evidence_type", existing_claim.primary_evidence_type, plan.primary_evidence_type),
            ("expected_total_price", existing_claim.expected_total_price, plan.expected_total_price),
        )
        for field_name, current, proposed in comparisons:
            if current != proposed:
                differences.append(f"{field_name}: {current} != {proposed}")
        current_total = existing_claim.payments.aggregate(total=Sum("amount"))["total"] or Decimal("0")
        if current_total != plan.payment_total:
            differences.append(f"payment_total: {current_total} != {plan.payment_total}")
        current_payment_count = existing_claim.payments.count()
        if current_payment_count != len(plan.payments):
            differences.append(f"payment_count: {current_payment_count} != {len(plan.payments)}")
        return differences

    @staticmethod
    def _issue(severity, code, message, plan, field_name, source_value, normalized_value, destination):
        return ImportIssue(
            severity=severity,
            code=code,
            message=message,
            excel_row=plan.excel_row,
            source_sequence=plan.source_sequence,
            field=field_name,
            source_value=json_value(source_value),
            normalized_value=json_value(normalized_value),
            destination=destination,
        )

    def _predicted_reconciliation(self, preview):
        allocation_groups = {}
        for row in preview.valid_rows:
            key = row.land_allocation_reference_code or "(blank)"
            group = allocation_groups.setdefault(key, {"rows": 0, "area": Decimal("0"), "payments": Decimal("0")})
            group["rows"] += 1
            group["area"] += row.allocated_area_sqm or Decimal("0")
            group["payments"] += row.payment_total
        return {
            "mode": "predicted",
            "source_payment_total": sum((row.payment_total for row in preview.valid_rows), Decimal("0")),
            "source_declared_total": sum((row.declared_total_paid or Decimal("0") for row in preview.valid_rows), Decimal("0")),
            "allocation_groups": allocation_groups,
        }

    @transaction.atomic
    def commit(self, preview):
        if preview.blocking_count:
            raise ValueError(f"Import has {preview.blocking_count} blocking issue(s); no data was written.")
        created_members = 0
        reused_members = 0
        created_claims = 0
        skipped_claims = 0
        created_payments = 0
        imported_claim_ids = []

        for row in preview.valid_rows:
            if row.action == "skip":
                skipped_claims += 1
                imported_claim_ids.append(row.claim_id)
                continue
            if row.member_id:
                member = Member.objects.select_for_update().get(pk=row.member_id)
                reused_members += 1
            else:
                member = Member.objects.create(
                    membership_number=row.membership_number,
                    first_name=row.first_name,
                    last_name=row.last_name,
                )
                created_members += 1

            number, region_name = split_claim_number(row.claim_file_number)
            region = Region.objects.get_or_create(name=region_name)[0] if region_name else None
            claim = OwnershipClaim.objects.create(
                file_number=number,
                region=region,
                land_allocation_reference_id=row.land_allocation_reference_id,
                primary_evidence_type=row.primary_evidence_type,
                allocated_area_sqm=row.allocated_area_sqm,
                is_primary_member=row.is_primary_member,
                is_ministry_list_member=row.is_ministry_list_member,
                status=OwnershipClaimStatus.UNCONFIRMED,
                expected_total_price=row.expected_total_price,
                notes=row.notes,
            )
            ClaimMembership.objects.create(claim=claim, member=member, share=Decimal("1"))
            created_claims += 1
            imported_claim_ids.append(claim.pk)
            Payment.objects.bulk_create(
                [
                    Payment(
                        claim=claim,
                        paid_at=payment.paid_at,
                        amount=payment.amount,
                        destination_account_id=payment.destination_account_id,
                    )
                    for payment in row.payments
                ]
            )
            created_payments += len(row.payments)

        imported_claims = OwnershipClaim.objects.filter(pk__in=imported_claim_ids)
        database_payment_total = Payment.objects.filter(claim__in=imported_claims).aggregate(total=Sum("amount"))["total"] or Decimal("0")
        source_payment_total = sum((row.payment_total for row in preview.valid_rows), Decimal("0"))
        preview.reconciliation = {
            **self._predicted_reconciliation(preview),
            "mode": "committed",
            "created_members": created_members,
            "reused_members": reused_members,
            "created_claims": created_claims,
            "skipped_claims": skipped_claims,
            "created_payments": created_payments,
            "database_claim_count": imported_claims.count(),
            "database_payment_count": Payment.objects.filter(claim__in=imported_claims).count(),
            "database_payment_total": database_payment_total,
            "payment_total_matches": database_payment_total == source_payment_total,
            "representative_claims": list(
                imported_claims.order_by("file_number").values_list("file_number", flat=True)[:5]
            ),
        }
        if not preview.reconciliation["payment_total_matches"]:
            raise ValueError("Post-import payment reconciliation failed; the transaction was rolled back.")
        return preview.reconciliation


def backup_sqlite_database(output_dir):
    connection = connections["default"]
    if connection.vendor != "sqlite":
        raise RuntimeError("Automatic import backup currently supports only the configured local SQLite database.")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
    destination = output_dir / f"db_before_excel_import_{timestamp}.sqlite3"
    connection.ensure_connection()
    target = sqlite3.connect(destination)
    try:
        connection.connection.backup(target)
    finally:
        target.close()
    return destination


def preview_as_dict(preview):
    def payment_dict(payment):
        return {**asdict(payment), "paid_at": json_value(payment.paid_at), "amount": json_value(payment.amount)}

    rows = []
    for row in preview.rows:
        data = asdict(row)
        data["allocated_area_sqm"] = json_value(row.allocated_area_sqm)
        data["expected_total_price"] = json_value(row.expected_total_price)
        data["declared_total_paid"] = json_value(row.declared_total_paid)
        data["payment_total"] = json_value(row.payment_total)
        data["payments"] = [payment_dict(payment) for payment in row.payments]
        rows.append(data)
    return {
        "source_path": preview.source_path,
        "source_fingerprint": preview.source_fingerprint,
        "source_key": preview.source_key,
        "sheet_name": preview.sheet_name,
        "claim_prefix": preview.claim_prefix,
        "options": preview.options,
        "summary": {key: json_value(value) for key, value in preview.summary().items()},
        "column_mapping": preview.column_mapping,
        "global_issues": [asdict(issue) for issue in preview.global_issues],
        "rows": rows,
        "reconciliation": json.loads(json.dumps(preview.reconciliation, default=json_value)),
    }


def write_import_reports(preview, output_dir, timestamp=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = timestamp or timezone.localtime().strftime("%Y%m%d_%H%M%S")
    stem = f"excel_import_{preview.source_key.lower()}_{timestamp}"
    json_path = output_dir / f"{stem}.json"
    csv_path = output_dir / f"{stem}_issues.csv"
    markdown_path = output_dir / f"{stem}.md"
    payload = preview_as_dict(preview)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        fieldnames = (
            "excel_row",
            "source_sequence",
            "membership_number",
            "claim_file_number",
            "action",
            "severity",
            "code",
            "field",
            "source_value",
            "normalized_value",
            "destination",
            "message",
        )
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        row_lookup = {row.excel_row: row for row in preview.rows}
        for issue in preview.issues:
            row = row_lookup.get(issue.excel_row)
            writer.writerow(
                {
                    "excel_row": issue.excel_row or "",
                    "source_sequence": issue.source_sequence,
                    "membership_number": row.membership_number if row else "",
                    "claim_file_number": row.claim_file_number if row else "",
                    "action": row.action if row else "",
                    "severity": issue.severity,
                    "code": issue.code,
                    "field": issue.field,
                    "source_value": issue.source_value,
                    "normalized_value": issue.normalized_value,
                    "destination": issue.destination,
                    "message": issue.message,
                }
            )

    summary = preview.summary()
    lines = [
        f"# Excel Import Report - {preview.source_key}",
        "",
        f"- Source: `{preview.source_path}`",
        f"- SHA-256: `{preview.source_fingerprint}`",
        f"- Worksheet: `{preview.sheet_name}`",
        f"- Claim prefix: `{preview.claim_prefix}`",
        f"- Source rows: {summary['source_rows']}",
        f"- Valid rows: {summary['valid_rows']}",
        f"- Blocked rows: {summary['blocked_rows']}",
        f"- Blocking issues: {summary['blocking_issues']}",
        f"- Warnings: {summary['warnings']}",
        f"- Planned creates: {summary['planned_creates']}",
        f"- Planned skips: {summary['planned_skips']}",
        f"- Planned payments: {summary['planned_payments']}",
        f"- Planned payment total: {summary['planned_payment_total']} Rial",
        "",
        "## Row Summary",
        "",
        "| Excel row | Source row | Member ID | Claim file | Action | Blocking | Warnings | Payment count | Payment total |",
        "|---:|---:|---|---|---|---:|---:|---:|---:|",
    ]
    for row in preview.rows:
        lines.append(
            f"| {row.excel_row} | {row.source_sequence} | {row.membership_number} | {row.claim_file_number} | {row.action} | {row.blocking_count} | {sum(issue.severity == 'warning' for issue in row.issues)} | {len(row.payments)} | {row.payment_total} |"
        )
    lines.extend(["", "## Issues", "", "| Severity | Excel row | Code | Field | Source | Normalized | Destination | Message |", "|---|---:|---|---|---|---|---|---|"])
    for issue in preview.issues:
        values = [
            issue.severity,
            issue.excel_row or "",
            issue.code,
            issue.field,
            issue.source_value,
            issue.normalized_value,
            issue.destination,
            issue.message,
        ]
        escaped = [str(value).replace("|", "\\|").replace("\n", " ") for value in values]
        lines.append("| " + " | ".join(escaped) + " |")
    lines.extend(["", "## Reconciliation", "", "```json", json.dumps(preview.reconciliation, ensure_ascii=False, indent=2, default=json_value), "```", ""])
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    return {"json": json_path, "csv": csv_path, "markdown": markdown_path}
