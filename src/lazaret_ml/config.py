"""Configuration: ``lazaret.yaml`` for settings, the environment or ``.env`` for secrets.

Secrets never come from the YAML file. A key or value in the YAML that looks like a
secret is an error, so a token pasted into the wrong file is caught before it is used.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import yaml
from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    IPvAnyAddress,
    ValidationError,
    model_validator,
)

from lazaret_ml.providers import StoreProvider

DEFAULT_CONFIG_PATH = Path("lazaret.yaml")
DEFAULT_ENV_FILE = Path(".env")

# The only secrets Lazaret reads. Anything else in the environment is ignored.
SECRET_NAMES = (
    "HF_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "SPACES_ACCESS_KEY_ID",
    "SPACES_SECRET_ACCESS_KEY",
    "REVIEW_MODEL_API_KEY",
    "LAZARET_SIGNING_KEY_PASSWORD",
    "LAZARET_STATE_KEY",
)

Format = Literal["safetensors", "gguf", "pytorch-pickle"]

_SECRET_KEY = re.compile(r"token|secret|password|passwd|api_?key|access_?key|private_?key", re.I)
_SECRET_VALUE = re.compile(
    r"\bhf_[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY"
)


class ConfigError(Exception):
    """The configuration is missing, unreadable or invalid."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StorageConfig(_Strict):
    trusted_bucket: str
    quarantine_bucket: str
    region: str
    provider: StoreProvider = "aws"
    promote_role_arn: str | None = None
    require_object_lock: bool = True

    @model_validator(mode="after")
    def _check_buckets(self) -> StorageConfig:
        trusted = _bucket_prefix(self.trusted_bucket, "trusted_bucket")
        quarantine = _bucket_prefix(self.quarantine_bucket, "quarantine_bucket")
        if trusted.startswith(quarantine) or quarantine.startswith(trusted):
            raise ValueError("trusted_bucket and quarantine_bucket must not overlap")
        if trusted.startswith("file://") and self.require_object_lock:
            raise ValueError(
                "a file:// trusted_bucket has no object lock; set require_object_lock: false"
            )
        if self.provider == "digitalocean":
            if self.require_object_lock:
                raise ValueError(
                    "DigitalOcean Spaces has no object lock; set require_object_lock: false"
                )
            if self.promote_role_arn:
                raise ValueError("DigitalOcean Spaces has no roles; remove promote_role_arn")
        return self


class PolicyConfig(_Strict):
    allowed_formats: list[Format] = Field(min_length=1)
    allowed_licenses: list[str] = Field(min_length=1)
    # Accounts, namespaces and repos younger than this get a warning.
    recent_days: int = Field(default=30, ge=0)


class ApprovalsConfig(_Strict):
    required: int = Field(default=1, ge=1)
    approvers: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _enough_approvers(self) -> ApprovalsConfig:
        if self.approvers and len(self.approvers) < self.required:
            raise ValueError(
                f"{self.required} approvals required but only {len(self.approvers)} approvers listed"
            )
        return self


class ScanConfig(_Strict):
    # Also download and scan other runtimes' copies of the weights (never promoted).
    left_out_files: bool = True
    # Left-out files larger than this are not downloaded, and are marked "not scanned".
    left_out_max_gb: float = Field(default=20, ge=0)


class WeightDiffConfig(_Strict):
    # Bases larger than this are not downloaded: the diff is "not applicable", a warning.
    max_base_gb: float = Field(default=80, gt=0)


class TemplateConfig(_Strict):
    # A text file of approved template sha256 hashes, one per line ('#' starts a comment).
    allowlist: Path | None = None


class SandboxConfig(_Strict):
    # Docker image for sandboxed work. Unset: the image this release published to
    # ghcr.io, pinned by digest (`lazaret sandbox pull`), or for a source checkout the
    # local build (`lazaret sandbox build`).
    image: str | None = None
    memory_gb: float = Field(default=4, gt=0)
    cpus: float = Field(default=2, gt=0)
    timeout_minutes: int = Field(default=120, ge=1)
    # DNS servers for the egress proxy. Unset: the host's own, as Docker would use.
    dns: list[IPvAnyAddress] | None = None
    # gVisor trace config for the monitored runtime; it names the socket Lazaret
    # listens on. Installed by scripts/setup-wsl-sandbox.sh.
    monitor_config: Path = Path("/etc/lazaret/gvisor-trace.json")


