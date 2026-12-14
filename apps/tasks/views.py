from datetime import timedelta

from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.models import Membership
from apps.accounts.permissions import CanWriteTasks, HasOrg, IsOwnerOrAdmin
from apps.audit.models import AuditLog
from apps.clusters.models import Cluster
from apps.providers.models import CloudAccount
from apps.recommendations.models import Recommendation

from .models import Client, Project, Task, TaskEvent, Team, WorkLog
from .serializers import (
    ClientSerializer,
    ProjectSerializer,
    TaskEventSerializer,
    TaskListSerializer,
    TaskSerializer,
    TeamSerializer,
    WorkLogSerializer,
)

CLOSE_STATUSES = {Task.Status.RESOLVED, Task.Status.CLOSED}


class TaskPagination(PageNumberPagination):
    page_size = 100
    page_size_query_param = "page_size"
    max_page_size = 500


def _can_see_restricted(request, task: Task) -> bool:
    if request.membership.role in (Membership.Role.OWNER, Membership.Role.ADMIN):
        return True
    user_id = request.user.id
    return task.assignee_id == user_id or task.reporter_id == user_id


def _record(task, user, kind, message="", from_status="", to_status=""):
    TaskEvent.objects.create(
        task=task,
        user=user,
        kind=kind,
        message=message,
        from_status=from_status,
        to_status=to_status,
    )


def _require_closure(data) -> list[str]:
    missing = []
    for field, label in (
        ("root_cause", "Root cause"),
        ("what_i_did", "What I did"),
        ("commands", "Commands / config"),
        ("outcome", "Outcome"),
    ):
        if not str(data.get(field) or "").strip():
            missing.append(label)
    return missing


class OrgScopedMixin:
    permission_classes = [IsAuthenticated, HasOrg]

    def get_permissions(self):
        write = self.action in {"create", "update", "partial_update", "destroy"}
        if write and getattr(self, "admin_write", False):
            return [IsAuthenticated(), HasOrg(), IsOwnerOrAdmin()]
        if write:
            return [IsAuthenticated(), HasOrg(), CanWriteTasks()]
        return [IsAuthenticated(), HasOrg()]


class TeamViewSet(OrgScopedMixin, viewsets.ModelViewSet):
    serializer_class = TeamSerializer
    admin_write = True
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        from django.db.models import Count

        return Team.objects.filter(organization=self.request.org).annotate(member_count=Count("members"))

    def perform_create(self, serializer):
        serializer.save(organization=self.request.org)
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="team.created",
            target=str(serializer.instance.id),
            details={"name": serializer.instance.name},
        )

    def perform_destroy(self, instance):
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="team.deleted",
            target=str(instance.id),
            details={"name": instance.name},
        )
        instance.delete()


class ClientViewSet(OrgScopedMixin, viewsets.ModelViewSet):
    serializer_class = ClientSerializer
    admin_write = True
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return Client.objects.filter(organization=self.request.org).prefetch_related("accounts", "clusters")

    def perform_create(self, serializer):
        serializer.save(organization=self.request.org)
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="client.created",
            target=str(serializer.instance.id),
            details={"name": serializer.instance.name},
        )

    def perform_destroy(self, instance):
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="client.deleted",
            target=str(instance.id),
            details={"name": instance.name},
        )
        instance.delete()


class ProjectViewSet(OrgScopedMixin, viewsets.ModelViewSet):
    serializer_class = ProjectSerializer
    admin_write = True
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        return Project.objects.filter(organization=self.request.org).select_related("client", "team")

    def perform_create(self, serializer):
        serializer.save(organization=self.request.org)
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="project.created",
            target=str(serializer.instance.id),
            details={"name": serializer.instance.name},
        )

    def perform_destroy(self, instance):
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="project.deleted",
            target=str(instance.id),
            details={"name": instance.name},
        )
        instance.delete()


