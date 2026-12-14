import os
import ssl
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
env_file = BASE_DIR / ".env"
if env_file.exists():
    environ.Env.read_env(str(env_file))


def require(name: str) -> str:
    value = os.environ.get(name)
    if value is None or value == "":
        raise ImproperlyConfigured(
            f"Missing required environment variable {name}. "
            "Supply it at runtime. This project does not use built-in defaults."
        )
    return value

SECRET_KEY = require("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG")
ALLOWED_HOSTS = [h.strip() for h in require("DJANGO_ALLOWED_HOSTS").split(",") if h.strip()]
BACKEND_PUBLIC_URL = require("BACKEND_PUBLIC_URL").rstrip("/")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "django_celery_beat",
    "axes",
    "apps.accounts",
    "apps.providers",
    "apps.clusters",
    "apps.inventory",
    "apps.costs",
    "apps.ownership",
    "apps.recommendations",
    "apps.ai",
    "apps.audit",
    "apps.tasks",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.OrganizationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    }
]

DATABASES = {"default": env.db("DATABASE_URL")}
if DATABASES["default"].get("ENGINE", "").endswith("postgresql") or DATABASES["default"].get(
    "ENGINE", ""
).endswith("psycopg"):
    DATABASES["default"].setdefault("OPTIONS", {})

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REDIS_URL = require("REDIS_URL")
_redis_parts = urlsplit(REDIS_URL)
_redis_cache_url = urlunsplit((_redis_parts.scheme, _redis_parts.netloc, _redis_parts.path, "", ""))
_redis_cache_options = {}
if REDIS_URL.startswith("rediss://"):
    _redis_cache_options["ssl_cert_reqs"] = "none"

_redis_cache_options.update(
    {
        "socket_connect_timeout": 2,
        "socket_timeout": 2,
        "health_check_interval": 30,
    }
)

if DEBUG:
    # Local run still uses Redis for Celery. Throttle/cache must not 500 the API
    # when the remote broker drops idle SSL connections.
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "mco-dev",
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": _redis_cache_url,
            "OPTIONS": _redis_cache_options,
        }
    }

CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
if REDIS_URL.startswith("rediss://"):
    CELERY_BROKER_USE_SSL = {"ssl_cert_reqs": ssl.CERT_NONE}
    CELERY_REDIS_BACKEND_USE_SSL = {"ssl_cert_reqs": ssl.CERT_NONE}
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = "UTC"
CELERY_TASK_TRACK_STARTED = False
CELERY_TASK_IGNORE_RESULT = True
CELERY_TASK_STORE_EAGER_RESULT = False
CELERY_RESULT_EXPIRES = 300
CELERY_TASK_TIME_LIMIT = 60 * 60
CELERY_TASK_SOFT_TIME_LIMIT = 55 * 60
CELERY_TASK_DEFAULT_QUEUE = "default"
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_WORKER_ENABLE_REMOTE_CONTROL = False
CELERY_WORKER_SEND_TASK_EVENTS = False
CELERY_WORKER_HIJACK_ROOT_LOGGER = False
CELERY_BROKER_POOL_LIMIT = 2
CELERY_BROKER_HEARTBEAT = 0
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_BROKER_TRANSPORT_OPTIONS = {
    "visibility_timeout": 3600,
    "socket_timeout": 5,
    "socket_connect_timeout": 2,
    "retry_on_timeout": True,
}
CELERY_TASK_ROUTES = {
    "apps.inventory.tasks.*": {"queue": "scans"},
    "apps.ai.tasks.*": {"queue": "ai"},
}
RUN_SCANS_IN_WEB = env.bool("RUN_SCANS_IN_WEB", default=False)

CORS_ALLOWED_ORIGINS = [o.strip() for o in require("CORS_ALLOWED_ORIGINS").split(",") if o.strip()]
CORS_ALLOW_CREDENTIALS = True
CSRF_TRUSTED_ORIGINS = [o.strip() for o in require("CSRF_TRUSTED_ORIGINS").split(",") if o.strip()]

