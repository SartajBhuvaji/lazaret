"""The consumer's own policy, checked by ``lazaret verify --policy FILE``.

The gate decides what it promotes. A consumer may want less: no warnings at all, no
warnings from certain checks, approvals by more people, approvals that were signed
with each approver's key, the GPU test actually run, only some file kinds. Those rules
go in a small YAML file kept by the consumer, and verify checks them against the signed
manifest, after the signature has been checked. Nothing in the bucket can loosen them.

A manifest from before a property existed is read as not meeting a rule that needs it.

Whose word counts is the consumer's choice, never the bucket's:

- ``signed_approvals`` needs ``approver_keys``, the consumer's own list of approvers and
  their public keys. Each approval's signed statement, carried in the manifest, is
  checked against that key: the gate's own ``signed: true`` is not taken on trust. An
  approval counts only if the statement names this repo, commit and run, the approver
  it is recorded under, and the warning it is counted for.
- ``status_keys`` are the keys whose status records (trust.status) verify accepts:
  revocations and rescans published after promotion. With them, ``max_status_age_days``
  bounds how old the newest record may be, ``require_rescan`` names scanners that must
  have rescanned the promoted files, and ``max_rescan_age_days`` how long ago.
"""

from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from lazaret_ml import approver_keys as keys


class ConsumerPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # any: whatever the gate signed off. routine: only checks that could not apply.
    # none: no warning at all.
    warnings: Literal["any", "routine", "none"] = "any"
    # Checks (step/check) that must not have warned.
    forbid_warnings: list[str] = Field(default_factory=list)
    # Each warning needs this many distinct recorded approvers.
    min_approvers: int = Field(default=0, ge=0)
    # Only approvals signed with the approver's own key count (gate in team mode).
    signed_approvals: bool = False
    # These steps must have passed, not merely warned (for example gpu-test, where a
    # warning can mean it did not apply).
    passed_steps: list[str] = Field(default_factory=list)
    # Promoted files must be of these kinds (lazaret:kind: weights formats, data, ...).
    allowed_kinds: list[str] | None = None
    # Approver -> public key (ed25519:...), to check approval signatures independently.
    approver_keys: dict[str, str] = Field(default_factory=dict)
    # Keys whose status records (revocation, rescans) count, and how fresh they must be.
    status_keys: list[str] = Field(default_factory=list)
    max_status_age_days: int | None = Field(default=None, ge=0)
    require_rescan: list[str] = Field(default_factory=list)
    max_rescan_age_days: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _consistent(self) -> ConsumerPolicy:
        if self.signed_approvals and not self.approver_keys:
            raise ValueError(
                "signed_approvals needs approver_keys: the approvers' public keys, so their "
                "signatures are checked here rather than taken from the gate"
            )
        for key in [*self.approver_keys.values(), *self.status_keys]:
            keys.check_public(key)
        status_rules = self.max_status_age_days, self.max_rescan_age_days
        if (self.require_rescan or any(r is not None for r in status_rules)) and not (
            self.status_keys
        ):
            raise ValueError("status rules need status_keys: whose status records count")
        return self

    @property
    def checks_status(self) -> bool:
        return bool(self.status_keys)


class PolicyError(ValueError):
    pass


def load_policy(path: Path) -> ConsumerPolicy:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return ConsumerPolicy.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise PolicyError(f"cannot read the policy {path}: {exc}") from None


def approval_verifies(
    policy: ConsumerPolicy,
    props: dict[str, Any],
    number: str,
    label: str,
    repo_id: str,
    commit: str,
) -> bool:
    """Whether approval ``number`` carries a statement signed by the key the consumer
    holds for its approver, about this repo, commit and run, covering ``label``."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    base = f"lazaret:approval:{number}"
    who = str(props.get(f"{base}:by", "")).strip().lower()
    public = {k.strip().lower(): v for k, v in policy.approver_keys.items()}.get(who)
    if public is None:
        return False
    try:
        statement = base64.b64decode(str(props.get(f"{base}:statement", "")), validate=True)
        signature = base64.b64decode(str(props.get(f"{base}:signature", "")), validate=True)
        Ed25519PublicKey.from_public_bytes(keys._raw(public, keys.PUBLIC_PREFIX)).verify(
            signature, statement
        )
        body = json.loads(statement)
    except (binascii.Error, ValueError, InvalidSignature, keys.ApproverKeyError):
        return False
    if not isinstance(body, dict):
        return False
    same = (
        body.get("repo") == repo_id
        and body.get("commit") == commit
        and body.get("run_id") == props.get("lazaret:run_id")
        and body.get("by") == who
    )
    digest = props.get("lazaret:warnings_digest")
    covers = label in (body.get("checks") or []) or (
        not body.get("covers") and bool(digest) and body.get("warnings_digest") == digest
    )
    return same and covers


def check(
    policy: ConsumerPolicy, manifest_path: Path, repo_id: str = "", commit: str = ""
) -> list[str]:
    """Problems with the signed manifest under ``policy``; empty when it complies.
    ``repo_id`` and ``commit`` are those of the verified folder."""
    try:
        bom = json.loads(manifest_path.read_text(encoding="utf-8"))
        props = {p["name"]: p["value"] for p in bom.get("properties", [])}
        components = bom.get("components", [])
    except (OSError, ValueError, KeyError, TypeError):
        return ["the manifest cannot be read"]
    problems: list[str] = []
    prefix = "lazaret:warning:"
    warnings = {
        name[len(prefix) :]: value
        for name, value in props.items()
        if name.startswith(prefix) and name.count(":") == 2
    }
    for label, value in sorted(warnings.items()):
        kind = value.split(":", 1)[0]
        if policy.warnings == "none":
            problems.append(f"warning {label} (policy allows none)")
        elif policy.warnings == "routine" and kind != "routine":
            problems.append(f"warning {label} is a finding (policy allows routine ones only)")
        if label in policy.forbid_warnings:
            problems.append(f"warning {label} is forbidden by the policy")

    if policy.min_approvers or policy.signed_approvals:
        if policy.signed_approvals and props.get("lazaret:approvals_mode") != "team":
            problems.append(
                "approvals were not signed with approver keys (the gate was not in team mode)"
            )
        approvers: dict[str, set[str]] = {label: set() for label in warnings}
        numbers = {
            name.split(":")[2]
            for name in props
            if name.startswith("lazaret:approval:") and name.endswith(":by")
        }
        for number in numbers:
            base = f"lazaret:approval:{number}"
            who = props.get(f"{base}:by", "")
            for label in props.get(f"{base}:covers", "").split():
                if policy.signed_approvals and not approval_verifies(
                    policy, props, number, label, repo_id, commit
                ):
                    continue
                if label in approvers and who:
                    approvers[label].add(who)
        for label, people in sorted(approvers.items()):
            if len(people) < policy.min_approvers:
                signed = " signed" if policy.signed_approvals else ""
                problems.append(
                    f"warning {label} has {len(people)}{signed} approver(s), the policy "
                    f"needs {policy.min_approvers}"
                )

    for step in policy.passed_steps:
        status = props.get(f"lazaret:step:{step}")
        if status != "passed":
            problems.append(f"step {step} is {status or 'not in the manifest'}, not passed")

    if policy.allowed_kinds is not None:
        for component in components:
            if not isinstance(component, dict):
                continue
            cprops = {p.get("name"): p.get("value") for p in component.get("properties", [])}
            if cprops.get("lazaret:promoted") != "true":
                continue
            kind = cprops.get("lazaret:kind")
            if kind not in policy.allowed_kinds:
                problems.append(f"{component.get('name')} is {kind or 'of unknown kind'}")
    return problems
