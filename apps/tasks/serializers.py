from rest_framework import serializers

from apps.accounts.models import Membership

from .models import Client, Project, Task, TaskEvent, Team, WorkLog

DEVOPS_ROLES = [choice[0] for choice in Membership.DevopsRole.choices]


class TeamSerializer(serializers.ModelSerializer):
    member_count = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = Team
        fields = ("id", "name", "slug", "member_count", "created_at")
        read_only_fields = ("id", "slug", "member_count", "created_at")


class ClientSerializer(serializers.ModelSerializer):
    account_ids = serializers.ListField(child=serializers.UUIDField(), required=False)
    cluster_ids = serializers.ListField(child=serializers.UUIDField(), required=False)

    class Meta:
        model = Client
        fields = ("id", "name", "notes", "account_ids", "cluster_ids", "created_at")
        read_only_fields = ("id", "created_at")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["account_ids"] = [str(pk) for pk in instance.accounts.values_list("id", flat=True)]
        data["cluster_ids"] = [str(pk) for pk in instance.clusters.values_list("id", flat=True)]
        return data

    def _sync_links(self, instance, validated):
        request = self.context.get("request")
        org = getattr(request, "org", None) if request else None
        if "account_ids" in validated and org:
            from apps.providers.models import CloudAccount

            ids = validated.pop("account_ids")
            instance.accounts.set(CloudAccount.objects.filter(organization=org, id__in=ids))
        if "cluster_ids" in validated and org:
            from apps.clusters.models import Cluster

            ids = validated.pop("cluster_ids")
            instance.clusters.set(Cluster.objects.filter(organization=org, id__in=ids))
        validated.pop("account_ids", None)
        validated.pop("cluster_ids", None)

    def create(self, validated_data):
        account_ids = validated_data.pop("account_ids", None)
        cluster_ids = validated_data.pop("cluster_ids", None)
        instance = Client.objects.create(**validated_data)
        extras = {}
        if account_ids is not None:
            extras["account_ids"] = account_ids
        if cluster_ids is not None:
            extras["cluster_ids"] = cluster_ids
        self._sync_links(instance, extras)
        return instance

    def update(self, instance, validated_data):
        account_ids = validated_data.pop("account_ids", None)
        cluster_ids = validated_data.pop("cluster_ids", None)
        instance = super().update(instance, validated_data)
        extras = {}
        if account_ids is not None:
            extras["account_ids"] = account_ids
        if cluster_ids is not None:
            extras["cluster_ids"] = cluster_ids
        self._sync_links(instance, extras)
        return instance


class ProjectSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True, allow_null=True)
    team_name = serializers.CharField(source="team.name", read_only=True, allow_null=True)

    class Meta:
        model = Project
        fields = ("id", "name", "client", "client_name", "team", "team_name", "created_at")
        read_only_fields = ("id", "client_name", "team_name", "created_at")

    def validate_client(self, value):
        request = self.context.get("request")
        if value and request and value.organization_id != request.org.id:
            raise serializers.ValidationError("Client is not in this organization.")
        return value

    def validate_team(self, value):
        request = self.context.get("request")
        if value and request and value.organization_id != request.org.id:
            raise serializers.ValidationError("Team is not in this organization.")
        return value


class TaskEventSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.name", read_only=True, allow_null=True)
    user_email = serializers.EmailField(source="user.email", read_only=True, allow_null=True)

    class Meta:
        model = TaskEvent
        fields = ("id", "kind", "from_status", "to_status", "message", "user_name", "user_email", "created_at")
        read_only_fields = fields


class WorkLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.name", read_only=True, allow_null=True)

    class Meta:
        model = WorkLog
        fields = ("id", "minutes", "note", "user_name", "created_at")
        read_only_fields = ("id", "user_name", "created_at")


class TaskSerializer(serializers.ModelSerializer):
    client_name = serializers.CharField(source="client.name", read_only=True, allow_null=True)
    project_name = serializers.CharField(source="project.name", read_only=True, allow_null=True)
    team_name = serializers.CharField(source="team.name", read_only=True, allow_null=True)
    assignee_name = serializers.CharField(source="assignee.name", read_only=True, allow_null=True)
    assignee_email = serializers.EmailField(source="assignee.email", read_only=True, allow_null=True)
    reporter_name = serializers.CharField(source="reporter.name", read_only=True, allow_null=True)
    cluster_name = serializers.CharField(source="cluster.display_name", read_only=True, allow_null=True)
    account_name = serializers.CharField(source="cloud_account.display_name", read_only=True, allow_null=True)
    events = TaskEventSerializer(many=True, read_only=True)
    work_logs = WorkLogSerializer(many=True, read_only=True)
    time_spent_minutes = serializers.SerializerMethodField()

    class Meta:
        model = Task
        fields = (
            "id",
            "key",
            "number",
            "title",
            "description",
            "type",
            "priority",
            "environment",
            "status",
            "client",
            "client_name",
            "project",
            "project_name",
            "team",
            "team_name",
            "assignee",
            "assignee_name",
            "assignee_email",
            "reporter",
            "reporter_name",
            "devops_role",
            "start_at",
            "due_at",
            "tags",
            "restricted",
            "cluster",
            "cluster_name",
            "namespace",
            "host",
            "cloud_account",
            "account_name",
            "recommendation",
            "source",
            "pr_url",
            "pipeline_url",
            "runbook_url",
            "root_cause",
            "what_i_did",
            "commands",
            "outcome",
            "prevention",
            "closed_at",
            "time_spent_minutes",
            "events",
            "work_logs",
            "created_at",
            "updated_at",
        )
        extra_kwargs = {
            "pr_url": {"allow_blank": True, "required": False},
            "pipeline_url": {"allow_blank": True, "required": False},
            "runbook_url": {"allow_blank": True, "required": False},
        }
        read_only_fields = (
            "id",
            "key",
            "number",
            "reporter",
            "closed_at",
            "client_name",
            "project_name",
            "team_name",
            "assignee_name",
            "assignee_email",
            "reporter_name",
            "cluster_name",
            "account_name",
            "time_spent_minutes",
            "events",
            "work_logs",
            "created_at",
            "updated_at",
        )

    def get_time_spent_minutes(self, obj) -> int:
        if hasattr(obj, "time_spent"):
            return int(obj.time_spent or 0)
        return sum(log.minutes for log in obj.work_logs.all())

    def validate_devops_role(self, value):
        if value and value not in DEVOPS_ROLES:
            raise serializers.ValidationError("Unknown DevOps role.")
        return value

    def validate(self, attrs):
        request = self.context.get("request")
        org = getattr(request, "org", None) if request else None
        if not org:
            return attrs
        for field in ("client", "project", "team", "cluster", "cloud_account"):
            value = attrs.get(field)
            if value is not None and getattr(value, "organization_id", None) not in {None, org.id}:
                if field == "cloud_account" and getattr(value, "organization_id", None) != org.id:
                    raise serializers.ValidationError({field: "Not in this organization."})
                if field != "cloud_account" and getattr(value, "organization_id", None) != org.id:
                    raise serializers.ValidationError({field: "Not in this organization."})
        rec = attrs.get("recommendation")
        if rec is not None and rec.account.organization_id != org.id:
            raise serializers.ValidationError({"recommendation": "Not in this organization."})
        return attrs


class TaskListSerializer(TaskSerializer):
    class Meta(TaskSerializer.Meta):
        fields = [f for f in TaskSerializer.Meta.fields if f not in {"events", "work_logs"}]
        read_only_fields = TaskSerializer.Meta.read_only_fields
