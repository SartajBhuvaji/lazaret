"""Supported platforms, one module each.

Object stores for the trusted bucket (``storage.provider``):

- ``aws``: Amazon S3 (:mod:`lazaret_ml.providers.aws`), the default.
- ``digitalocean``: DigitalOcean Spaces (:mod:`lazaret_ml.providers.digitalocean`).

Models can also be promoted to a local folder (``file://``), with no provider.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from lazaret_ml.config import Secrets, StorageConfig
    from lazaret_ml.trust.bucket import Bucket

StoreProvider = Literal["aws", "digitalocean"]
STORE_PROVIDERS: tuple[StoreProvider, ...] = ("aws", "digitalocean")


def object_store(storage: StorageConfig, secrets: Secrets) -> Bucket:
    """The trusted bucket on the configured provider, with credentials."""
    if storage.provider == "digitalocean":
        from lazaret_ml.providers import digitalocean

        return digitalocean.object_store(storage, secrets)
    from lazaret_ml.providers import aws

    return aws.object_store(storage, secrets)


def read_client(provider: StoreProvider, region: str | None, secrets: Secrets) -> Any:  # noqa: ANN401
    """An S3 client for reading a promoted folder, for ``lazaret verify``."""
    if provider == "digitalocean":
        from lazaret_ml.providers import digitalocean

        return digitalocean.client(region, secrets)
    from lazaret_ml.providers import aws

    return aws.client(region, secrets)
