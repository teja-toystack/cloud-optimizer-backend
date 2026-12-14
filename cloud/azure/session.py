import logging

from azure.identity import ClientSecretCredential

logging.getLogger("azure.core.pipeline.policies.http_logging_policy").setLevel(logging.WARNING)
logging.getLogger("azure.identity").setLevel(logging.WARNING)


def client_credential(config: dict, secret: dict) -> ClientSecretCredential:
    tenant = config.get("tenant_id")
    client_id = config.get("client_id") or secret.get("client_id")
    client_secret = secret.get("client_secret")
    if not tenant or not client_id or not client_secret:
        raise RuntimeError("Azure tenant_id, client_id, and client_secret are required")
    return ClientSecretCredential(tenant_id=tenant, client_id=client_id, client_secret=client_secret)
