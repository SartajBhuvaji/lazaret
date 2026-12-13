"""Step 3: static scans of the downloaded files, inside the sandbox.

Every scanner runs as its own container's program on the monitored gVisor runtime, with
no network and quarantine mounted read-only. Checks:

- ``sandbox``: the self-test passes with a read-only quarantine and no network, and the
  monitor sees its probes.
- ``headers``: Lazaret's own strict safetensors header validation (and shard index).
- ``modelscan``, ``modelaudit``, ``gguf-radar``: each scanner's findings. A threat fails
  the run, a suspicious result is a warning that needs sign-off. A scanner that errors,
  times out or prints something unreadable fails.
- ``coverage``: every kept weight file was read by the checks its format needs: pickle
  by ModelScan and ModelAudit, safetensors by the header check and ModelAudit, GGUF by
  gguf-radar and ModelAudit. A gap fails. Left-out files (other runtimes' copies) need
  ModelAudit; one that was not scanned is a warning, and a finding in one fails the run
  like any other.
- ``activity``: what gVisor saw in each container. A scanner may run only the programs
  its adapter lists; anything else, any connection, or a write outside quarantine and
  /tmp fails. A blind monitor fails.

Runs only if the download step passed or warned.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from lazaret_ml.config import Config
from lazaret_ml.runs import Check, PinnedFile, RunState, Status
from lazaret_ml.sandbox.docker import Sandbox, SandboxSetupError
from lazaret_ml.sandbox.monitor import MonitorReport, Programs, blind_reason, findings, summary
from lazaret_ml.steps.download import _monitor_sees, _Outcome, _selftest_outcome
from lazaret_ml.steps.resolve import TRAINING_LOG_KIND
from lazaret_ml.steps.scanners import SCANNERS, Finding, Scanner, ScanReport

HEADERS = "headers"
CHECKS = ("sandbox", HEADERS, *(s.name for s in SCANNERS), "coverage", "activity")
# What each kept weight format must be read by.
REQUIRED = {
    "pytorch-pickle": ("modelscan", "modelaudit"),
    "safetensors": (HEADERS, "modelaudit"),
    "gguf": ("gguf-radar", "modelaudit"),
}
LEFT_OUT_REQUIRED = ("modelaudit",)
SHOWN = 5


@dataclass
class _Activity:
    lines: list[str] = field(default_factory=list)
    blind: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)

    def add(
        self,
        label: str,
        report: MonitorReport | None,
        container_id: str,
        programs: Programs = frozenset(),
        may_fork: bool = False,
    ) -> None:
        report = report or MonitorReport()
        events = report.for_container(container_id) if container_id else []
        blind = blind_reason(report, events)
        if blind is not None:
            self.blind.append(f"{label}: {blind}")
            return
        self.lines.extend(
            f"{label}: {line}" for line in findings(events, frozenset(), programs, may_fork)
        )
        self.seen.append(f"{label} ({summary(events)})")

    def outcome(self) -> _Outcome:
        if self.blind:
            return _Outcome(Status.FAILED, "monitor is blind: " + "; ".join(self.blind))
        if self.lines:
            more = f" (+{len(self.lines) - SHOWN} more)" if len(self.lines) > SHOWN else ""
            return _Outcome(Status.FAILED, "; ".join(self.lines[:SHOWN]) + more)
        if not self.seen:
            return _Outcome(Status.PASSED, "nothing ran in the sandbox")
        return _Outcome(Status.PASSED, "nothing unexpected: " + "; ".join(self.seen))


def prove_read_only_sandbox(sandbox: Sandbox, quarantine: Path) -> _Outcome:
    """Self-test a sandbox with no network and quarantine read-only. Raises
    SandboxSetupError if it cannot start."""
    return prove_sandbox(sandbox, quarantine, read_only=True)


def prove_sandbox(sandbox: Sandbox, quarantine: Path, read_only: bool) -> _Outcome:
    """Self-test a sandbox with no network, and quarantine read-only or writable as the
    task will have it. Raises SandboxSetupError if it cannot start."""
    description = sandbox.describe()
    selftest = sandbox.run_task(
        {"task": "selftest", "read_only": read_only}, quarantine, egress=False, read_only=read_only
    )
    outcome = _selftest_outcome(description, selftest.result, selftest.error)
    if outcome.status is Status.PASSED:
        outcome = _monitor_sees(selftest, outcome)
    return outcome


def run_scan(run: RunState, config: Config, sandbox: Sandbox, quarantine: Path) -> None:
    step = run.step("scan")
    if step.status is Status.SKIPPED or run.stopped is not None:
        return
    step.status = Status.RUNNING
    step.checks = []
    results: dict[str, _Outcome] = {}

    def record(name: str, outcome: _Outcome) -> None:
        results[name] = outcome
        step.checks.append(Check(name=name, status=outcome.status, detail=outcome.detail))

    def not_run(reason: str) -> None:
        for name in CHECKS:
            if name not in results:
                record(name, _Outcome(Status.FAILED, f"not run: {reason}"))
        step.finish()

    download = run.step("download").status
    if download not in {Status.PASSED, Status.WARNING}:
        not_run(f"download step is {download.value}")
        return
    files = [f for f in run.files if f.downloaded]
    for file in files:
        file.scanned_by = []

    # 1. The sandbox, as the scanners will get it: no network, quarantine read-only.
    try:
        outcome = prove_read_only_sandbox(sandbox, quarantine)
    except SandboxSetupError as exc:
        record("sandbox", _Outcome(Status.FAILED, f"setup: {exc}"))
        not_run("no sandbox")
        return
    record("sandbox", outcome)
    if outcome.status is Status.FAILED:
        not_run("sandbox self-test failed")
        return

    activity = _Activity()
    covered: dict[str, set[str]] = {f.path: set() for f in files}
    try:
        # 2. Header validation, in the worker.
        record(HEADERS, _headers(files, sandbox, quarantine, activity, covered))
        # 3. The scanners, one container each.
        timeout = max(60, config.sandbox.timeout_minutes * 60 - 60)
        for scanner in SCANNERS:
            report = _run_scanner(scanner, files, sandbox, quarantine, timeout, activity)
            if report is None:
                record(scanner.name, _Outcome(Status.PASSED, "no files for this scanner"))
                continue
            run.scanners[scanner.name] = report.version
            for path in report.scanned:
                if path in covered:
                    covered[path].add(scanner.name)
            record(scanner.name, _scanner_outcome(report))
    except SandboxSetupError as exc:
        record("sandbox", _Outcome(Status.FAILED, f"setup: {exc}"))
        not_run("no sandbox")
        return

    for file in files:
        file.scanned_by = sorted(covered[file.path])
    record("coverage", _coverage(run, files, covered))
    record("activity", activity.outcome())
    step.finish()


def _headers(
    files: list[PinnedFile],
    sandbox: Sandbox,
    quarantine: Path,
    activity: _Activity,
    covered: dict[str, set[str]],
) -> _Outcome:
    paths = [f.path for f in files if f.path.endswith((".safetensors", ".safetensors.index.json"))]
    if not any(p.endswith(".safetensors") for p in paths):
        return _Outcome(Status.PASSED, "no safetensors files")
    output = sandbox.run_task(
        {"task": HEADERS, "files": paths}, quarantine, egress=False, read_only=True
    )
    activity.add(HEADERS, output.monitor, output.container_id)
    result = output.result
    if output.error or not isinstance(result, dict) or not isinstance(result.get("files"), list):
        return _Outcome(Status.FAILED, f"did not finish: {output.error or 'no result'}")
    problems: list[str] = []
    tensors = 0
    for item in result["files"]:
        if not isinstance(item, dict) or item.get("path") not in covered:
            return _Outcome(Status.FAILED, "result is malformed")
        covered[str(item["path"])].add(HEADERS)
        tensors += int(item.get("tensors", 0))
        if item.get("ok") is not True:
            errors = item.get("errors") or ["not ok"]
            problems.append(f"{item['path']}: {'; '.join(str(e) for e in errors[:2])}")
    problems.extend(str(e) for e in result.get("index_errors", []))
    if problems or result.get("ok") is not True:
        return _Outcome(Status.FAILED, "; ".join(problems[:SHOWN] or ["not ok"]))
    count = sum(p.endswith(".safetensors") for p in paths)
    return _Outcome(Status.PASSED, f"{count} file(s), {tensors} tensors, all valid")


def _run_scanner(
    scanner: Scanner,
    files: list[PinnedFile],
    sandbox: Sandbox,
    quarantine: Path,
    timeout: int,
    activity: _Activity,
) -> ScanReport | None:
    paths = [f.path for f in files if scanner.wanted(f.path, f.kind)]
    if not paths:
        return None
    output = sandbox.run_program(scanner.command(paths, timeout), quarantine, env=dict(scanner.env))
    activity.add(
        scanner.name,
        output.monitor,
        output.container_id,
        scanner.allowed_programs,
        scanner.may_fork,
    )
    return scanner.parse(output, paths)


def _scanner_outcome(report: ScanReport) -> _Outcome:
    if report.errors:
        return _Outcome(Status.FAILED, "scanner error: " + "; ".join(report.errors[:3]))
    by_level: dict[str, list[Finding]] = {"fail": [], "warn": [], "info": []}
    for finding in report.findings:
        by_level[finding.level].append(finding)
    head = f"{report.scanner} {report.version}, {len(report.scanned)} file(s) scanned"
    for level, status in (("fail", Status.FAILED), ("warn", Status.WARNING)):
        found = by_level[level]
        if found:
            shown = "; ".join(f"{f.path}: {f.message}" for f in found[:SHOWN])
            more = f" (+{len(found) - SHOWN} more)" if len(found) > SHOWN else ""
            return _Outcome(status, f"{head}; {shown}{more}")
    info = f"; {len(by_level['info'])} note(s)" if by_level["info"] else ""
    return _Outcome(Status.PASSED, f"{head}, nothing found{info}")


def _coverage(run: RunState, files: list[PinnedFile], covered: dict[str, set[str]]) -> _Outcome:
    gaps: list[str] = []
    not_scanned: list[str] = []
    for file in files:
        if file.left_out:
            if not set(LEFT_OUT_REQUIRED) <= covered[file.path]:
                not_scanned.append(file.path)
            continue
        missing = [name for name in REQUIRED.get(file.kind, ()) if name not in covered[file.path]]
        if missing:
            gaps.append(f"{file.path} (not read by {', '.join(missing)})")
    downloaded = {f.path for f in files}
    not_scanned += [
        f.path
        for f in run.files
        if f.left_out and f.kind != TRAINING_LOG_KIND and f.path not in downloaded
    ]
    weights = sum(1 for f in files if f.kind in REQUIRED and not f.left_out)
    if gaps:
        return _Outcome(Status.FAILED, "not fully scanned: " + "; ".join(gaps[:SHOWN]))
    detail = f"{weights} weight file(s) fully scanned"
    if not_scanned:
        more = f" (+{len(not_scanned) - SHOWN} more)" if len(not_scanned) > SHOWN else ""
        listed = ", ".join(not_scanned[:SHOWN]) + more
        return _Outcome(Status.WARNING, f"{detail}; left-out file(s) not scanned: {listed}")
    return _Outcome(Status.PASSED, detail)
