from django.urls import path

from .views import cost_summary_view, set_cost_owner

urlpatterns = [
    path("costs/summary/", cost_summary_view, name="costs-summary"),
    path("costs/owner/", set_cost_owner, name="costs-owner"),
]
