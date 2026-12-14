import json

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet() -> Fernet:
    return Fernet(settings.FERNET_KEY.encode() if isinstance(settings.FERNET_KEY, str) else settings.FERNET_KEY)


def encrypt_secret(payload: dict | None) -> bytes | None:
    if not payload:
        return None
    return _fernet().encrypt(json.dumps(payload).encode("utf-8"))


def decrypt_secret(blob: bytes | None) -> dict | None:
    if not blob:
        return None
    return json.loads(_fernet().decrypt(bytes(blob)).decode("utf-8"))
