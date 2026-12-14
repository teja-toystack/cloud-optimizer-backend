from rest_framework.permissions import BasePermission


class HasOrg(BasePermission):
    def has_permission(self, request, view) -> bool:
        return bool(getattr(request, "org", None) and getattr(request, "membership", None))


class RolePermission(BasePermission):
    allowed_roles: tuple[str, ...] = ()

    def has_permission(self, request, view) -> bool:
        membership = getattr(request, "membership", None)
        return bool(membership and membership.role in self.allowed_roles)


class IsOwner(RolePermission):
    allowed_roles = ("owner",)


class IsOwnerOrAdmin(RolePermission):
    allowed_roles = ("owner", "admin")


class CanRunScans(RolePermission):
    allowed_roles = ("owner", "admin", "analyst")


class CanWriteRecommendations(RolePermission):
    allowed_roles = ("owner", "admin", "analyst")


class CanWriteTasks(RolePermission):
    allowed_roles = ("owner", "admin", "analyst")
