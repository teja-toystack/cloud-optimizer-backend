from rest_framework.throttling import AnonRateThrottle, UserRateThrottle


class FailOpenAnonRateThrottle(AnonRateThrottle):
    """Allow the request if Redis (or any cache backend) is down."""

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:
            return True


class FailOpenUserRateThrottle(UserRateThrottle):
    """Allow the request if Redis (or any cache backend) is down."""

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:
            return True
