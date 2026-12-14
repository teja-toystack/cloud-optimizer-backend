from django.contrib import admin

from .models import AuditLog


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "organization", "user", "action", "target")
    search_fields = ("action", "target")
    readonly_fields = ("organization", "user", "action", "target", "ip_address", "details", "created_at")
