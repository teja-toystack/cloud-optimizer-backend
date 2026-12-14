import os

os.environ.setdefault("DJANGO_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("DJANGO_DEBUG", "true")
os.environ.setdefault("DJANGO_ALLOWED_HOSTS", "testserver,localhost")
os.environ.setdefault("BACKEND_PUBLIC_URL", "http://localhost:8000")
os.environ.setdefault("PORT", "8000")
os.environ.setdefault("GUNICORN_WORKERS", "1")
os.environ.setdefault("DATABASE_URL", "sqlite:///tmp/cloud-optimizer-test.sqlite3")
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault("CORS_ALLOWED_ORIGINS", "http://localhost:5173")
os.environ.setdefault("CSRF_TRUSTED_ORIGINS", "http://localhost:5173")
os.environ.setdefault("COOKIE_SECURE", "false")
os.environ.setdefault("COOKIE_SAMESITE", "Lax")
os.environ.setdefault("COOKIE_DOMAIN", "")
os.environ.setdefault("JWT_ACCESS_MINUTES", "15")
os.environ.setdefault("JWT_REFRESH_DAYS", "7")
os.environ.setdefault("JWT_REFRESH_COOKIE_NAME", "refresh_token")
os.environ.setdefault("FERNET_KEY", "sSosgi_ObnmmlNjUsOLpOeXFSxZBjKmgpY_puiC4lzA=")
os.environ.setdefault("PLATFORM_AWS_ACCOUNT_ID", "123456789012")
os.environ.setdefault("AWS_REGION", "ap-south-1")
os.environ.setdefault("AWS_USE_INSTANCE_CREDENTIALS", "true")
os.environ.setdefault("BEDROCK_REGION", "ap-south-1")
os.environ.setdefault("BEDROCK_MODEL_ID", "anthropic.claude-3-5-sonnet-20240620-v1:0")
os.environ.setdefault("ENABLED_PROVIDERS", "aws")

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.accounts.models import Membership, Organization

User = get_user_model()


@pytest.fixture(autouse=True)
def _locmem_cache(settings):
    settings.CACHES = {
        "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    }


@pytest.fixture
def org_a(db):
    return Organization.objects.create(name="Org A", reporting_currency="INR")


@pytest.fixture
def org_b(db):
    return Organization.objects.create(name="Org B", reporting_currency="USD")


@pytest.fixture
def user_a(db, org_a):
    user = User.objects.create_user(email="a@example.com", password="password-10-chars", name="User A")
    Membership.objects.create(user=user, organization=org_a, role=Membership.Role.OWNER)
    return user


@pytest.fixture
def user_b(db, org_b):
    user = User.objects.create_user(email="b@example.com", password="password-10-chars", name="User B")
    Membership.objects.create(user=user, organization=org_b, role=Membership.Role.OWNER)
    return user


@pytest.fixture
def auth_client_a(user_a):
    client = APIClient()
    resp = client.post("/api/auth/login/", {"email": user_a.email, "password": "password-10-chars"}, format="json")
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {resp.data['access']}")
    return client
