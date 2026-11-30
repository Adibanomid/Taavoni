from django.apps import AppConfig


class OwnershipClaimsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "ownership_claims"
    verbose_name = "پرونده های ادعای مالکیت"


    def ready(self):
        from . import file_signals  # noqa: F401
