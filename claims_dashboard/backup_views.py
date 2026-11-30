from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.http import FileResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_GET
from .local_backups import archive_path, create_backup, list_backups, restore_backup


@staff_member_required
@require_http_methods(["GET", "POST"])
def backups_page(request):
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "create":
                create_backup(request.user.get_username())
            elif action == "delete":
                archive_path(request.POST.get("name", "")).unlink()
            elif action == "restore":
                restore_backup(request.POST.get("name", ""), request.user.get_username())
            else:
                raise ValueError("Invalid action")
            messages.success(request, "عملیات با موفقیت انجام شد.")
        except Exception:
            messages.error(request, "عملیات انجام نشد. فضای دیسک، دسترسی فایل‌ها و سازگاری نسخه پشتیبان را بررسی کنید.")
        return redirect("claims_dashboard:backups_page")
    return render(request, "claims_dashboard/pages/backups.html", {"backups": list_backups()})


@staff_member_required
@require_GET
def backup_download(request, name):
    from django.http import Http404
    try:
        path = archive_path(name)
    except ValueError:
        raise Http404
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)
