from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from ownership_claims.importing import ExcelClaimImporter, write_import_reports
from ownership_claims.importing.excel_claims import backup_sqlite_database


class Command(BaseCommand):
    help = "Dry-run or commit a controlled ownership-claim import from the employer's flattened Excel workbook."

    def add_arguments(self, parser):
        parser.add_argument("source", help="Path to the source .xlsx workbook.")
        parser.add_argument("--sheet", help="Worksheet name; defaults to the first worksheet.")
        parser.add_argument("--source-key", help="Stable source identifier used in derived claim file numbers.")
        parser.add_argument("--claim-prefix", help="Explicit prefix for deterministic imported claim file numbers.")
        parser.add_argument("--report-dir", help="Directory for JSON, CSV, and Markdown review reports.")
        parser.add_argument("--commit", action="store_true", help="Write all validated rows in one transaction.")
        parser.add_argument("--allow-unknown-accounts", action="store_true", help="Explicitly allow imported payments with a blank destination account.")
        parser.add_argument("--allow-demo-data", action="store_true", help="Explicitly allow import while fabricated DEMO-C-* claims remain present.")
        parser.add_argument("--default-account-id", type=int, help="Assign this account to every imported payment when source installments have no account identity.")
        parser.add_argument("--union-account-id", type=int, help="Account used when the workbook classifies the full row total as paid to the union.")
        parser.add_argument("--development-account-id", type=int, help="Account used when the workbook classifies the full row total as paid to the development company.")

    def handle(self, *args, **options):
        report_dir = Path(options["report_dir"]) if options["report_dir"] else settings.BASE_DIR.parent / "project_reports" / "imports"
        importer = ExcelClaimImporter(
            options["source"],
            sheet_name=options["sheet"],
            source_key=options["source_key"],
            claim_prefix=options["claim_prefix"],
            allow_unknown_accounts=options["allow_unknown_accounts"],
            allow_demo_data=options["allow_demo_data"],
            default_account_id=options["default_account_id"],
            union_account_id=options["union_account_id"],
            development_account_id=options["development_account_id"],
        )
        try:
            preview = importer.preview()
        except (FileNotFoundError, ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc

        run_timestamp = timezone.localtime().strftime("%Y%m%d_%H%M%S")
        paths = write_import_reports(preview, report_dir, timestamp=run_timestamp)
        summary = preview.summary()
        self.stdout.write(
            f"Rows={summary['source_rows']} valid={summary['valid_rows']} blocked={summary['blocked_rows']} "
            f"blocking_issues={summary['blocking_issues']} warnings={summary['warnings']}"
        )
        self.stdout.write(f"Review report: {paths['markdown']}")
        self.stdout.write(f"Issue CSV: {paths['csv']}")
        self.stdout.write(f"Machine report: {paths['json']}")

        if not options["commit"]:
            if preview.blocking_count:
                self.stdout.write(self.style.WARNING("Dry run completed with blocking issues; nothing was written."))
            else:
                self.stdout.write(self.style.SUCCESS("Dry run completed successfully; nothing was written."))
            return

        if preview.blocking_count:
            raise CommandError(f"Import blocked by {preview.blocking_count} issue(s). Review {paths['markdown']}.")
        backup_path = backup_sqlite_database(settings.BASE_DIR / "backups" / "imports")
        self.stdout.write(f"Database backup: {backup_path}")
        try:
            reconciliation = importer.commit(preview)
        except (ValueError, OSError) as exc:
            raise CommandError(str(exc)) from exc
        paths = write_import_reports(preview, report_dir, timestamp=run_timestamp)
        if not reconciliation.get("payment_total_matches"):
            raise CommandError(f"Post-import payment reconciliation failed. Review {paths['markdown']}.")
        self.stdout.write(
            self.style.SUCCESS(
                f"Import committed: members={reconciliation['created_members']} claims={reconciliation['created_claims']} "
                f"payments={reconciliation['created_payments']} skipped={reconciliation['skipped_claims']}"
            )
        )
