# reports/context_processors.py

from .services import build_overall_report


def dashboard_report(request):

    return {
        "dashboard_report":
            build_overall_report()
    }