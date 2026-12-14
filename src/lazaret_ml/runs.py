"""Run state: one JSON file per run, at ``<runs_dir>/<run_id>/run.json``.

Run state never holds secrets. It records the mode and every skipped step, so a run
in testing mode, or with anything skipped, can always be told apart from one that can
be promoted.

Check results:

- ``passed``: fine.
- ``warning``: suspicious but not necessarily wrong. Shown in yellow. The run carries
  on, but it can only be promoted once enough approvers have signed off.
- ``failed``: a threat, or a check that could not run. Never promotable.
- ``skipped``: turned off in testing mode. Never promotable.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from lazaret_ml import __version__
from lazaret_ml.hub.source import ModelRef

SCHEMA_VERSION = 1
RUN_FILE = "run.json"

StepId = Literal[
    "resolve",
    "download",
    "scan",
    "template",
    "weight-diff",
    "gpu-test",
    "rebuild",
    "promote",
]
STEP_IDS: tuple[StepId, ...] = (
    "resolve",
    "download",
    "scan",
    "template",
    "weight-diff",
    "gpu-test",
    "rebuild",
    "promote",
)
# Steps that can be turned off in testing mode. Resolve pins the commit everything
# else depends on, and promote is the step that refuses skipped runs.
SKIPPABLE: frozenset[StepId] = frozenset(STEP_IDS) - {"resolve", "promote"}

_RUN_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")


class Mode(StrEnum):
    NORMAL = "normal"
    TESTING = "testing"


class Status(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    WARNING = "warning"


class RunStateError(Exception):
    """A run id is invalid, or its state is missing or unreadable."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Check(_Model):
    name: str
    status: Status = Status.PENDING
    detail: str = ""
    # Every line, when the detail shows only the first few.
    items: list[str] = Field(default_factory=list)
    # A warning that a check could not apply to this model ("not applicable"), as opposed
    # to something suspicious it found. Routine warnings can be signed off together.
    routine: bool = False

    def label(self, step_id: str) -> str:
        return f"{step_id}/{self.name}"

    def key(self, step_id: str) -> str:
        """What an approval of this check is tied to: if any of it changes, it is new."""
        data = [step_id, self.name, self.status.value, self.detail, self.items, self.routine]
        return hashlib.sha256(json.dumps(data).encode()).hexdigest()


class Step(_Model):
    id: StepId
    status: Status = Status.PENDING
    checks: list[Check] = Field(default_factory=list)

    def finish(self) -> Status:
        """Set the step's status from its checks: failed > skipped > warning > passed."""
        statuses = {check.status for check in self.checks}
        for status in (Status.FAILED, Status.SKIPPED, Status.WARNING):
            if status in statuses:
                self.status = status
                break
        else:
            unfinished = statuses - {Status.PASSED}
            self.status = Status.RUNNING if unfinished else Status.PASSED
        return self.status


class Approval(_Model):
    by: str
    at: datetime
    reason: str
    # The warnings this approval covers, by Check.key, and their step/check labels. A
    # warning that changes gets a new key, which no earlier approval covers.
    covers: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)
    # RunState.warnings_digest when it was given. An approval from before per-warning
    # sign-off has no ``covers`` and counts for every warning while this still matches.
    warnings_digest: str = ""

    def covers_check(self, key: str, digest: str) -> bool:
        if self.covers:
            return key in self.covers
        return bool(self.warnings_digest) and self.warnings_digest == digest


class Rejection(_Model):
    """A person's decision that this run is never promoted. It cannot be undone."""

    by: str
    at: datetime
    reason: str


class BaseRef(_Model):
    """A base model the model card names, pinned at resolve time and judged by policy.
    Only a trusted base is ever used as a reference."""

    named: str  # as the model card names it
    repo_id: str = ""  # as the Hub returned it (after any redirect); empty if not found
    commit: str = ""
    trusted: bool = False
    reason: str = ""  # why it is trusted, or why not


