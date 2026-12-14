from django.contrib import admin

from .models import Cluster


@admin.register(Cluster)
class ClusterAdmin(admin.ModelAdmin):
    list_display = ("display_name", "kind", "tag", "organization", "status", "api_server")
    exclude = ("secret_encrypted",)
