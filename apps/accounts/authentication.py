from rest_framework_simplejwt.authentication import JWTAuthentication

from .models import Membership


def attach_organization(request, user) -> None:
    request.org = None
    request.membership = None
    if user is None or not getattr(user, "is_authenticated", False):
        return
    org_id = request.headers.get("X-Org-ID")
    memberships = Membership.objects.select_related("organization", "team").filter(user=user)
    membership = memberships.filter(organization_id=org_id).first() if org_id else memberships.first()
    if membership:
        request.org = membership.organization
        request.membership = membership


class JWTOrgAuthentication(JWTAuthentication):
    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        attach_organization(request, user)
        return user, token
