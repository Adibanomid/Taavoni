# Taavoni — temporary local Windows setup

This guide covers one company PC, using its own browser. The server binds to 127.0.0.1 only. No LAN/internet deployment is configured. The existing development server is sufficient for this temporary staff test.

## 1. Initial installation (operator)

1. Install Python 3.12 or later with Tcl/Tk and the Python launcher. The current application uses Django 6 and requires Python 3.12+. Enable Python in PATH.
2. Copy the application folder (the one containing `manage.py`) to a writable local folder such as `C:\Taavoni`. Avoid Program Files, network shares and live cloud-sync folders.
3. Include **db.sqlite3**, the entire **media** folder, application/templates/static files, requirements.txt, local_launcher.py, Start.vbs and Stop.vbs. These real-data files may be ignored by Git: copying only a repository does not include the data. Do not copy the old virtual environment. Keep an untouched copy of the original database and media elsewhere.
4. Open PowerShell in `C:\Taavoni` and run:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py local_backup
.\.venv\Scripts\python.exe manage.py migrate
```

For a brand-new installation without an existing database, run migrate first and then create the first backup.

Use the existing staff account. If needed, create one with:

```powershell
.\.venv\Scripts\python.exe manage.py createsuperuser
```

5. Double-click **Start.vbs**. A progress window appears, then the browser opens at http://127.0.0.1:8000/. Check real claims and attachment previews. The progress window disappears; its background controller remains running.
6. Create desktop shortcuts to Start.vbs and Stop.vbs (right-click → Send to → Desktop shortcut). Staff can rename the shortcuts «شروع تعاونی» and «پشتیبان‌گیری و خروج». Keep the original files in the application folder.
7. Run one trial backup and shutdown, then start again to verify this machine works. Do not use another `runserver` process alongside the launcher.

The installer needs internet to install dependencies. Ordinary use afterwards is local.

## 2. Staff: everyday start and stop

- Double-click the **Start** shortcut. Wait for the progress animation and browser. Starting again opens the browser without starting another managed server.
- Closing the browser **does not stop the app**. To stop, finish saving work and ask everyone to stop editing/uploading files. Double-click **Stop**. Its animation remains visible while a database + media backup is created, then the managed server is stopped. Wait for the success message before switching off the PC.
- If backup fails (for example disk full), the app stays running. Free disk space/check folder permissions and try Stop again.
- A large media folder makes backup and restore slower and backups larger. Do not close progress windows, restart the PC or keep editing during these operations.
- No backup is promised for power loss, force termination, unexpected Windows shutdown or closing the controller through Task Manager.

The launcher uses ports 8000 (app) and 18761 (local control). If startup reports a port conflict, close the previous app process before retrying. If Start/Stop scripts are blocked by company Windows policy, ask the company technician to enable their execution; alternatively use `.\.venv\Scripts\pythonw.exe local_launcher.py start` or `stop`.

## 3. Backup page

Sign in as staff and choose **نسخه‌های پشتیبان** in the sidebar.

- **ایجاد نسخه پشتیبان**: saves a complete snapshot with username and UTC time.
- **دریافت**: downloads the ZIP so you can keep a copy on an external disk.
- **بازیابی**: confirm replacement of current database and uploaded files. A complete safety snapshot is made first, labelled `before_restore`. Newer uploads absent from the selected snapshot are removed from the active media directory. Accounts/passwords and sessions also return to that snapshot; you may need to sign in again with the old account.
- **حذف**: confirm permanent deletion of that archive. It does not delete current app records. Keep at least one known-good external copy.

Only staff can access these actions; modifying actions require POST and CSRF protection. Use the single-threaded launcher for restore, so another request cannot write during it. Stop editing in all browser tabs first. Do not use this restore flow with a separate multiworker deployment.

## 4. What is stored and where

Managed archives are `backups/managed/YYYYMMDD_HHMMSS_random.zip` under the folder containing manage.py. They contain `database.sqlite3`, `media/…` and `manifest.json` (creator, UTC timestamp, reason and migration list). SQLite's snapshot API is used, including committed WAL content. The archive is published only once writing succeeds. No code, virtual environment, pending unsaved uploads or other backups are included.

The list reads archive metadata directly, so restoring an older database does not erase the backup inventory. Shutdown backups identify the creator as **Local launcher**, because no browser user is available to the desktop shortcut. Only archives using this format appear in the menu; older standalone `.sqlite3` backups remain untouched.

Backups remain on the same disk until downloaded/copied elsewhere. They contain private records and uploaded documents: restrict access to this folder and external copies. There is no automatic pruning; check disk space regularly. Restore requires the same Django migration list as the current app. Use matching application code for older-schema backups, rather than forcing them into a newer version.

## 5. Manual backup and recovery

While staff are idle, from the application folder:

```powershell
.\.venv\Scripts\python.exe manage.py local_backup
```

The command prints the new archive filename. To restore a managed archive (place it in backups/managed first), stop the server, then run:

```powershell
.\.venv\Scripts\python.exe manage.py local_backup --restore 20261130_120000_example.zip
```

Replace the filename with the exact archive name. This validates database integrity, archive paths and schema before replacement, and creates a safety backup first. Start the app afterwards.

Emergency file-level recovery if Django cannot start: stop all app processes; preserve the current db.sqlite3 and media directory elsewhere; extract a known-good archive into a separate directory; replace db.sqlite3 with extracted database.sqlite3 and replace the entire media directory with extracted media (an absent media directory means no uploads). Use the matching application version. Do not merge media folders or leave old SQLite -wal/-shm files beside a replaced database. Keep the original files until recovery is verified.

## 6. Updating this local test

Stop through Stop.vbs and copy its successful backup externally. Replace application source files while preserving db.sqlite3, media, backups and .venv. Install updated requirements, run manage.py check and migrate as above, then Start. For a failed schema update, restore both the previous code and its matching pre-update database/media backup offline.

# 7. Files to include and to ignore

Keep these out of the ZIP:
- env/, .venv/, venv/ — recreate Python environments on the company PC.
- .git/ — Git history.
- __pycache__/ and *.pyc — generated Python files.
- .pytest_cache/, .mypy_cache/, .ruff_cache/, htmlcov/, .coverage.
- .idea/, .vscode/ — editor settings.
- node_modules/, if present.
- Temporary files: *.tmp, *.log, *.swp, *.swo.
- upload_staging/ — pending uploads; finish saving any open forms first.
- project_reports/ — optional; not needed to run the app.
- Old backups in backups/ — optional; send one recent verified backup separately instead of all of them.

Make sure you include:
- db.sqlite3 — your actual records.
- The entire media/ folder — uploaded documents and images.
- Application code, migrations, templates and static assets.
- manage.py, requirements.txt, local_launcher.py, Start.vbs, Stop.vbs, and the README files.