class AdapterBase(_Model):
    """The base model a PEFT adapter names, pinned to a commit at resolve time."""

    config: str  # the adapter_config.json that names it
    repo_id: str
    revision: str  # what the adapter (or the model card) asked for
    commit: str
    trusted: bool = False  # by policy; only a trusted base is compared with


class Source(_Model):
    repo_id: str
    requested_revision: str
    url: str
    commit: str | None = None
    gated: bool = False
    private: bool = False
    base_models: list[str] = Field(default_factory=list)
    adapter_bases: list[AdapterBase] = Field(default_factory=list)
    bases: list[BaseRef] = Field(default_factory=list)

    def trusted_bases(self) -> list[tuple[str, str]]:
        """(repo, commit) of every trusted base, pinned adapter bases first, no repeats
        and never the model itself."""
        found = [(b.repo_id, b.commit) for b in self.adapter_bases if b.trusted]
        found += [(b.repo_id, b.commit) for b in self.bases if b.trusted]
        seen: set[str] = set()
        out = []
        for repo, commit in found:
            if not repo or not commit or repo.lower() in seen:
                continue
            if repo.lower() == self.repo_id.lower():
                continue
            seen.add(repo.lower())
            out.append((repo, commit))
        return out


class PinnedFile(_Model):
    """A file in the pinned commit, as the Hub listed it at resolve time."""

    path: str
    size: int
    blob_id: str
    sha256: str | None = None  # LFS files only; others are checked by blob_id
    kind: str  # a weight format, data, docs, code, or the runtime of a left-out file
    left_out: bool = False
    downloaded: bool = False
    scanned_by: list[str] = Field(default_factory=list)  # checks that covered the file


class TemplateRecord(_Model):
    """A chat template the model holds, and how the template step judged it."""

    name: str
    sources: list[str]  # file#name, or gguf-file#name
    sha256: str
    verdict: str  # base, family, allowlist, new, or failed
    detail: str = ""


class RebuiltFile(_Model):
    """A weight file Lazaret wrote in the rebuild step, under quarantine ``rebuilt/``."""

    path: str
    source: str  # the original file; empty for a shard index Lazaret wrote
    format: str  # safetensors or gguf
    size: int
    sha256: str
    tensors: int = 0
    tensor_digest: str = ""  # sha256 over every tensor's name, dtype, shape and hash


class Promotion(_Model):
    """Where the run was promoted, and the hashes of what vouches for it."""

    location: str
    at: datetime
    manifest_sha256: str
    signature_sha256: str
    files: int


