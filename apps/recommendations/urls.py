from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import RecommendationViewSet

router = DefaultRouter()
router.register("recommendations", RecommendationViewSet, basename="recommendations")

urlpatterns = [path("", include(router.urls))]
