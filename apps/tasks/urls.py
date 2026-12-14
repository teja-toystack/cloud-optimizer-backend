from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("teams", views.TeamViewSet, basename="teams")
router.register("clients", views.ClientViewSet, basename="clients")
router.register("projects", views.ProjectViewSet, basename="projects")
router.register("tasks", views.TaskViewSet, basename="tasks")

urlpatterns = [path("", include(router.urls))]
