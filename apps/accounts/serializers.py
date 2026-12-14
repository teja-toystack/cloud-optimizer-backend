from django.contrib.auth import authenticate, get_user_model
from rest_framework import serializers

from .models import Membership, Organization

User = get_user_model()


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = authenticate(
            request=self.context.get("request"),
            username=attrs["email"],
            password=attrs["password"],
        )
        if user is None or not user.is_active:
            raise serializers.ValidationError("Invalid email or password.")
        attrs["user"] = user
        return attrs


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ("id", "name", "plan", "reporting_currency", "settings", "created_at")
        read_only_fields = ("id", "plan", "created_at")


class MembershipSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    name = serializers.CharField(source="user.name", read_only=True)
    user_id = serializers.UUIDField(source="user.id", read_only=True)
    team_name = serializers.CharField(source="team.name", read_only=True, allow_null=True)
    reports_to_name = serializers.CharField(source="reports_to.user.name", read_only=True, allow_null=True)

    class Meta:
        model = Membership
        fields = (
            "id",
            "user_id",
            "email",
            "name",
            "role",
            "team",
            "team_name",
            "devops_role",
            "reports_to",
            "reports_to_name",
            "is_team_lead",
            "created_at",
        )
        read_only_fields = ("id", "user_id", "email", "name", "team_name", "reports_to_name", "created_at")

    def validate_team(self, value):
        request = self.context.get("request")
        if value and request and value.organization_id != request.org.id:
            raise serializers.ValidationError("Team is not in this organization.")
        return value

    def validate_reports_to(self, value):
        request = self.context.get("request")
        if value and request and value.organization_id != request.org.id:
            raise serializers.ValidationError("Manager is not in this organization.")
        return value


class MeSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    email = serializers.EmailField()
    name = serializers.CharField()
    organization = OrganizationSerializer()
    role = serializers.CharField()
    team_id = serializers.UUIDField(allow_null=True)
    team_name = serializers.CharField(allow_null=True, allow_blank=True)
    devops_role = serializers.CharField(allow_blank=True)
    is_team_lead = serializers.BooleanField()


class InviteUserSerializer(serializers.Serializer):
    email = serializers.EmailField()
    name = serializers.CharField(max_length=200)
    role = serializers.ChoiceField(choices=Membership.Role.choices)

    def validate_email(self, value):
        return value.lower()


class PasswordChangeSerializer(serializers.Serializer):
    current_password = serializers.CharField()
    new_password = serializers.CharField(min_length=10)

    def validate(self, attrs):
        user = self.context["request"].user
        if not user.check_password(attrs["current_password"]):
            raise serializers.ValidationError({"current_password": "Incorrect password."})
        return attrs
