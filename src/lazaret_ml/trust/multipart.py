"""Authenticated S3 upload receipts, independent of the pipeline's state revision."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lazaret_ml.runs import RunStateError, RunStore, _FileLock, _write_atomic


@dataclass(frozen=True)
class Uploads:
    store: RunStore
    run_id: str
    region: str

    def checkpoint(self, key: str) -> Path:
        name = hashlib.sha256(key.encode()).hexdigest()
        return self.store.path(self.run_id).parent / f"s3-{name}.jsonl"

    @contextmanager
    def locked(self, bucket: str, key: str, sha256: str, part_size: int) -> Iterator[Journal]:
        # An upload may outlive the process. Never hold the decision lock over S3 calls.
        root = self.store.path(self.run_id).parent
        path = self.checkpoint(key)
        lock = root / "s3-upload.lock"
        if path.is_symlink() or lock.is_symlink():
            raise RunStateError("linked S3 checkpoint or lock")
        with _FileLock(lock, timeout=0):
            yield Journal(self, path, bucket, key, sha256, part_size)


class Journal:
    def __init__(
        self, uploads: Uploads, path: Path, bucket: str, key: str, sha256: str, part_size: int
    ) -> None:
        self.store = uploads.store
        self.path = path
        self.scope = json.dumps(
            ["lazaret-s3-v1", uploads.run_id, uploads.region, bucket, key, sha256, part_size]
        ).encode()
        self.upload_id = ""
        self.parts: dict[int, dict[str, Any]] = {}

    def _tag(self, data: bytes) -> str:
        return self.store._mac(self.scope + b"\0" + self.upload_id.encode() + b"\0" + data)

    def _record(self, value: object) -> bytes:
        data = json.dumps(value, separators=(",", ":")).encode()
        return self._tag(data).encode() + b" " + data + b"\n"

    def _read(self, line: bytes) -> object:
        tag, _, data = line.rstrip(b"\n").partition(b" ")
        if not hmac.compare_digest(tag, self._tag(data).encode()):
            raise RunStateError("S3 checkpoint does not match this upload")
        return json.loads(data)

    def load(self, *, repair: bool = True) -> None:
        if not self.path.exists():
            return
        with self.path.open("r+b" if repair else "rb") as stream:
            upload_id = self._read(stream.readline())
            if not isinstance(upload_id, str) or not upload_id:
                raise RunStateError("invalid S3 upload ID")
            self.upload_id = upload_id
            while True:
                offset = stream.tell()
                line = stream.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):
                    # A crash during the last append costs at most that part.
                    if repair:
                        stream.truncate(offset)
                    break
                part = self._read(line)
                if not isinstance(part, dict):
                    raise RunStateError("invalid S3 part receipt")
                self.parts[part["PartNumber"]] = part

    def start(self, upload_id: str) -> None:
        self.upload_id = ""
        _write_atomic(self.path, self._record(upload_id))
        self.upload_id = upload_id
        self.parts.clear()

    def save(self, part: dict[str, Any]) -> None:
        with self.path.open("ab") as stream:
            stream.write(self._record(part))
            stream.flush()
            os.fsync(stream.fileno())

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)

    def _proof(self, size: int, checksum: str) -> bytes:
        # The scope includes the planned whole-file SHA-256. This record survives
        # completion and does not depend on the temporary upload ID.
        data = json.dumps([size, checksum]).encode()
        return self.store._mac(b"s3-object-v1\0" + self.scope + b"\0" + data).encode()

    def remember(self, size: int, checksum: str) -> None:
        _write_atomic(self.path.with_suffix(".proof"), self._proof(size, checksum))

    def confirms(self, size: int, checksum: str) -> bool | None:
        path = self.path.with_suffix(".proof")
        if path.is_symlink():
            raise RunStateError("linked S3 object proof")
        expected = self._proof(size, checksum)
        try:
            with path.open("rb") as stream:
                return hmac.compare_digest(stream.read(len(expected) + 1), expected)
        except FileNotFoundError:
            return None


def remote_parts(client: Any, bucket: str, key: str, upload_id: str) -> dict[int, dict[str, Any]]:  # noqa: ANN401
    """List only for comparison. Completion uses the publisher's own receipts."""
    parts: dict[int, dict[str, Any]] = {}
    marker = 0
    while True:
        extra = {"PartNumberMarker": marker} if marker else {}
        page = client.list_parts(Bucket=bucket, Key=key, UploadId=upload_id, **extra)
        for part in page.get("Parts", []):
            number = part["PartNumber"]
            if not marker < number <= 10000 or number in parts:
                raise RunStateError("invalid S3 part listing")
            parts[number] = part
        if not page.get("IsTruncated"):
            return parts
        following = page["NextPartNumberMarker"]
        if not marker < following <= 10000:
            raise RunStateError("invalid S3 part marker")
        marker = following
