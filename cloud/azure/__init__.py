__all__ = ["AzureProvider"]


def __getattr__(name: str):
    if name == "AzureProvider":
        from .provider import AzureProvider

        return AzureProvider
    raise AttributeError(name)
