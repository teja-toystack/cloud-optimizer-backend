from django.conf import settings


def set_refresh_cookie(response, refresh_token: str) -> None:
    kwargs = {
        "httponly": True,
        "secure": settings.COOKIE_SECURE,
        "samesite": settings.COOKIE_SAMESITE,
        "max_age": settings.JWT_REFRESH_DAYS * 24 * 60 * 60,
        "path": "/api/auth/",
    }
    if settings.COOKIE_DOMAIN:
        kwargs["domain"] = settings.COOKIE_DOMAIN
    response.set_cookie(settings.JWT_REFRESH_COOKIE_NAME, refresh_token, **kwargs)


def clear_refresh_cookie(response) -> None:
    kwargs = {"path": "/api/auth/"}
    if settings.COOKIE_DOMAIN:
        kwargs["domain"] = settings.COOKIE_DOMAIN
    response.delete_cookie(settings.JWT_REFRESH_COOKIE_NAME, **kwargs)
