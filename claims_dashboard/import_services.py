import hashlib
import re
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile

from django.conf import settings
from django.core import signing
from openpyxl.utils.exceptions import InvalidFileException

from ownership_claims.importing import ExcelClaimImporter, write_import_reports
from ownership_claims.importing.excel_claims import backup_sqlite_database
from ownership_claims.models import OwnershipClaim


SIGNING_SALT = "claims-dashboard.excel-import.v1"
TOKEN_MAX_AGE = 24 * 60 * 60
STAGING_ROOT = settings.BASE_DIR / "import_staging"

ISSUE_MESSAGES = {
    "missing_required_column": "یکی از ستون‌های الزامی در فایل پیدا نشد.",
    "invalid_claim_number": "شماره عضویت باید شامل عدد و در صورت نیاز پسوند منطقه باشد.",
    "duplicate_claim_number": "ترکیب شماره عضویت و منطقه در فایل اکسل تکراری است.",
    "missing_payment_columns": "ستون تاریخ و مبلغ اولین واریز الزامی است.",
    "unknown_account_option": "حساب انتخاب‌شده در پایگاه داده وجود ندارد.",
    "demo_data_present": "داده‌های ساختگی داشبورد هنوز در سامانه وجود دارند.",
    "duplicate_source_member": "شماره عضویت در بیش از یک ردیف فایل تکرار شده است.",
    "duplicate_source_name": "یک نام یکسان با شماره‌های عضویت متفاوت در فایل دیده شد.",
    "source_name_collision_allowed": "این نام برای چند شماره عضویت آمده است؛ در حالت ارائه هویت‌ها جدا نگهداری می‌شوند.",
    "source_sequence_mismatch": "شماره ردیف فایل با ترتیب واقعی ردیف یکسان نیست.",
    "missing_required_value": "یک مقدار الزامی در این ردیف خالی است.",
    "national_id_unavailable": "فایل اکسل ستون کد ملی ندارد و تطبیق بر اساس شماره عضویت انجام می‌شود.",
    "unknown_evidence_type": "عبارت مستند اصلی عضویت شناخته نشد و به‌صورت نامشخص نگهداری می‌شود.",
    "unknown_allocation_reference": "منشاء تفویض وکالت با هیچ شناسه تأییدشده‌ای تطبیق ندارد.",
    "blank_allocation_reference": "منشاء تفویض وکالت این ردیف خالی است.",
    "invalid_land_area": "مساحت باید عدد صحیح بر حسب مترمربع باشد.",
    "negative_land_area": "مساحت نمی‌تواند منفی باشد.",
    "invalid_declared_total": "جمع واریزی اعلام‌شده عدد معتبر نیست.",
    "payment_total_mismatch": "جمع واریزی اعلام‌شده با مجموع اقساط برابر نیست.",
    "invalid_balance": "مقدار کسر یا مازاد واریز عدد معتبر نیست.",
    "negative_expected_price": "قیمت کل محاسبه‌شده نمی‌تواند منفی باشد.",
    "derived_expected_price": "قیمت کل از جمع واریزی و کسر یا مازاد محاسبه شده و نیازمند تأیید کارفرماست.",
    "invalid_account_total": "جمع مربوط به حساب مقصد عدد معتبر نیست.",
    "invalid_payment_amount": "مبلغ واریز باید عدد صحیح به ریال باشد.",
    "negative_payment_amount": "مبلغ واریز نمی‌تواند منفی باشد.",
    "invalid_payment_date": "تاریخ واریز شمسی یا میلادی معتبر نیست.",
    "date_without_payment": "برای این تاریخ مبلغ مثبتی وجود ندارد و واریز ساخته نمی‌شود.",
    "payment_date_unknown": "مبلغ واریز وجود دارد اما تاریخ قابل استفاده نیست.",
    "unknown_payment_account": "حساب مقصد این واریز مشخص نشده است.",
    "account_total_mismatch": "جمع مبالغ حساب‌های مقصد با مجموع اقساط برابر نیست.",
    "unexpected_money_unit": "واحد درج‌شده ریال نیست و نیازمند بررسی است.",
    "legacy_amount_not_numeric": "مقدار قدیمی عددی نیست و متن اصلی آن در یادداشت حفظ می‌شود.",
    "invalid_partial_poa_date": "تاریخ وکالتنامه ناقص معتبر نیست و فقط برای بررسی حفظ می‌شود.",
    "partial_poa_not_created": "اطلاعات وکالتنامه کامل نیست؛ رکورد وکالتنامه ساخته نمی‌شود.",
    "partial_union_card_not_created": "اطلاعات کارت کامل نیست؛ رکورد کارت تعاونی ساخته نمی‌شود.",
    "legacy_ownership_label_preserved": "عبارت قدیمی مالکیت فقط در یادداشت حفظ می‌شود و وضعیت حقوقی را تغییر نمی‌دهد.",
    "member_identity_conflict": "شماره عضویت موجود به نام دیگری تعلق دارد.",
    "ambiguous_name_match": "این نام با شماره عضویت دیگری در سامانه وجود دارد و ادغام خودکار مجاز نیست.",
    "demo_name_collision_ignored": "این نام فقط با یک شخص ساختگی تکرار شده است؛ دو هویت جدا نگهداری می‌شوند.",
    "claim_identity_conflict": "شماره عضویت تولیدشده به شخص دیگری تعلق دارد.",
    "existing_claim_conflict": "عضویت واردشده قبلی با مقادیر این فایل تفاوت دارد.",
    "existing_claim_skipped": "این ردیف قبلاً بدون تفاوت وارد شده و دوباره ساخته نمی‌شود.",
    "equivalent_claim_skipped": "همین عضویت قبلاً از نسخه دیگری از فایل وارد شده و دوباره ساخته نمی‌شود.",
    "suspected_duplicate_claim": "عضویت مشابهی برای همین شخص، منشاء تفویض وکالت و مساحت وجود دارد.",
}


