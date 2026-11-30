from django.core.management.base import BaseCommand
from claims_dashboard.local_backups import create_backup, restore_backup

class Command(BaseCommand):
    help = "Create a local database + media backup, or restore by archive filename"
    def add_arguments(self, parser):
        parser.add_argument("--restore")
    def handle(self, *args, **options):
        if options["restore"]:
            self.stdout.write(restore_backup(options["restore"], "Local operator"))
        else:
            self.stdout.write(create_backup("Local launcher", "shutdown_or_cli"))
