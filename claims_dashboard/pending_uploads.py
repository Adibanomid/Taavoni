"""Private, session-scoped file retention across failed authoring submissions."""
import hashlib
import re
import shutil
import time
import uuid
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.urls import reverse

from .authoring_forms import validate_uploaded_file

SESSION_KEY = "claim_pending_uploads"
LIFETIME = 24 * 60 * 60
FIELD = re.compile(r"^(claim-(union_card_image|attachments)|partner-\d+-(member-(photo|attachments)|link-existing_member_attachments)|payments-\d+-attachments|poa-\d+-attachments|deed-\d+(-rod-\d+)?-attachments)$")


def staging_root():
    return Path(getattr(settings, "CLAIM_UPLOAD_STAGING_ROOT", Path(settings.BASE_DIR) / "upload_staging" / "claims"))


def get_batch(request, token):
    batch = request.session.get(SESSION_KEY, {}).get(token)
    if batch and batch["user"] == request.user.pk and time.time() - batch["updated"] < LIFETIME:
        return batch
    return None


class PendingUploads:
    def __init__(self, request, scope):
        self.request = request
        self.scope = scope
        self.handles = []
        self.token = request.POST.get("upload_batch", "") if request.method == "POST" else ""
        batch = get_batch(request, self.token)
        if not batch or batch["scope"] != scope:
            self.token = uuid.uuid4().hex
            batch = {"user": request.user.pk, "scope": scope, "updated": time.time(), "files": []}
        self.batch = batch
        self.files = request.FILES.copy()
        removed = set(request.POST.getlist("remove_pending_uploads"))
        for item in batch["files"]:
            field = item["field"]
            # New single-image selection or its clear checkbox replaces the retained one.
            single = not field.endswith("attachments")
            if item["id"] in removed or (single and (field in request.FILES or request.POST.get(field + "-clear"))):
                continue
            path = staging_root() / self.token / item["id"]
            if not path.is_file():
                continue
            handle = path.open("rb")
            self.handles.append(handle)
            upload = UploadedFile(handle, name=item["name"], content_type=item["content_type"], size=item["size"])
            upload.pending_id = item["id"]
            self.files.appendlist(field, upload)

    def close(self):
        for handle in self.handles:
            handle.close()
        self.handles = []

    def retain(self):
        if not self.files and not self.batch["files"]:
            self.close()
            return
        directory = staging_root() / self.token
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        items, seen = [], set()
        previous = {item["id"]: item for item in self.batch["files"]}
        for field, uploads in self.files.lists():
            if not FIELD.fullmatch(field):
                continue
            for upload in uploads:
                try:
                    validate_uploaded_file(upload)
                except ValidationError:
                    continue  # Keep the form's existing error; never retain disallowed files.
                digest = hashlib.sha256()
                for chunk in upload.chunks():
                    digest.update(chunk)
                upload.seek(0)
                key = (field, upload.name, digest.hexdigest())
                if key in seen:
                    continue
                seen.add(key)
                item = previous.get(getattr(upload, "pending_id", ""))
                if item is None:
                    item = {"id": uuid.uuid4().hex, "field": field, "name": upload.name,
                            "content_type": upload.content_type, "size": upload.size}
                    with (directory / item["id"]).open("wb") as target:
                        for chunk in upload.chunks():
                            target.write(chunk)
                    upload.seek(0)
                items.append(item)
        self.close()
        keep = {item["id"] for item in items}
        for path in directory.iterdir():
            if path.is_file() and path.name not in keep:
                path.unlink()
        self.batch.update(files=items, updated=time.time())
        directory.touch()
        batches = self.request.session.get(SESSION_KEY, {}).copy()
        batches[self.token] = self.batch
        self.request.session[SESSION_KEY] = batches
        # Prune abandoned files, without depending on a browser returning.
        for path in staging_root().iterdir():
            if path.is_dir() and re.fullmatch(r"[0-9a-f]{32}", path.name) and time.time() - path.stat().st_mtime > LIFETIME:
                shutil.rmtree(path)
        self.request.session[SESSION_KEY] = {key: value for key, value in batches.items() if time.time() - value["updated"] < LIFETIME}

    def clear(self):
        self.close()
        directory = staging_root() / self.token
        if directory.is_dir():
            shutil.rmtree(directory)
        batches = self.request.session.get(SESSION_KEY, {}).copy()
        batches.pop(self.token, None)
        self.request.session[SESSION_KEY] = batches

    def context(self):
        return {"upload_batch": self.token, "pending_uploads": [
            {**item, "url": reverse("claims_dashboard:pending_upload", args=[self.token, item["id"]]),
             "is_image": Path(item["name"]).suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}}
            for item in self.batch["files"]]}