class RunState(_Model):
    schema_version: int = SCHEMA_VERSION
    run_id: str
    created_at: datetime
    updated_at: datetime
    lazaret_version: str
    mode: Mode
    skipped: list[StepId] = Field(default_factory=list)
    source: Source
    steps: list[Step]
    approvals: list[Approval] = Field(default_factory=list)
    rejected: Rejection | None = None
    stopped: str | None = None
    # Other runtimes' copies of the weights: never promoted. Downloaded only to be
    # scanned, when the scan settings allow it.
    excluded_files: list[str] = Field(default_factory=list)
    files: list[PinnedFile] = Field(default_factory=list)
    scanners: dict[str, str] = Field(default_factory=dict)  # name -> version used
    templates: list[TemplateRecord] = Field(default_factory=list)
    rebuilt: list[RebuiltFile] = Field(default_factory=list)
    # Downloaded files the rebuild replaced or made redundant: never promoted.
    dropped: dict[str, str] = Field(default_factory=dict)  # path -> reason
    promoted: Promotion | None = None

    def step(self, step_id: StepId) -> Step:
        for step in self.steps:
            if step.id == step_id:
                return step
        raise KeyError(step_id)

    def warnings(self) -> list[tuple[StepId, Check]]:
        return [
            (step.id, check)
            for step in self.steps
            for check in step.checks
            if check.status is Status.WARNING
        ]

    def warnings_digest(self) -> str:
        """A digest of every warning (step, check and detail), for the manifest. Approvals
        from before per-warning sign-off are tied to it."""
        items = sorted([step_id, check.name, check.detail] for step_id, check in self.warnings())
        return hashlib.sha256(json.dumps(items).encode()).hexdigest()

    def sign_off(
        self,
        by: str,
        reason: str,
        now: datetime | None = None,
        *,
        warnings: Sequence[tuple[StepId, Check]] | None = None,
    ) -> Approval:
        """Record an approval of these warnings (all of them by default) as they are now."""
        chosen = self.warnings() if warnings is None else list(warnings)
        approval = Approval(
            by=by,
            at=now or datetime.now(UTC),
            reason=reason,
            covers=[check.key(step_id) for step_id, check in chosen],
            checks=[check.label(step_id) for step_id, check in chosen],
            warnings_digest=self.warnings_digest(),
        )
        self.approvals.append(approval)
        return approval

    def approvers_of(self, step_id: StepId, check: Check, approvers: Sequence[str]) -> list[str]:
        """The distinct listed people whose approval covers this warning as it is now."""
        allowed = {a.strip().lower() for a in approvers}
        key, digest = check.key(step_id), self.warnings_digest()
        counted: list[str] = []
        for approval in self.approvals:
            who = approval.by.strip().lower()
            if who in allowed and who not in counted and approval.covers_check(key, digest):
                counted.append(who)
        return counted

    def counted_approvers(self, approvers: Sequence[str]) -> list[str]:
        """The distinct listed people who have signed off every current warning."""
        warnings = self.warnings()
        if not warnings:
            return []
        sets = [set(self.approvers_of(step_id, check, approvers)) for step_id, check in warnings]
        everyone = set.intersection(*sets)
        return [a.strip().lower() for a in approvers if a.strip().lower() in everyone]

    def unsigned(
        self, required_approvals: int, approvers: Sequence[str]
    ) -> list[tuple[StepId, Check, int]]:
        """Warnings with fewer than ``required_approvals`` approvers, with their count."""
        short = []
        for step_id, check in self.warnings():
            count = len(self.approvers_of(step_id, check, approvers))
            if count < required_approvals:
                short.append((step_id, check, count))
        return short

    def promotion_blockers(
        self, required_approvals: int = 1, approvers: Sequence[str] = ()
    ) -> list[str]:
        """Reasons this run cannot be promoted. Empty means nothing blocks it.

        Testing mode and skipped steps or checks always block, whatever else passed.
        Each warning blocks until ``required_approvals`` distinct people from ``approvers``
        have signed it off as it is now.
        """
        ok = {Status.PASSED, Status.WARNING}
        blockers: list[str] = []
        if self.mode is Mode.TESTING:
            blockers.append("run is in testing mode")
        if self.rejected is not None:
            blockers.append(f"rejected by {self.rejected.by}: {self.rejected.reason}")
        if self.stopped is not None:
            blockers.append(f"run stopped: {self.stopped}")
        if self.source.commit is None:
            blockers.append("no pinned commit")
        for step in self.steps:
            if step.id == "promote":
                continue
            if step.status not in ok:
                blockers.append(f"step {step.id} is {step.status.value}")
            for check in step.checks:
                if check.status not in ok:
                    blockers.append(f"check {step.id}/{check.name} is {check.status.value}")
        short = self.unsigned(required_approvals, approvers)
        if short:
            listed = ", ".join(
                f"{check.label(step_id)} ({count}/{required_approvals})"
                for step_id, check, count in short
            )
            note = "; no approvers are configured" if not approvers else ""
            blockers.append(f"{len(short)} warning(s) need sign-off: {listed}" + note)
        return blockers

    def only_waiting(self) -> bool:
        """True when nothing has gone wrong: every step and check before promote passed,
        warned or is still pending. Then a blocked promotion means "not yet", not "no".
        """
        if self.mode is Mode.TESTING or self.rejected is not None or self.stopped is not None:
            return False
        if self.source.commit is None:
            return False
        fine = {Status.PASSED, Status.WARNING, Status.PENDING}
        return all(
            step.status in fine and all(check.status in fine for check in step.checks)
            for step in self.steps
            if step.id != "promote"
        )