class TaskViewSet(OrgScopedMixin, viewsets.ModelViewSet):
    pagination_class = TaskPagination
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_serializer_class(self):
        if self.action == "list":
            return TaskListSerializer
        return TaskSerializer

    def get_queryset(self):
        qs = (
            Task.objects.filter(organization=self.request.org)
            .select_related(
                "client",
                "project",
                "team",
                "assignee",
                "reporter",
                "cluster",
                "cloud_account",
            )
            .annotate(time_spent=Sum("work_logs__minutes"))
        )
        role = self.request.membership.role
        if role not in (Membership.Role.OWNER, Membership.Role.ADMIN):
            qs = qs.filter(
                Q(restricted=False)
                | Q(assignee=self.request.user)
                | Q(reporter=self.request.user)
            )
        params = self.request.query_params
        scope = (params.get("scope") or "all").lower()
        if scope == "mine":
            qs = qs.filter(Q(assignee=self.request.user) | Q(reporter=self.request.user))
        elif scope == "team":
            team = self.request.membership.team
            if team:
                qs = qs.filter(Q(team=team) | Q(assignee__memberships__team=team, assignee__memberships__organization=self.request.org))
            else:
                qs = qs.none()
        mapping = {
            "client": "client_id",
            "project": "project_id",
            "team": "team_id",
            "assignee": "assignee_id",
            "priority": "priority",
            "type": "type",
            "environment": "environment",
            "devops_role": "devops_role",
            "cluster": "cluster_id",
        }
        for query, field in mapping.items():
            value = params.get(query)
            if value:
                qs = qs.filter(**{field: value})
        if self.action != "summary" and params.get("status"):
            qs = qs.filter(status=params["status"])
        q = (params.get("q") or "").strip()
        if q:
            qs = qs.filter(
                Q(title__icontains=q)
                | Q(description__icontains=q)
                | Q(key__icontains=q)
                | Q(root_cause__icontains=q)
                | Q(what_i_did__icontains=q)
                | Q(commands__icontains=q)
                | Q(outcome__icontains=q)
                | Q(namespace__icontains=q)
                | Q(host__icontains=q)
            )
        date_from = params.get("from")
        date_to = params.get("to")
        if date_from:
            qs = qs.filter(updated_at__date__gte=date_from[:10])
        if date_to:
            qs = qs.filter(updated_at__date__lte=date_to[:10])
        return qs.distinct().order_by("-updated_at")

    def get_permissions(self):
        if self.action == "destroy":
            return [IsAuthenticated(), HasOrg(), IsOwnerOrAdmin()]
        if self.action in {"create", "partial_update", "from_source", "add_log"}:
            return [IsAuthenticated(), HasOrg(), CanWriteTasks()]
        return [IsAuthenticated(), HasOrg()]

    def create(self, request, *args, **kwargs):
        serializer = TaskSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        new_status = data.get("status") or Task.Status.OPEN
        if new_status in CLOSE_STATUSES:
            missing = _require_closure(data)
            if missing:
                return Response(
                    {"detail": f"Cannot close without: {', '.join(missing)}."},
                    status=400,
                )
        number, key = Task.next_key(request.org)
        team = data.get("team") or getattr(request.membership, "team", None)
        devops_role = data.get("devops_role") or request.membership.devops_role
        task = serializer.save(
            organization=request.org,
            number=number,
            key=key,
            reporter=request.user,
            team=team,
            devops_role=devops_role or "",
            closed_at=timezone.now() if new_status in CLOSE_STATUSES else None,
            source=data.get("source") or "manual",
        )
        _record(task, request.user, TaskEvent.Kind.CREATED, message=f"Created {task.key}", to_status=task.status)
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="task.created",
            target=task.key,
            details={"title": task.title, "source": task.source},
        )
        return Response(TaskSerializer(task, context={"request": request}).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        task = self.get_object()
        if task.restricted and not _can_see_restricted(request, task):
            return Response({"detail": "Not found."}, status=404)
        previous_status = task.status
        previous_assignee = task.assignee_id
        serializer = TaskSerializer(task, data=request.data, partial=True, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        new_status = data.get("status", task.status)
        merged = {
            "root_cause": data.get("root_cause", task.root_cause),
            "what_i_did": data.get("what_i_did", task.what_i_did),
            "commands": data.get("commands", task.commands),
            "outcome": data.get("outcome", task.outcome),
        }
        if new_status in CLOSE_STATUSES and previous_status not in CLOSE_STATUSES:
            missing = _require_closure(merged)
            if missing:
                return Response(
                    {"detail": f"Cannot close without: {', '.join(missing)}."},
                    status=400,
                )
            data["closed_at"] = timezone.now()
        if new_status == Task.Status.REOPENED:
            data["closed_at"] = None
        task = serializer.save()
        if previous_status != task.status:
            _record(
                task,
                request.user,
                TaskEvent.Kind.STATUS,
                message=f"{previous_status} → {task.status}",
                from_status=previous_status,
                to_status=task.status,
            )
        if previous_assignee != task.assignee_id:
            _record(task, request.user, TaskEvent.Kind.ASSIGNEE, message="Assignee changed")
        if previous_status == task.status and previous_assignee == task.assignee_id:
            _record(task, request.user, TaskEvent.Kind.UPDATED, message="Task updated")
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="task.updated",
            target=task.key,
            details={"status": task.status},
        )
        return Response(TaskSerializer(task, context={"request": request}).data)

    def retrieve(self, request, *args, **kwargs):
        task = self.get_object()
        if task.restricted and not _can_see_restricted(request, task):
            return Response({"detail": "Not found."}, status=404)
        return Response(TaskSerializer(task, context={"request": request}).data)

    @action(detail=True, methods=["post"], url_path="logs")
    def add_log(self, request, pk=None):
        task = self.get_object()
        serializer = WorkLogSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        log = serializer.save(task=task, user=request.user)
        _record(task, request.user, TaskEvent.Kind.LOG, message=f"{log.minutes} min logged")
        return Response(WorkLogSerializer(log).data, status=201)

    @action(detail=True, methods=["get"], url_path="events")
    def events(self, request, pk=None):
        task = self.get_object()
        return Response({"results": TaskEventSerializer(task.events.all(), many=True).data})

    @action(detail=False, methods=["get"])
    def members(self, request):
        rows = Membership.objects.filter(organization=request.org).select_related("user", "team")
        return Response(
            {
                "results": [
                    {
                        "user_id": str(row.user_id),
                        "name": row.user.name,
                        "email": row.user.email,
                        "role": row.role,
                        "team_id": str(row.team_id) if row.team_id else None,
                        "team_name": row.team.name if row.team else None,
                        "devops_role": row.devops_role,
                        "is_team_lead": row.is_team_lead,
                    }
                    for row in rows
                ]
            }
        )

    @action(detail=False, methods=["get"])
    def summary(self, request):
        qs = self.get_queryset()
        now = timezone.now()
        week = now - timedelta(days=7)
        open_ids = qs.exclude(status__in=CLOSE_STATUSES)
        task_ids = list(qs.values_list("id", flat=True))
        hours = (
            WorkLog.objects.filter(task_id__in=task_ids, created_at__gte=week).aggregate(total=Sum("minutes"))["total"] or 0
        )
        return Response(
            {
                "open": qs.filter(status=Task.Status.OPEN).count(),
                "in_progress": qs.filter(status=Task.Status.IN_PROGRESS).count(),
                "blocked": qs.filter(status=Task.Status.BLOCKED).count(),
                "overdue": open_ids.filter(due_at__lt=now).count(),
                "hours_this_week": round(hours / 60, 1),
            }
        )

    @action(detail=False, methods=["get"])
    def meta(self, request):
        return Response(
            {
                "types": [{"id": c, "label": label} for c, label in Task.Type.choices],
                "statuses": [{"id": c, "label": label} for c, label in Task.Status.choices],
                "priorities": [{"id": c, "label": label} for c, label in Task.Priority.choices],
                "environments": [{"id": c, "label": label} for c, label in Task.Environment.choices],
                "devops_roles": [{"id": c, "label": label} for c, label in Membership.DevopsRole.choices],
            }
        )

    @action(detail=False, methods=["post"], url_path="from-source")
    def from_source(self, request):
        source = (request.data.get("source") or "").strip()
        payload = {
            "title": (request.data.get("title") or "").strip(),
            "description": (request.data.get("description") or "").strip(),
            "type": request.data.get("type") or Task.Type.OTHER,
            "priority": request.data.get("priority") or Task.Priority.P3,
            "status": Task.Status.OPEN,
            "source": source or "manual",
        }
        if source == "recommendation":
            rec = Recommendation.objects.filter(
                id=request.data.get("recommendation_id"),
                account__organization=request.org,
            ).select_related("account", "resource").first()
            if not rec:
                return Response({"detail": "Recommendation not found."}, status=404)
            payload["title"] = payload["title"] or f"Reduce spend: {rec.title}"
            payload["type"] = Task.Type.COST_OPTIMIZATION
            payload["description"] = payload["description"] or (rec.ai_explanation or rec.category)
            payload["cloud_account"] = rec.account_id
            payload["recommendation"] = rec.id
            client = Client.objects.filter(organization=request.org, accounts=rec.account).first()
            if client:
                payload["client"] = client.id
        elif source == "security":
            cluster = Cluster.objects.filter(id=request.data.get("cluster_id"), organization=request.org).first()
            if not cluster:
                return Response({"detail": "Cluster not found."}, status=404)
            namespace = request.data.get("namespace") or ""
            host = request.data.get("host") or ""
            what = request.data.get("what") or "unsecure finding"
            target = host or namespace or cluster.display_name
            payload["title"] = payload["title"] or f"Fix unsecure TLS on {target}"
            payload["type"] = Task.Type.SECURITY_PATCH
            payload["description"] = payload["description"] or (request.data.get("detail") or what or host)
            payload["cluster"] = cluster.id
            payload["namespace"] = namespace
            payload["host"] = host
            client = Client.objects.filter(organization=request.org, clusters=cluster).first()
            if client:
                payload["client"] = client.id
        elif source == "namespace":
            cluster = Cluster.objects.filter(id=request.data.get("cluster_id"), organization=request.org).first()
            if not cluster:
                return Response({"detail": "Cluster not found."}, status=404)
            namespace = request.data.get("namespace") or ""
            payload["title"] = payload["title"] or f"Investigate {namespace} on {cluster.display_name}"
            payload["type"] = request.data.get("type") or Task.Type.AUTOMATION
            payload["cluster"] = cluster.id
            payload["namespace"] = namespace
            client = Client.objects.filter(organization=request.org, clusters=cluster).first()
            if client:
                payload["client"] = client.id
        else:
            return Response({"detail": "source must be recommendation, security, or namespace."}, status=400)

        serializer = TaskSerializer(data=payload, context={"request": request})
        serializer.is_valid(raise_exception=True)
        number, key = Task.next_key(request.org)
        task = serializer.save(
            organization=request.org,
            number=number,
            key=key,
            reporter=request.user,
            team=request.membership.team,
            devops_role=request.membership.devops_role or "",
            source=source,
        )
        _record(task, request.user, TaskEvent.Kind.CREATED, message=f"Created from {source}", to_status=task.status)
        AuditLog.objects.create(
            organization=request.org,
            user=request.user,
            action="task.created",
            target=task.key,
            details={"source": source, "title": task.title},
        )
        return Response(TaskSerializer(task, context={"request": request}).data, status=201)