class SigningConfig(_Strict):
    # key: an elliptic-curve private key in PEM (encrypted keys read their password
    # from LAZARET_SIGNING_KEY_PASSWORD). sigstore: keyless, with ambient OIDC
    # credentials such as a CI job's.
    method: Literal["key", "sigstore"] = "key"
    key_file: Path | None = None
    # For checking the signature before upload. With method key, derived from
    # key_file when unset. With sigstore, the expected signer and its issuer.
    public_key_file: Path | None = None
    identity: str | None = None
    oidc_issuer: str | None = None


class Config(_Strict):
    storage: StorageConfig
    policy: PolicyConfig
    approvals: ApprovalsConfig = ApprovalsConfig()
    scan: ScanConfig = ScanConfig()
    weight_diff: WeightDiffConfig = WeightDiffConfig()
    templates: TemplateConfig = TemplateConfig()
    sandbox: SandboxConfig = SandboxConfig()
    signing: SigningConfig = SigningConfig()
    review_model: str | None = None
    runs_dir: Path = Path("runs")


@dataclass(frozen=True, repr=False)
class Secrets:
    """Secret values from the environment or ``.env``. The repr never shows a value."""

    _values: Mapping[str, str] = field(default_factory=dict)

    def get(self, name: str) -> str | None:
        return self._values.get(name)

    def is_set(self, name: str) -> bool:
        return name in self._values

    def status(self) -> dict[str, bool]:
        """Which secrets are set, for display. Values are never included."""
        return {name: self.is_set(name) for name in SECRET_NAMES}

    def __repr__(self) -> str:
        return f"Secrets(set={sorted(self._values)})"


@dataclass(frozen=True)
class Settings:
    config: Config
    secrets: Secrets
    config_path: Path


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {path}") from None
    except OSError as exc:
        raise ConfigError(f"cannot read config file {path}: {exc.strerror}") from None

    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        # The parser's message can quote the offending text; give the position only.
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}" if mark is not None else ""
        raise ConfigError(f"{path} is not valid YAML{where}") from None

    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping at the top level")

    _reject_secrets(data, path)

    try:
        return Config.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(f"invalid config in {path}:\n{_describe(exc)}") from None


def load_secrets(
    environ: Mapping[str, str] | None = None,
    env_file: Path | None = DEFAULT_ENV_FILE,
) -> Secrets:
    """Read the known secrets. The environment wins over ``.env``; empty values count as unset.

    ``.env`` is read without touching ``os.environ``, so secrets are not inherited by
    child processes such as sandboxes.
    """
    environ = os.environ if environ is None else environ
    from_file: dict[str, str | None] = {}
    if env_file is not None and env_file.is_file():
        from_file = dotenv_values(env_file)

    values: dict[str, str] = {}
    for name in SECRET_NAMES:
        value = environ.get(name) or from_file.get(name)
        if value:
            values[name] = value
    return Secrets(values)


def load_settings(
    config_path: Path = DEFAULT_CONFIG_PATH,
    env_file: Path | None = DEFAULT_ENV_FILE,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    return Settings(
        config=load_config(config_path),
        secrets=load_secrets(environ, env_file),
        config_path=config_path,
    )


def _bucket_prefix(url: str, name: str) -> str:
    """An s3:// URL, or a file:// URL with an absolute path for local use."""
    if url.startswith("s3://") and len(url) > len("s3://"):
        return url if url.endswith("/") else url + "/"
    if url.startswith("file:///") or (url.startswith("file://") and url[7:8].isalpha()):
        return url if url.endswith("/") else url + "/"
    raise ValueError(f"{name} must be an s3:// URL, or file:// with an absolute path")


def _reject_secrets(node: object, path: Path, where: str = "") -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{where}.{key}" if where else str(key)
            if _SECRET_KEY.search(str(key)):
                raise ConfigError(
                    f"{path}: '{here}' looks like a secret; secrets go in the environment or .env"
                )
            _reject_secrets(value, path, here)
    elif isinstance(node, list):
        for i, item in enumerate(node):
            _reject_secrets(item, path, f"{where}[{i}]")
    elif isinstance(node, str) and _SECRET_VALUE.search(node):
        # Never echo the value itself.
        raise ConfigError(
            f"{path}: the value of '{where}' looks like a secret; secrets go in the environment or .env"
        )


def _describe(exc: ValidationError) -> str:
    lines = []
    for error in exc.errors():
        loc = ".".join(str(part) for part in error["loc"]) or "(top level)"
        lines.append(f"  {loc}: {error['msg']}")
    return "\n".join(lines)
