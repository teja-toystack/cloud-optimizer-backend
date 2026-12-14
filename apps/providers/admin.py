from django.contrib import admin

from .models import CloudAccount


@admin.register(CloudAccount)
class CloudAccountAdmin(admin.ModelAdmin):
    list_display = ("display_name", "provider", "organization", "status", "external_account_id")
    exclude = ("secret_encrypted",)
