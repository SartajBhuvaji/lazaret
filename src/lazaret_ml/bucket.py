"""The trusted bucket: where promoted models go. Only the promote step uses this module.

Two kinds:

- ``s3://bucket/prefix/``: every object is written once. Before uploading, the bucket
  must have versioning on and, when ``storage.require_object_lock`` is set, object lock
  with a default retention rule. Each object is written with ``If-None-Match: *``, so an
  existing object is never replaced, and with a SHA-256 checksum that S3 checks.
- ``file:///path/``: a folder, for local use and tests. No object lock, so it needs
  ``require_object_lock: false``. Files are created exclusively and never replaced.

Credentials come from ``AWS_ACCESS_KEY_ID`` / ``AWS_SECRET_ACCESS_KEY`` when set, else the
machine's own; with ``storage.promote_role_arn`` the role is assumed first.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
from pathlib import Path
from typing import Any, Protocol

from lazaret_ml.config import Secrets, StorageConfig

# Larger files go up in parts; S3 takes at most 5 GiB in one request.
SINGLE_PUT_MAX = 256 * 1024 * 1024
PART_SIZE = 64 * 1024 * 1024


class BucketError(Exception):
    """The bucket is unusable, refused a write, or already holds the target."""


class Bucket(Protocol):
    def describe(self) -> str:
        """Check the bucket is fit to hold promoted models; say what it is."""
        ...

    def has_any(self, prefix: str) -> bool: ...

    def put(self, key: str, path: Path, sha256: str) -> None: ...

    def url(self, key: str) -> str: ...


def _sha256_b64(hex_digest: str) -> str:
    return base64.b64encode(bytes.fromhex(hex_digest)).decode()


class FileBucket:
    def __init__(self, root: Path) -> None:
        self.root = root

    def describe(self) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        return f"folder {self.root} (no object lock)"

    def has_any(self, prefix: str) -> bool:
        folder = self.root / prefix
        return folder.exists() and any(folder.iterdir())

    def put(self, key: str, path: Path, sha256: str) -> None:
        target = self.root / key
        if self.root.resolve() not in target.resolve().parents:
            raise BucketError(f"{key} leaves the bucket folder")
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        try:
            with path.open("rb") as src, target.open("xb") as out:
                while chunk := src.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
        except FileExistsError:
            raise BucketError(f"{key} already exists; promoted files are never replaced") from None
        if digest.hexdigest() != sha256:
            raise BucketError(f"{key} changed while it was being copied")
        os.chmod(target, 0o444)

    def url(self, key: str) -> str:
        return self.root.resolve().as_uri().rstrip("/") + "/" + key


class S3Bucket:
    def __init__(
        self,
        client: Any,  # noqa: ANN401 - a boto3 client, untyped
        bucket: str,
        prefix: str,
        require_object_lock: bool,
    ) -> None:
        self.client = client
        self.bucket = bucket
        self.prefix = prefix
        self.require_object_lock = require_object_lock

    def describe(self) -> str:
        try:
            versioning = self.client.get_bucket_versioning(Bucket=self.bucket)
        except Exception as exc:  # botocore raises many types; any of them means unusable
            raise BucketError(f"cannot read bucket {self.bucket}: {_reason(exc)}") from None
        if versioning.get("Status") != "Enabled":
            raise BucketError(f"bucket {self.bucket} does not have versioning on")
        if not self.require_object_lock:
            return f"s3://{self.bucket}, versioned, object lock not required"
        try:
            lock = self.client.get_object_lock_configuration(Bucket=self.bucket)
        except Exception as exc:  # no configuration is an error response too
            raise BucketError(f"bucket {self.bucket} has no object lock: {_reason(exc)}") from None
        config = lock.get("ObjectLockConfiguration", {})
        retention = config.get("Rule", {}).get("DefaultRetention", {})
        if config.get("ObjectLockEnabled") != "Enabled" or not retention.get("Mode"):
            raise BucketError(
                f"bucket {self.bucket} needs object lock with a default retention rule"
            )
        period = retention.get("Days") or retention.get("Years")
        unit = "days" if retention.get("Days") else "years"
        return f"s3://{self.bucket}, versioned, object lock {retention['Mode']} {period} {unit}"

    def has_any(self, prefix: str) -> bool:
        try:
            found = self.client.list_objects_v2(
                Bucket=self.bucket, Prefix=self.prefix + prefix, MaxKeys=1
            )
        except Exception as exc:
            raise BucketError(f"cannot list the bucket: {_reason(exc)}") from None
        return bool(found.get("KeyCount"))

    def put(self, key: str, path: Path, sha256: str) -> None:
        full = self.prefix + key
        try:
            if path.stat().st_size <= SINGLE_PUT_MAX:
                with path.open("rb") as body:
                    self.client.put_object(
                        Bucket=self.bucket,
                        Key=full,
                        Body=body,
                        ChecksumSHA256=_sha256_b64(sha256),
                        IfNoneMatch="*",
                    )
            else:
                self._put_parts(full, path)
        except BucketError:
            raise
        except Exception as exc:
            if "PreconditionFailed" in _reason(exc):
                raise BucketError(
                    f"{key} already exists; promoted files are never replaced"
                ) from None
            raise BucketError(f"upload of {key} failed: {_reason(exc)}") from None

    def _put_parts(self, key: str, path: Path) -> None:
        upload = self.client.create_multipart_upload(
            Bucket=self.bucket, Key=key, ChecksumAlgorithm="SHA256"
        )
        upload_id = upload["UploadId"]
        parts = []
        try:
            with path.open("rb") as handle:
                number = 1
                while chunk := handle.read(PART_SIZE):
                    digest = base64.b64encode(hashlib.sha256(chunk).digest()).decode()
                    done = self.client.upload_part(
                        Bucket=self.bucket,
                        Key=key,
                        UploadId=upload_id,
                        PartNumber=number,
                        Body=chunk,
                        ChecksumSHA256=digest,
                    )
                    parts.append(
                        {"PartNumber": number, "ETag": done["ETag"], "ChecksumSHA256": digest}
                    )
                    number += 1
            self.client.complete_multipart_upload(
                Bucket=self.bucket,
                Key=key,
                UploadId=upload_id,
                MultipartUpload={"Parts": parts},
                IfNoneMatch="*",
            )
        except Exception:
            self.client.abort_multipart_upload(Bucket=self.bucket, Key=key, UploadId=upload_id)
            raise

    def url(self, key: str) -> str:
        return f"s3://{self.bucket}/{self.prefix}{key}"


def _reason(exc: Exception) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        error = response.get("Error", {})
        return f"{error.get('Code', type(exc).__name__)}: {error.get('Message', '')}".strip(": ")
    return type(exc).__name__


def file_path(url: str) -> Path:
    path = url[len("file://") :]
    if re.match(r"/[A-Za-z]:", path):
        path = path[1:]
    return Path(path)


def make_bucket(storage: StorageConfig, secrets: Secrets) -> Bucket:
    """The trusted bucket, with credentials. Raises BucketError on setup problems."""
    url = storage.trusted_bucket
    if url.startswith("file://"):
        return FileBucket(file_path(url))
    try:
        import boto3
    except ImportError:
        raise BucketError("boto3 is not installed; install lazaret-ml[promote]") from None
    bucket, _, prefix = url[len("s3://") :].partition("/")
    prefix = prefix if not prefix or prefix.endswith("/") else prefix + "/"
    keys: dict[str, str] = {}
    if secrets.is_set("AWS_ACCESS_KEY_ID") and secrets.is_set("AWS_SECRET_ACCESS_KEY"):
        keys = {
            "aws_access_key_id": secrets.get("AWS_ACCESS_KEY_ID") or "",
            "aws_secret_access_key": secrets.get("AWS_SECRET_ACCESS_KEY") or "",
        }
    try:
        session = boto3.Session(region_name=storage.region, **keys)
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
        client = session.client("s3")
    except Exception as exc:
        raise BucketError(f"cannot get credentials for the bucket: {_reason(exc)}") from None
    return S3Bucket(client, bucket, prefix, storage.require_object_lock)


def copy_file(source: Path, target: Path) -> str:
    """Copy a file, returning its sha256. Refuses links."""
    if source.is_symlink() or not source.is_file():
        raise BucketError(f"{source.name} is not a regular file")
    digest = hashlib.sha256()
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as src, target.open("xb") as out:
        while chunk := src.read(1024 * 1024):
            digest.update(chunk)
            out.write(chunk)
    return digest.hexdigest()
