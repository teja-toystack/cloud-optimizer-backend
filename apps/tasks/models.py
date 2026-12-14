from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models, transaction
from django.utils.text import slugify


class Team(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="teams",
    )
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        unique_together = ("organization", "slug")

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "team"
            slug = base
            n = 2
            while Team.objects.filter(organization_id=self.organization_id, slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base}-{n}"
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class Client(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="clients",
    )
    name = models.CharField(max_length=200)
    notes = models.TextField(blank=True)
    accounts = models.ManyToManyField("providers.CloudAccount", blank=True, related_name="work_clients")
    clusters = models.ManyToManyField("clusters.Cluster", blank=True, related_name="work_clients")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        unique_together = ("organization", "name")

    def __str__(self) -> str:
        return self.name


class Project(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="projects",
    )
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL, related_name="projects")
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.SET_NULL, related_name="projects")
    name = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        unique_together = ("organization", "name")

    def __str__(self) -> str:
        return self.name


class TaskCounter(models.Model):
    organization = models.OneToOneField(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="task_counter",
        primary_key=True,
    )
    last_number = models.PositiveIntegerField(default=0)


class Task(models.Model):
    class Type(models.TextChoices):
        DEPLOYMENT = "deployment", "Deployment"
        INCIDENT = "incident", "Incident"
        CHANGE_REQUEST = "change_request", "Change Request"
        INFRA_PROVISIONING = "infra_provisioning", "Infra Provisioning"
        PIPELINE_FIX = "pipeline_fix", "Pipeline Fix"
        ACCESS_REQUEST = "access_request", "Access Request"
        MONITORING = "monitoring", "Monitoring/Alert"
        COST_OPTIMIZATION = "cost_optimization", "Cost Optimization"
        SECURITY_PATCH = "security_patch", "Security Patch"
        AUTOMATION = "automation", "Automation"
        DOCUMENTATION = "documentation", "Documentation"
        TOIL = "toil", "Toil"
        REQUEST = "request", "Request"
        ON_CALL = "on_call", "On-call"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In Progress"
        BLOCKED = "blocked", "Blocked/On Hold"
        IN_REVIEW = "in_review", "In Review"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"
        REOPENED = "reopened", "Reopened"

    class Priority(models.TextChoices):
        P1 = "p1", "P1"
        P2 = "p2", "P2"
        P3 = "p3", "P3"
        P4 = "p4", "P4"

    class Environment(models.TextChoices):
        DEV = "dev", "Dev"
        QA = "qa", "QA"
        UAT = "uat", "UAT"
        PROD = "prod", "Prod"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    organization = models.ForeignKey(
        "accounts.Organization",
        on_delete=models.CASCADE,
        related_name="tasks",
    )
    number = models.PositiveIntegerField()
    key = models.CharField(max_length=20, db_index=True)
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True)
    type = models.CharField(max_length=30, choices=Type.choices, default=Type.OTHER)
    priority = models.CharField(max_length=4, choices=Priority.choices, default=Priority.P3)
    environment = models.CharField(max_length=10, choices=Environment.choices, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    client = models.ForeignKey(Client, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks")
    project = models.ForeignKey(Project, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks")
    team = models.ForeignKey(Team, null=True, blank=True, on_delete=models.SET_NULL, related_name="tasks")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="assigned_tasks",
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="reported_tasks",
    )
    devops_role = models.CharField(max_length=20, blank=True)
    start_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    tags = models.JSONField(default=list, blank=True)
    restricted = models.BooleanField(default=False)
    cluster = models.ForeignKey(
        "clusters.Cluster",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    namespace = models.CharField(max_length=80, blank=True)
    host = models.CharField(max_length=300, blank=True)
    cloud_account = models.ForeignKey(
        "providers.CloudAccount",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    recommendation = models.ForeignKey(
        "recommendations.Recommendation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="tasks",
    )
    source = models.CharField(max_length=30, blank=True)
    pr_url = models.URLField(max_length=500, blank=True)
    pipeline_url = models.URLField(max_length=500, blank=True)
    runbook_url = models.URLField(max_length=500, blank=True)
    root_cause = models.TextField(blank=True)
    what_i_did = models.TextField(blank=True)
    commands = models.TextField(blank=True)
    outcome = models.TextField(blank=True)
    prevention = models.TextField(blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        unique_together = ("organization", "number")
        indexes = [
            models.Index(fields=["organization", "status"]),
            models.Index(fields=["organization", "key"]),
        ]

    def __str__(self) -> str:
        return f"{self.key} {self.title}"

    @staticmethod
    def next_key(organization) -> tuple[int, str]:
        with transaction.atomic():
            counter, _ = TaskCounter.objects.select_for_update().get_or_create(
                organization=organization,
                defaults={"last_number": 0},
            )
            counter.last_number += 1
            counter.save(update_fields=["last_number"])
            return counter.last_number, f"DOP-{counter.last_number}"


class TaskEvent(models.Model):
    class Kind(models.TextChoices):
        CREATED = "created", "Created"
        STATUS = "status", "Status"
        ASSIGNEE = "assignee", "Assignee"
        UPDATED = "updated", "Updated"
        NOTE = "note", "Note"
        LOG = "log", "Work log"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="events")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class WorkLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    task = models.ForeignKey(Task, on_delete=models.CASCADE, related_name="work_logs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    minutes = models.PositiveIntegerField()
    note = models.CharField(max_length=400, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
