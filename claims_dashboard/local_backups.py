from contextlib import closing
"""Local SQLite + media snapshots, independent of the restored database."""
import json
import shutil
import sqlite3
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from django.conf import settings
from django.db import connections


def root():
    path = Path(settings.BASE_DIR) / "backups" / "managed"
    path.mkdir(parents=True, exist_ok=True)
    return path


def archive_path(name):
    if Path(name).name != name or not name.endswith(".zip"):
        raise ValueError("Invalid backup name")
    path = root() / name
    if not path.is_file():
        raise ValueError("Backup not found")
    return path


def migrations(db):
    return db.execute("SELECT app, name FROM django_migrations ORDER BY app, name").fetchall()


def create_backup(actor, reason="manual"):
    now = datetime.now(timezone.utc)
    name = now.strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:8] + ".zip"
    target = root() / name
    pending = target.with_suffix(".partial")
    try:
        with tempfile.TemporaryDirectory(dir=root()) as temp:
            snapshot = Path(temp) / "database.sqlite3"
            with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as source, closing(sqlite3.connect(snapshot)) as dest:
                source.backup(dest)
                if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise ValueError("Database integrity check failed")
                schema = migrations(dest)
            metadata = {"name": name, "created_at": now.isoformat(), "actor": str(actor), "reason": reason, "migrations": schema, "format": 1}
            with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot, "database.sqlite3")
                archive.writestr("manifest.json", json.dumps(metadata, ensure_ascii=False))
                media = Path(settings.MEDIA_ROOT)
                if media.exists():
                    for item in media.rglob("*"):
                        if item.is_file():
                            archive.write(item, "media/" + item.relative_to(media).as_posix())
            pending.replace(target)
        return name
    finally:
        pending.unlink(missing_ok=True)


def list_backups():
    result = []
    for path in sorted(root().glob("*.zip"), reverse=True):
        try:
            with zipfile.ZipFile(path) as archive:
                info = json.loads(archive.read("manifest.json"))
            info.update(name=path.name, size_mb=round(path.stat().st_size / 1048576, 2))
            result.append(info)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue
    return result


def restore_backup(name, actor):
    path = archive_path(name)
    media = Path(settings.MEDIA_ROOT)
    with tempfile.TemporaryDirectory(dir=media.parent) as temp:
        stage = Path(temp)
        with zipfile.ZipFile(path) as archive:
            for entry in archive.infolist():
                parts = Path(entry.filename).parts
                if entry.filename.startswith(("/", "\\")) or ".." in parts or ":" in entry.filename:
                    raise ValueError("Unsafe archive path")
                if entry.filename not in {"manifest.json", "database.sqlite3"} and not entry.filename.startswith("media/"):
                    raise ValueError("Unexpected archive content")
            if archive.testzip():
                raise ValueError("Damaged backup")
            archive.extractall(stage)
        with closing(sqlite3.connect(stage / "database.sqlite3")) as source, closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as current:
            if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or migrations(source) != migrations(current):
                raise ValueError("Backup database is damaged or uses a different schema")
        safety = create_backup(actor, "before_restore")
        connections.close_all()
        previous = stage / "previous-media"
        (stage / "media").mkdir(exist_ok=True)
        try:
            if media.exists():
                media.rename(previous)
            (stage / "media").rename(media)
            with closing(sqlite3.connect(stage / "database.sqlite3")) as source, closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as dest:
                source.backup(dest)
        except Exception:
            if media.exists(): shutil.rmtree(media)
            if previous.exists():
                previous.rename(media)
            with zipfile.ZipFile(archive_path(safety)) as archive:
                archive.extract("database.sqlite3", stage / "rollback")
            with closing(sqlite3.connect(stage / "rollback/database.sqlite3")) as source, closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as dest:
                source.backup(dest)
            raise
    return safety
