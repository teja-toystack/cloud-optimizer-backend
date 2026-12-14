from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("cloud-accounts", views.CloudAccountViewSet, basename="cloud-accounts")

urlpatterns = [
    path("providers/available/", views.available_providers, name="providers-available"),
    path("public/aws/readonly-role.yaml", views.aws_readonly_role_template, name="aws-role-template"),
    path("public/azure/readonly-role.json", views.azure_readonly_role_template, name="azure-role-template"),
    path("", include(router.urls)),
]
