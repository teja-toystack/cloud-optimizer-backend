from django.utils.deprecation import MiddlewareMixin

from .authentication import attach_organization


class OrganizationMiddleware(MiddlewareMixin):
    def process_request(self, request):
        request.org = None
        request.membership = None
        return None

    def process_view(self, request, view_func, view_args, view_kwargs):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and getattr(request, "org", None) is None:
            attach_organization(request, user)
        return None
