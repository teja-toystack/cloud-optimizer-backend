from django.contrib import admin

from .models import Resource, ScanJob


@admin.register(ScanJob)
class ScanJobAdmin(admin.ModelAdmin):
    list_display = ("id", "account", "kind", "status", "progress", "started_at")


@admin.register(Resource)
class ResourceAdmin(admin.ModelAdmin):
    list_display = ("name", "service", "resource_type", "region", "activity", "account")