class ImportWorkflowError(Exception):
    pass


class ImportCommitBlocked(ImportWorkflowError):
    def __init__(self, page_data):
        self.page_data = page_data
        super().__init__("ثبت نهایی به علت وجود خطاهای مسدودکننده انجام نشد.")


def _safe_stage_path(stage_id):
    if not re.fullmatch(r"[0-9a-f]{32}", stage_id or ""):
        raise ImportWorkflowError("شناسه فایل موقت معتبر نیست.")
    root = STAGING_ROOT.resolve()
    path = (root / stage_id).resolve()
    if path.parent != root:
        raise ImportWorkflowError("مسیر فایل موقت معتبر نیست.")
    return path


def stage_workbook(uploaded_file, options):
    stage_id = uuid4().hex
    stage_path = _safe_stage_path(stage_id)
    stage_path.mkdir(parents=True, exist_ok=False)
    workbook_path = stage_path / "source.xlsx"
    digest = hashlib.sha256()
    with workbook_path.open("wb") as destination:
        for chunk in uploaded_file.chunks():
            destination.write(chunk)
            digest.update(chunk)
    options = dict(options)
    if not options.get("source_key"):
        options["source_key"] = Path(uploaded_file.name).stem
    payload = {
        "stage_id": stage_id,
        "fingerprint": digest.hexdigest(),
        "original_name": Path(uploaded_file.name).name,
        "options": options,
    }
    return signing.dumps(payload, salt=SIGNING_SALT, compress=True)


def load_stage(token):
    try:
        payload = signing.loads(token, salt=SIGNING_SALT, max_age=TOKEN_MAX_AGE)
    except signing.SignatureExpired as exc:
        raise ImportWorkflowError("مهلت فایل موقت تمام شده است؛ فایل را دوباره بارگذاری کنید.") from exc
    except signing.BadSignature as exc:
        raise ImportWorkflowError("شناسه فایل موقت معتبر نیست.") from exc
    stage_path = _safe_stage_path(payload.get("stage_id"))
    workbook_path = stage_path / "source.xlsx"
    if not workbook_path.is_file():
        raise ImportWorkflowError("فایل موقت پیدا نشد؛ فایل اکسل را دوباره بارگذاری کنید.")
    fingerprint = hashlib.sha256(workbook_path.read_bytes()).hexdigest()
    if fingerprint != payload.get("fingerprint"):
        raise ImportWorkflowError("فایل موقت پس از پیش‌نمایش تغییر کرده است.")
    return payload, stage_path, workbook_path


