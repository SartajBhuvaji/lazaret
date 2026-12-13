"""Shared test doubles. No network."""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from lazaret_ml.config import Config
from lazaret_ml.hub import Account, HubError, ModelInfo, RepoFile

NOW = datetime(2026, 12, 12, tzinfo=UTC)
COMMIT = "607a30d783dfa663caf39e06633721c8d4cfcd7e"
SHA = "c" * 64


def file(path: str) -> RepoFile:
    return RepoFile(path=path, size=10, blob_id="b", sha256=SHA if "." in path else None)


INFO = ModelInfo(
    repo_id="org/model",
    commit=COMMIT,
    author="org",
    created_at=NOW - timedelta(days=400),
    last_modified=NOW - timedelta(days=100),
    gated=False,
    disabled=False,
    private=False,
    license="mit",
    license_name=None,
    files=(
        file(".gitattributes"),
        file("README.md"),
        file("config.json"),
        file("tokenizer.json"),
        file("model.safetensors"),
    ),
    config={"model_type": "llama"},
)
ACCOUNT = Account(name="org", kind="user", created_at=NOW - timedelta(days=1000), num_models=12)

CONFIG = Config.model_validate(
    {
        "storage": {
            "trusted_bucket": "s3://b/models/",
            "quarantine_bucket": "s3://b/quarantine/",
            "region": "us-west-2",
        },
        "policy": {
            "allowed_formats": ["safetensors", "gguf", "pytorch-pickle"],
            "allowed_licenses": ["mit", "apache-2.0", "llama3"],
        },
    }
)


@dataclass
class FakeHub:
    info: ModelInfo | HubError = INFO
    account_: Account | HubError | None = ACCOUNT
    oldest: datetime | HubError | None = NOW - timedelta(days=900)
    calls: list[Any] = field(default_factory=list)

    def model_info(self, repo_id: str, revision: str) -> ModelInfo:
        self.calls.append(("model_info", repo_id, revision))
        if isinstance(self.info, HubError):
            raise self.info
        return self.info

    def account(self, name: str) -> Account | None:
        self.calls.append(("account", name))
        if isinstance(self.account_, HubError):
            raise self.account_
        return self.account_

    def oldest_model_created(self, author: str) -> datetime | None:
        self.calls.append(("oldest", author))
        if isinstance(self.oldest, HubError):
            raise self.oldest
        return self.oldest
