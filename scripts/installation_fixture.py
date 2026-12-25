"""Run the installed CLI with a tiny local GGUF in place of the model Hub."""

import hashlib
import os
import struct
from datetime import UTC, datetime

from lazaret_ml import cli
from lazaret_ml.hub.client import Account, ModelInfo, RepoFile


def string(value: bytes) -> bytes:
    return struct.pack("<Q", len(value)) + value


def gguf() -> bytes:
    header = b"GGUF" + struct.pack("<IQQ", 3, 1, 1)
    header += string(b"general.architecture") + struct.pack("<I", 8) + string(b"llama")
    header += string(b"output.weight") + struct.pack("<IQQIQ", 2, 8, 8, 0, 0)
    return header + bytes(-len(header) % 32) + struct.pack("<64f", *range(-32, 32))


DATA = gguf()
CREATED = datetime(2020, 1, 1, tzinfo=UTC)


class LocalHub:
    def model_info(self, repo_id: str, revision: str) -> ModelInfo:
        file = RepoFile("model.gguf", len(DATA), "a" * 40, hashlib.sha256(DATA).hexdigest())
        return ModelInfo(
            repo_id=repo_id,
            commit="b" * 40,
            author="fixture",
            created_at=CREATED,
            last_modified=CREATED,
            gated=True,
            disabled=False,
            private=False,
            license="mit",
            license_name=None,
            files=(file,),
        )

    def account(self, name: str) -> Account:
        return Account(name, "org", CREATED, 10)

    def oldest_model_created(self, author: str) -> datetime:
        return CREATED

    def signed_url(self, repo_id: str, commit: str, path: str) -> None:
        return None

    def fetch_small(
        self, repo_id: str, commit: str, path: str, max_bytes: int, lfs_sha256: str | None = None
    ) -> bytes:
        if path != "model.gguf" or len(DATA) > max_bytes:
            raise ValueError(path)
        return DATA

    def fetch_head(
        self, repo_id: str, commit: str, path: str, size: int, lfs_sha256: str | None = None
    ) -> bytes:
        return self.fetch_small(repo_id, commit, path, len(DATA), lfs_sha256)[:size]


if __name__ == "__main__":
    os.environ["HF_TOKEN"] = "fixture-only"  # noqa: S105 - LocalHub never connects to the Hub
    cli._hub = lambda settings: LocalHub()
    cli.app(prog_name="lazaret")