def new_run(
    ref: ModelRef,
    mode: Mode = Mode.NORMAL,
    skip: list[StepId] | None = None,
    now: datetime | None = None,
) -> RunState:
    skip = list(dict.fromkeys(skip or []))
    if skip and mode is not Mode.TESTING:
        raise RunStateError("steps can only be skipped in testing mode")
    for step_id in skip:
        if step_id not in SKIPPABLE:
            raise RunStateError(f"step {step_id} cannot be skipped")

    now = now or datetime.now(UTC)
    return RunState(
        run_id=_new_run_id(now),
        created_at=now,
        updated_at=now,
        lazaret_version=__version__,
        mode=mode,
        skipped=skip,
        source=Source(repo_id=ref.repo_id, requested_revision=ref.revision, url=ref.url),
        steps=[
            Step(id=step_id, status=Status.SKIPPED if step_id in skip else Status.PENDING)
            for step_id in STEP_IDS
        ],
    )


# Run state is signed with an HMAC when a key is set, so that promotion can tell a run.json
# written by Lazaret from one changed afterwards.
MAC_FILE = "run.json.hmac"
STATE_KEY_NAME = "LAZARET_STATE_KEY"
MIN_STATE_KEY = 32


class RunStore:
    def __init__(self, root: Path, key: str | None = None) -> None:
        self.root = root
        self._key = key.encode() if key else None

    def _mac(self, data: bytes) -> str:
        if self._key is None:
            raise RunStateError("no state key")
        return hmac.new(self._key, data, hashlib.sha256).hexdigest()

    def path(self, run_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id):
            raise RunStateError(f"not a valid run id: {run_id!r}")
        return self.root / run_id / RUN_FILE

    def save(self, run: RunState) -> Path:
        """Write the run atomically, so a crash never leaves half a file."""
        run.updated_at = datetime.now(UTC)
        path = self.path(run.run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = (run.model_dump_json(indent=2) + "\n").encode()
        mac = path.parent / MAC_FILE
        if self._key is None:
            mac.unlink(missing_ok=True)  # a stale MAC would vouch for the old state
        _write_atomic(path, data)
        if self._key is not None:
            _write_atomic(mac, (self._mac(data) + "\n").encode())
        return path

    def load(self, run_id: str, require_mac: bool = False) -> RunState:
        """Read a run. With a key, a MAC that does not match is an error; with
        ``require_mac``, so is a missing key or MAC."""
        path = self.path(run_id)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            raise RunStateError(f"no run {run_id} in {self.root}") from None
        self._check_mac(run_id, path, data, require_mac)
        text = data.decode("utf-8")
        try:
            run = RunState.model_validate_json(text)
        except ValidationError as exc:
            raise RunStateError(
                f"run state for {run_id} is invalid: {exc.error_count()} errors"
            ) from None
        if run.run_id != run_id:
            raise RunStateError(f"run state in {path} belongs to {run.run_id}")
        return run

    def _check_mac(self, run_id: str, path: Path, data: bytes, require_mac: bool) -> None:
        if self._key is None:
            if require_mac:
                raise RunStateError(
                    f"setup: {STATE_KEY_NAME} is not set, so run state cannot be checked"
                )
            return
        try:
            stored = (path.parent / MAC_FILE).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            if require_mac:
                raise RunStateError(
                    f"run state for {run_id} has no MAC; it was saved without {STATE_KEY_NAME}"
                ) from None
            return
        if not hmac.compare_digest(stored, self._mac(data)):
            raise RunStateError(
                f"run state for {run_id} was changed outside Lazaret (MAC does not match)"
            )

    def list_ids(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(
            p.name
            for p in self.root.iterdir()
            if _RUN_ID.fullmatch(p.name) and (p / RUN_FILE).is_file()
        )


def _write_atomic(path: Path, data: bytes) -> None:
    """Write a file atomically, so a crash never leaves half a file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".run-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _new_run_id(now: datetime) -> str:
    return f"{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{secrets.token_hex(4)}"
