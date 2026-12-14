"""The run report and the approve and reject decisions, shared by the CLI and the web UI.

Both front ends go through these functions, so they apply the same rules: the person
deciding must be listed in ``approvals.approvers`` and give a reason, the run is read
back with its MAC checked, and a promoted or rejected run cannot be decided on again.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from lazaret_ml.config import ApprovalsConfig, Settings
from lazaret_ml.runs import (
    MIN_STATE_KEY,
    STATE_KEY_NAME,
    Check,
    Rejection,
    RunState,
    RunStateError,
    RunStore,
    StepId,
)


def open_store(settings: Settings) -> RunStore:
    """The run store from the config, keyed with the state key if one is set."""
    runs_dir = settings.config.runs_dir
    if not runs_dir.is_absolute():
        runs_dir = settings.config_path.parent / runs_dir
    key = settings.secrets.get(STATE_KEY_NAME)
    if key is not None and len(key) < MIN_STATE_KEY:
        raise RunStateError(f"{STATE_KEY_NAME} must be at least {MIN_STATE_KEY} characters")
    return RunStore(runs_dir, key)


class DecisionError(Exception):
    """A decision that cannot be made, with the reason to show."""


def run_report(run: RunState, approvals: ApprovalsConfig) -> dict[str, Any]:
    """The run as JSON, plus whether it can be promoted and what blocks it."""
    blockers = run.promotion_blockers(approvals.required, approvals.approvers)
    data: dict[str, Any] = run.model_dump(mode="json")
    data["promotable"] = not blockers
    data["blockers"] = blockers
    return data


def decider(approvals: ApprovalsConfig, who: str | None, reason: str) -> str:
    """The person deciding, who must be listed in approvals.approvers."""
    who = (who or "").strip()
    if not who:
        raise DecisionError("say who is deciding")
    if not reason.strip():
        raise DecisionError("give a reason")
    listed = {a.strip().lower() for a in approvals.approvers}
    if who.lower() not in listed:
        raise DecisionError(f"{who} is not listed in approvals.approvers")
    return who


def load_for_decision(store: RunStore, run_id: str) -> RunState:
    """A run that can still be decided on, read back with its MAC checked."""
    try:
        run = store.load(run_id, require_mac=True)
    except RunStateError as exc:
        raise DecisionError(str(exc)) from exc
    if run.promoted is not None:
        raise DecisionError("this run is already promoted")
    if run.rejected is not None:
        raise DecisionError(f"this run was rejected by {run.rejected.by}")
    return run


def approve(
    store: RunStore, approvals: ApprovalsConfig, run_id: str, who: str | None, reason: str
) -> tuple[RunState, list[tuple[StepId, Check]]]:
    """Sign off a run's warnings as they are now. Returns the run and what was signed off."""
    who = decider(approvals, who, reason)
    run = load_for_decision(store, run_id)
    warnings = run.warnings()
    if not warnings:
        raise DecisionError("this run has no warnings to sign off")
    if who.lower() in run.counted_approvers([who]):
        raise DecisionError(f"{who} has already signed off these warnings")
    run.sign_off(who, reason.strip())
    store.save(run)
    return run, warnings


def reject(
    store: RunStore, approvals: ApprovalsConfig, run_id: str, who: str | None, reason: str
) -> RunState:
    """Reject a run: it can never be promoted. This cannot be undone."""
    who = decider(approvals, who, reason)
    run = load_for_decision(store, run_id)
    run.rejected = Rejection(by=who, at=datetime.now(UTC), reason=reason.strip())
    store.save(run)
    return run
