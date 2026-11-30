from contextlib import closing
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from django.test import SimpleTestCase, override_settings
from .local_backups import create_backup, list_backups, restore_backup, archive_path

class LocalBackupTests(SimpleTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.db = self.base / "db.sqlite3"
        self.media = self.base / "media"
        self.media.mkdir()
        (self.media / "photo.txt").write_text("original")
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("CREATE TABLE django_migrations(app text,name text); INSERT INTO django_migrations VALUES('app','001'); CREATE TABLE sample(value text); INSERT INTO sample VALUES('original');")
        self.override = override_settings(BASE_DIR=self.base, MEDIA_ROOT=self.media, DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": self.db}})
        self.override.enable()
        self.addCleanup(self.override.disable)

    def test_full_restore_preserves_recovery_snapshot(self):
        name = create_backup("staff")
        with closing(sqlite3.connect(self.db)) as db: db.execute("UPDATE sample SET value='changed'"); db.commit()
        (self.media / "photo.txt").write_text("changed")
        (self.media / "extra.txt").write_text("new")
        safety = restore_backup(name, "restorer")
        with closing(sqlite3.connect(self.db)) as db: self.assertEqual(db.execute("SELECT value FROM sample").fetchone()[0], "original")
        self.assertEqual((self.media / "photo.txt").read_text(), "original")
        self.assertFalse((self.media / "extra.txt").exists())
        self.assertEqual(len(list_backups()), 2)
        with zipfile.ZipFile(archive_path(safety)) as archive:
            self.assertEqual(archive.read("media/photo.txt"), b"changed")
            self.assertEqual(json.loads(archive.read("manifest.json"))["actor"], "restorer")

    def test_unsafe_archive_and_schema_mismatch_do_not_change_data(self):
        name = create_backup("staff")
        with zipfile.ZipFile(archive_path(name), "a") as archive: archive.writestr("../escape", "bad")
        with self.assertRaises(ValueError): restore_backup(name, "staff")
        self.assertEqual((self.media / "photo.txt").read_text(), "original")
        name = create_backup("staff")
        with closing(sqlite3.connect(self.db)) as db: db.execute("INSERT INTO django_migrations VALUES('app','002')"); db.commit()
        with self.assertRaises(ValueError): restore_backup(name, "staff")
        with self.assertRaises(ValueError): archive_path("../db.sqlite3")


from django.test import TestCase
from django.contrib.auth import get_user_model
from django.urls import reverse

class BackupPageAccessTests(TestCase):
    def test_staff_only_page_and_download(self):
        url = reverse("claims_dashboard:backups_page")
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.post(url, {"action": "create"}).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user(username="backup-viewer", is_staff=True))
        with tempfile.TemporaryDirectory() as temp, override_settings(BASE_DIR=Path(temp)):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'data-backup-form')
            self.assertContains(response, 'csrfmiddlewaretoken')
            self.assertEqual(self.client.get(reverse("claims_dashboard:backup_download", args=["missing.zip"])).status_code, 404)
