"""Read JSON secrets from AWS Secrets Manager at runtime.

Named app_secrets.py, not secrets.py, so it doesn't hide Python's own `secrets` module.

The value is cached per Lambda container, so a warm start doesn't call Secrets
Manager again ($0.05 per 10,000 calls; the main cost is $0.40 per secret per month).
Nothing here logs or returns the secret anywhere except to the caller.
"""

import json

_cache: dict[str, dict] = {}


def get_secret_json(secret_id: str, client=None) -> dict:
    """Return the secret's JSON value as a dict (fetched once per container)."""
    if secret_id in _cache:
        return _cache[secret_id]

    if client is None:
        import boto3

        client = boto3.client("secretsmanager")

    value = client.get_secret_value(SecretId=secret_id)["SecretString"]
    _cache[secret_id] = json.loads(value)
    return _cache[secret_id]


def clear_cache() -> None:
    """For tests, and if a secret is rotated while a container is warm."""
    _cache.clear()
