"""Shared test doubles. No network."""

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from lazaret_ml.config import Config
from lazaret_ml.hub import Account, HubError, ModelInfo, RepoFile
from lazaret_ml.sandbox import SandboxSetupError, TaskOutput

NOW = datetime(2026, 12, 12, tzinfo=UTC)
COMMIT = "607a30d783dfa663caf39e06633721c8d4cfcd7e"


def git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


def content(path: str) -> bytes:
    """What the fake Hub serves for a file."""
    return f"content of {path}".encode()


def sha256_of(path: str) -> str:
    return hashlib.sha256(content(path)).hexdigest()


def file(path: str) -> RepoFile:
    """A Hub listing entry whose hashes match :func:`content`. Weights are LFS files."""
    data = content(path)
    lfs = path.endswith((".safetensors", ".gguf", ".bin", ".onnx", ".h5"))
    return RepoFile(
        path=path,
        size=len(data),
        blob_id=git_blob(b"lfs pointer") if lfs else git_blob(data),
        sha256=sha256_of(path) if lfs else None,
    )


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
    # For gated models: path -> signed link (None: no link), and host-fetched bytes.
    signed: dict[str, str | None] = field(default_factory=dict)
    small: dict[str, bytes] = field(default_factory=dict)
    link_error: HubError | None = None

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

    def signed_url(self, repo_id: str, commit: str, path: str) -> str | None:
        self.calls.append(("signed_url", path))
        if self.link_error is not None:
            raise self.link_error
        return self.signed.get(path, f"https://us.aws.cdn.hf.co/x/{path}?sig=1")

    def fetch_small(self, repo_id: str, commit: str, path: str, max_bytes: int) -> bytes:
        self.calls.append(("fetch_small", path))
        if path not in self.small:
            raise HubError("not_found", f"{path} not found")
        return self.small[path]


SELFTEST_OK = {
    "task": "selftest",
    "ok": True,
    "checks": [
        {"name": "gvisor", "ok": True, "detail": "kernel 4.19.0-gvisor"},
        {"name": "not-root", "ok": True, "detail": "uid 1000"},
    ],
}
HUB_LOG = [{"host": "huggingface.co", "port": 443, "allowed": True, "reason": "allowed"}]


@dataclass
class FakeSandbox:
    """Writes ``contents`` into quarantine as if the worker had downloaded them."""

    contents: dict[str, bytes] = field(default_factory=dict)
    setup_error: str | None = None
    selftest: dict[str, Any] = field(default_factory=lambda: SELFTEST_OK)
    proxy_log: list[dict[str, Any]] = field(default_factory=lambda: list(HUB_LOG))
    extra_files: dict[str, bytes] = field(default_factory=dict)
    jobs: list[dict[str, Any]] = field(default_factory=list)

    def describe(self) -> str:
        if self.setup_error:
            raise SandboxSetupError(self.setup_error)
        return "fake sandbox"

    def run_task(self, job: dict[str, Any], quarantine: Path, egress: bool) -> TaskOutput:
        self.jobs.append(job)
        if job["task"] == "selftest":
            return TaskOutput(self.selftest)
        results = []
        for spec in job["files"]:
            path = quarantine / "files" / spec["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            if spec["path"] in self.contents:
                path.write_bytes(self.contents[spec["path"]])
                results.append({"path": spec["path"], "ok": True})
            else:
                results.append({"path": spec["path"], "ok": False, "error": "HTTP 404"})
        for rel, data in self.extra_files.items():
            (quarantine / rel).parent.mkdir(parents=True, exist_ok=True)
            (quarantine / rel).write_bytes(data)
        ok = all(r["ok"] for r in results)
        return TaskOutput({"task": "download", "ok": ok, "files": results}, None, self.proxy_log)