COOKIE_SECURE = env.bool("COOKIE_SECURE")
COOKIE_SAMESITE = require("COOKIE_SAMESITE")
if "COOKIE_DOMAIN" not in os.environ:
    raise ImproperlyConfigured(
        "Missing required environment variable COOKIE_DOMAIN. "
        "Set it to empty for host-only cookies."
    )
COOKIE_DOMAIN = os.environ["COOKIE_DOMAIN"]
JWT_ACCESS_MINUTES = env.int("JWT_ACCESS_MINUTES")
JWT_REFRESH_DAYS = env.int("JWT_REFRESH_DAYS")
JWT_REFRESH_COOKIE_NAME = require("JWT_REFRESH_COOKIE_NAME")

if COOKIE_SAMESITE not in {"Lax", "Strict", "None"}:
    raise ImproperlyConfigured("COOKIE_SAMESITE must be Lax, Strict, or None")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.accounts.authentication.JWTOrgAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": (
        "apps.accounts.throttling.FailOpenAnonRateThrottle",
        "apps.accounts.throttling.FailOpenUserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {"anon": "30/min", "user": "120/min"},
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=JWT_ACCESS_MINUTES),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=JWT_REFRESH_DAYS),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "MultiCloudOps API",
    "DESCRIPTION": "Multi-cloud inventory and cost-optimization API",
    "VERSION": "0.1.0",
}

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AXES_FAILURE_LIMIT = 8
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = ["username"]
AXES_RESET_ON_SUCCESS = True

FERNET_KEY = require("FERNET_KEY")
PLATFORM_AWS_ACCOUNT_ID = require("PLATFORM_AWS_ACCOUNT_ID")
AWS_REGION = require("AWS_REGION")
AWS_USE_INSTANCE_CREDENTIALS = env.bool("AWS_USE_INSTANCE_CREDENTIALS")
if AWS_USE_INSTANCE_CREDENTIALS:
    AWS_ACCESS_KEY_ID = ""
    AWS_SECRET_ACCESS_KEY = ""
else:
    AWS_ACCESS_KEY_ID = require("AWS_ACCESS_KEY_ID")
    AWS_SECRET_ACCESS_KEY = require("AWS_SECRET_ACCESS_KEY")

BEDROCK_REGION = require("BEDROCK_REGION")
BEDROCK_MODEL_ID = require("BEDROCK_MODEL_ID")

# Optional. Only the cluster tagged toystack-selfhosted-cluster reads this table.
DYNAMO_TABLE = os.environ.get("DYNAMO_TABLE", "").strip()
AWS_REGION_DYNAMO = os.environ.get("AWS_REGION_DYNAMO", "").strip()
AWS_ACCESS_KEY_ID_DYANMOLOGS = os.environ.get("AWS_ACCESS_KEY_ID_DYANMOLOGS", "").strip()
AWS_SECRET_ACCESS_KEY_DYANMOLOGS = os.environ.get("AWS_SECRET_ACCESS_KEY_DYANMOLOGS", "").strip()
TOYSTACK_SELFHOSTED_CLUSTER_TAG = os.environ.get(
    "TOYSTACK_SELFHOSTED_CLUSTER_TAG", "toystack-selfhosted-cluster"
).strip() or "toystack-selfhosted-cluster"


def _providers_from_env_file() -> str | None:
    """Last ENABLED_PROVIDERS in .env wins. Shell may still hold an old aws-only value."""
    if not env_file.exists():
        return None
    found = None
    for raw in env_file.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key.strip() == "ENABLED_PROVIDERS":
            found = value.strip().strip('"').strip("'")
    return found


ENABLED_PROVIDERS = [
    p.strip()
    for p in (_providers_from_env_file() or require("ENABLED_PROVIDERS")).split(",")
    if p.strip()
]

SESSION_COOKIE_SECURE = COOKIE_SECURE
CSRF_COOKIE_SECURE = COOKIE_SECURE
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
