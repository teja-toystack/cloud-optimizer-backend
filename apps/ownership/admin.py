from django.contrib import admin

from .models import CreationEvent, IdentityMap, OwnershipOverride, ResourceOwnership


@admin.register(ResourceOwnership)
class ResourceOwnershipAdmin(admin.ModelAdmin):
    list_display = ("provider_resource_id", "owner", "team", "confidence", "source", "account")


@admin.register(CreationEvent)
class CreationEventAdmin(admin.ModelAdmin):
    list_display = ("provider_resource_id", "event_name", "principal", "event_time", "account")


@admin.register(IdentityMap)
class IdentityMapAdmin(admin.ModelAdmin):
    list_display = ("match", "owner", "team", "organization")


@admin.register(OwnershipOverride)
class OwnershipOverrideAdmin(admin.ModelAdmin):
    list_display = ("provider_resource_id", "owner", "account", "updated_by", "updated_at")
