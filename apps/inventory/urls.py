from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("scans", views.ScanJobViewSet, basename="scans")
router.register("resources", views.ResourceViewSet, basename="resources")

urlpatterns = [
    path("dashboard/", views.dashboard, name="dashboard"),
    path("cloud-accounts/<uuid:account_id>/inventory/summary/", views.account_inventory_summary),
    path("cloud-accounts/<uuid:account_id>/inventory/by-service/", views.inventory_by_service),
    path("", include(router.urls)),
]
