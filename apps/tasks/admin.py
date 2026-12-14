from django.contrib import admin

from .models import Client, Project, Task, Team


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "slug")


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("name", "organization")


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("name", "organization", "client")


@admin.register(Task)
class TaskAdmin(admin.ModelAdmin):
    list_display = ("key", "title", "organization", "status", "assignee")
    list_filter = ("status", "type", "priority")
