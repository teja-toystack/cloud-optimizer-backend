from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("clusters", views.ClusterViewSet, basename="clusters")

urlpatterns = [
    path("public/k8s/readonly-clusterrole.yaml", views.readonly_clusterrole_template, name="k8s-role-template"),
    path("", include(router.urls)),
]
