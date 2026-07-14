from django.urls import path

from . import views

urlpatterns = [

    path(
        "all_members/",
        views.dashboard_report,
        name="dashboard_report"
    ),

    path("dashboard/", views.dashboard, name="dashboard"),

    path(
        "member/",
        views.member_report,
        name="member_report"
    ),

]