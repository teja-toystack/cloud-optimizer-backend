from django.contrib import admin

from .models import CostRecord


@admin.register(CostRecord)
class CostRecordAdmin(admin.ModelAdmin):
    list_display = ("account", "date", "service", "amount", "currency")
