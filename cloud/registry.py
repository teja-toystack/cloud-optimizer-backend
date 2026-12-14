from django.conf import settings

from cloud.base import CloudProvider
from cloud.secrets import decrypt_secret


def _all_providers() -> dict[str, type[CloudProvider]]:
    from cloud.aws.provider import AWSProvider
    from cloud.azure.provider import AzureProvider

    return {
        AWSProvider.key: AWSProvider,
        AzureProvider.key: AzureProvider,
    }


def enabled_provider_classes() -> dict[str, type[CloudProvider]]:
    return {key: cls for key, cls in _all_providers().items() if key in settings.ENABLED_PROVIDERS}


def get_provider_class(key: str) -> type[CloudProvider]:
    enabled = enabled_provider_classes()
    if key not in enabled:
        raise KeyError(f"Provider {key} is not enabled")
    return enabled[key]


def build_provider(account) -> CloudProvider:
    cls = get_provider_class(account.provider)
    secret = decrypt_secret(account.secret_encrypted)
    config = {**account.config, "external_id": account.external_id}
    return cls(account_config=config, secret=secret)
