"""Amazon S3 as the trusted bucket.

S3 enforces write-once itself: versioning, object lock with a default retention rule,
``If-None-Match: *`` on every write, and a bucket policy that refuses other writes (see
:class:`lazaret_ml.trust.bucket.S3Bucket`). SHA-256 checksums are checked by S3 on upload
and read back with ``HeadObject``.

Credentials come from ``AWS_ACCESS_KEY_ID`` / ``AWS_SECRET_ACCESS_KEY`` when set, else the
machine's own (an instance role, a profile); with ``storage.promote_role_arn`` the role is
assumed first.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from lazaret_ml.trust.bucket import BucketError, S3Bucket, bucket_and_prefix, reason

if TYPE_CHECKING:
    from lazaret_ml.config import Secrets, StorageConfig


def _keys(secrets: Secrets) -> dict[str, str]:
    if secrets.is_set("AWS_ACCESS_KEY_ID") and secrets.is_set("AWS_SECRET_ACCESS_KEY"):
        return {
            "aws_access_key_id": secrets.get("AWS_ACCESS_KEY_ID") or "",
            "aws_secret_access_key": secrets.get("AWS_SECRET_ACCESS_KEY") or "",
        }
    return {}


def _boto3() -> Any:  # noqa: ANN401 - boto3 is untyped
    try:
        import boto3
    except ImportError:
        raise BucketError("boto3 is not installed; install lazaret-ml[promote]") from None
    return boto3


def client(region: str | None, secrets: Secrets) -> Any:  # noqa: ANN401
    """A plain S3 client: the given keys, else the machine's credentials."""
    boto3 = _boto3()
    try:
        return boto3.Session(region_name=region, **_keys(secrets)).client("s3")
    except Exception as exc:
        raise BucketError(f"cannot open S3: {reason(exc)}") from None


def object_store(storage: StorageConfig, secrets: Secrets) -> S3Bucket:
    boto3 = _boto3()
    bucket, prefix = bucket_and_prefix(storage.trusted_bucket)
    try:
        session = boto3.Session(region_name=storage.region, **_keys(secrets))
        if storage.promote_role_arn:
            creds = session.client("sts").assume_role(
                RoleArn=storage.promote_role_arn, RoleSessionName="lazaret-promote"
            )["Credentials"]
            session = boto3.Session(
                region_name=storage.region,
                aws_access_key_id=creds["AccessKeyId"],
                aws_secret_access_key=creds["SecretAccessKey"],
                aws_session_token=creds["SessionToken"],
            )
        s3 = session.client("s3")
    except Exception as exc:
        raise BucketError(f"cannot get credentials for the bucket: {reason(exc)}") from None
    return S3Bucket(s3, bucket, prefix, storage.require_object_lock)
