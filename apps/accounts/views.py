import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.audit.models import AuditLog

from .cookies import clear_refresh_cookie, set_refresh_cookie
from .models import Membership, Organization
from .permissions import HasOrg, IsOwnerOrAdmin
from .serializers import (
    InviteUserSerializer,
    LoginSerializer,
    MeSerializer,
    MembershipSerializer,
    OrganizationSerializer,
    PasswordChangeSerializer,
)

User = get_user_model()


@api_view(["GET"])
@permission_classes([AllowAny])
@throttle_classes([])
def health(_request):
    return Response({"status": "ok"})


class LoginView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request, *args, **kwargs):
        serializer = LoginSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.validated_data["user"]
        refresh = RefreshToken.for_user(user)
        raw_refresh = str(refresh)
        response = Response({"access": str(refresh.access_token), "refresh": raw_refresh})
        set_refresh_cookie(response, raw_refresh)
        org = None
        membership = user.memberships.select_related("organization").first()
        if membership:
            org = membership.organization
        AuditLog.objects.create(
            organization=org,
            user=user,
            action="login.succeeded",
            ip_address=request.META.get("REMOTE_ADDR"),
            details={"email": user.email},
        )
        return response


class RefreshView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    def post(self, request, *args, **kwargs):
        raw = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME) or request.data.get("refresh")
        if not raw:
            return Response({"detail": "Refresh token missing."}, status=status.HTTP_401_UNAUTHORIZED)
        try:
            token = RefreshToken(raw)
            new_refresh = str(token)
            access = str(token.access_token)
            if settings.SIMPLE_JWT.get("ROTATE_REFRESH_TOKENS"):
                token.blacklist()
                user = User.objects.get(id=token["user_id"])
                rotated = RefreshToken.for_user(user)
                new_refresh = str(rotated)
                access = str(rotated.access_token)
        except (TokenError, User.DoesNotExist):
            response = Response({"detail": "Invalid refresh token."}, status=status.HTTP_401_UNAUTHORIZED)
            clear_refresh_cookie(response)
            return response
        response = Response({"access": access, "refresh": new_refresh})
        set_refresh_cookie(response, new_refresh)
        return response


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout(request):
    raw = request.COOKIES.get(settings.JWT_REFRESH_COOKIE_NAME) or request.data.get("refresh")
    if raw:
        try:
            RefreshToken(raw).blacklist()
        except TokenError:
            pass
    response = Response({"detail": "Logged out."})
    clear_refresh_cookie(response)
    return response


@api_view(["GET"])
@permission_classes([IsAuthenticated, HasOrg])
def me(request):
    membership = request.membership
    data = {
        "id": request.user.id,
        "email": request.user.email,
        "name": request.user.name,
        "organization": request.org,
        "role": membership.role,
        "team_id": membership.team_id,
        "team_name": membership.team.name if membership.team_id else None,
        "devops_role": membership.devops_role or "",
        "is_team_lead": membership.is_team_lead,
    }
    return Response(MeSerializer(data).data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def change_password(request):
    serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
    serializer.is_valid(raise_exception=True)
    request.user.set_password(serializer.validated_data["new_password"])
    request.user.save(update_fields=["password"])
    return Response({"detail": "Password updated."})


class OrganizationView(viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated, HasOrg]
    serializer_class = OrganizationSerializer
    queryset = Organization.objects.none()

    @action(detail=False, methods=["get", "patch"], url_path="current")
    def current(self, request):
        if request.method == "GET":
            return Response(self.get_serializer(request.org).data)
        if request.membership.role not in (Membership.Role.OWNER, Membership.Role.ADMIN):
            return Response({"detail": "Not allowed."}, status=status.HTTP_403_FORBIDDEN)
        serializer = self.get_serializer(request.org, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)


class UserViewSet(viewsets.ModelViewSet):
    serializer_class = MembershipSerializer
    permission_classes = [IsAuthenticated, HasOrg, IsOwnerOrAdmin]
    http_method_names = ["get", "post", "patch", "delete"]

    def get_queryset(self):
        return Membership.objects.filter(organization=self.request.org).select_related(
            "user", "team", "reports_to", "reports_to__user"
        )

    def create(self, request, *args, **kwargs):
        serializer = InviteUserSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]
        name = serializer.validated_data["name"]
        role = serializer.validated_data["role"]
        if role == Membership.Role.OWNER and request.membership.role != Membership.Role.OWNER:
            return Response({"detail": "Only an owner can invite another owner."}, status=403)

        temp_password = secrets.token_urlsafe(16)
        with transaction.atomic():
            user, created = User.objects.get_or_create(email=email, defaults={"name": name})
            if created:
                user.set_password(temp_password)
                user.save()
            membership, membership_created = Membership.objects.get_or_create(
                user=user,
                organization=request.org,
                defaults={"role": role},
            )
            if not membership_created:
                return Response({"detail": "User is already a member."}, status=400)
            AuditLog.objects.create(
                organization=request.org,
                user=request.user,
                action="user.invited",
                target=str(user.id),
                details={"email": email, "role": role},
            )
        payload = MembershipSerializer(membership).data
        if created:
            payload["temporary_password"] = temp_password
        return Response(payload, status=status.HTTP_201_CREATED)

    def perform_update(self, serializer):
        if (
            serializer.validated_data.get("role") == Membership.Role.OWNER
            and self.request.membership.role != Membership.Role.OWNER
        ):
            raise PermissionError
        serializer.save()
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="user.role_changed",
            target=str(serializer.instance.user_id),
            details={"role": serializer.instance.role},
        )

    def perform_destroy(self, instance):
        if instance.role == Membership.Role.OWNER and self.request.membership.role != Membership.Role.OWNER:
            raise PermissionError
        AuditLog.objects.create(
            organization=self.request.org,
            user=self.request.user,
            action="user.removed",
            target=str(instance.user_id),
            details={"email": instance.user.email},
        )
        instance.delete()
