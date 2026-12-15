"""The consumer's own policy, checked by ``lazaret verify --policy FILE``.

The gate decides what it promotes. A consumer may want less: no warnings at all, no
warnings from certain checks, approvals by more people, approvals that were signed
with each approver's key, the GPU test actually run, only some file kinds. Those rules
go in a small YAML file kept by the consumer, and verify checks them against the signed
manifest, after the signature has been checked. Nothing in the bucket can loosen them.

A manifest from before a property existed is read as not meeting a rule that needs it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError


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


class PolicyError(ValueError):
    pass


def load_policy(path: Path) -> ConsumerPolicy:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return ConsumerPolicy.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise PolicyError(f"cannot read the policy {path}: {exc}") from None


def check(policy: ConsumerPolicy, manifest_path: Path) -> list[str]:
    """Problems with the signed manifest under ``policy``; empty when it complies."""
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
            if policy.signed_approvals and props.get(f"{base}:signed") != "true":
                continue
            who = props.get(f"{base}:by", "")
            for label in props.get(f"{base}:covers", "").split():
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