def _importer(workbook_path, options):
    return ExcelClaimImporter(
        workbook_path,
        sheet_name=options.get("sheet_name"),
        source_key=options.get("source_key"),
        allow_unknown_accounts=options.get("allow_unknown_accounts", False),
        allow_demo_data=options.get("allow_demo_data", False),
        default_account_id=options.get("default_account_id"),
        union_account_id=options.get("union_account_id"),
        development_account_id=options.get("development_account_id"),
    )


def _page_data(preview, token, original_name, reports, *, committed=False):
    issues = []
    for issue in preview.issues:
        issues.append(
            {
                "severity": issue.severity,
                "code": issue.code,
                "message": ISSUE_MESSAGES.get(issue.code, issue.message),
                "excel_row": issue.excel_row,
                "field": issue.field,
                "source_value": issue.source_value,
                "normalized_value": issue.normalized_value,
            }
        )
    demo_count = OwnershipClaim.objects.filter(region__name="DEMO").count()
    demo_mode = preview.options.get("allow_demo_data", False)
    return {
        "token": token,
        "original_name": original_name,
        "preview": preview,
        "summary": preview.summary(),
        "issues": issues,
        "reports": reports,
        "demo_count": demo_count,
        "demo_mode": demo_mode,
        "commit_ready": not preview.blocking_count and (not demo_count or demo_mode) and not committed,
        "committed": committed,
    }


def preview_staged_import(token):
    payload, stage_path, workbook_path = load_stage(token)
    importer = _importer(workbook_path, payload["options"])
    try:
        preview = importer.preview()
    except (BadZipFile, InvalidFileException, ValueError, OSError) as exc:
        raise ImportWorkflowError("فایل XLSX قابل خواندن نیست یا ساختار مورد انتظار را ندارد.") from exc
    report_paths = write_import_reports(preview, stage_path / "reports", timestamp="preview")
    reports = {kind: path.name for kind, path in report_paths.items()}
    return _page_data(preview, token, payload["original_name"], reports)


def commit_staged_import(token):
    payload, stage_path, workbook_path = load_stage(token)
    importer = _importer(workbook_path, payload["options"])
    try:
        preview = importer.preview()
    except (BadZipFile, InvalidFileException, ValueError, OSError) as exc:
        raise ImportWorkflowError("فایل XLSX قابل خواندن نیست یا ساختار مورد انتظار را ندارد.") from exc
    preview_paths = write_import_reports(preview, stage_path / "reports", timestamp="preview")
    if preview.blocking_count:
        reports = {kind: path.name for kind, path in preview_paths.items()}
        raise ImportCommitBlocked(_page_data(preview, token, payload["original_name"], reports))

    backup_path = backup_sqlite_database(settings.BASE_DIR / "backups" / "imports")
    reconciliation = importer.commit(preview)
    report_paths = write_import_reports(preview, stage_path / "reports", timestamp="committed")
    reports = {kind: path.name for kind, path in report_paths.items()}
    page_data = _page_data(preview, token, payload["original_name"], reports, committed=True)
    page_data["reconciliation"] = reconciliation
    page_data["backup_name"] = backup_path.name
    return page_data


def report_file(token, report_format):
    _payload, stage_path, _workbook_path = load_stage(token)
    suffixes = {"json": ".json", "csv": "_issues.csv", "markdown": ".md"}
    suffix = suffixes.get(report_format)
    if not suffix:
        raise ImportWorkflowError("نوع گزارش معتبر نیست.")
    candidates = sorted((stage_path / "reports").glob(f"*{suffix}"), key=lambda path: path.stat().st_mtime)
    if not candidates:
        raise ImportWorkflowError("گزارش مورد نظر هنوز ساخته نشده است.")
    return candidates[-1]
