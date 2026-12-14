"""`lazaret rescan`: run today's scanners again over a promoted model.

Scanners learn about new attacks, so a model promoted last month was judged by last
month's scanners. A rescan downloads the promoted folder and checks it like
``lazaret verify``. Only if it verifies are the promoted files put in a fresh quarantine
and run through the scan step again, in the sandbox: header checks, every scanner,
coverage and sandbox activity.

The result:

- ``failed``: the folder did not verify, or a scan check failed. Stop using the model.
- ``warning``: a scan check warned and that check had no signed-off warning when the
  model was promoted (the signed manifest lists those). Someone should look at it.
- ``passed``: every check passed, or warned only where the promotion already had a
  signed-off warning for the same check.

Nothing in the bucket changes: promoted files are written once and never replaced.
Taking a model out of use is up to whoever runs the bucket.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from lazaret_ml.config import Config
from lazaret_ml.hub.source import parse_model_ref
from lazaret_ml.runs import Check, Mode, PinnedFile, Status, new_run
from lazaret_ml.sandbox.docker import Sandbox
from lazaret_ml.steps.resolve import classify
from lazaret_ml.steps.scan import run_scan
from lazaret_ml.trust import provenance
from lazaret_ml.trust.verify import (
    MANIFEST,
    MODEL_DIR,
    Reader,
    Signer,
    Verification,
    verify_promoted,
)

WARNING_PREFIX = "lazaret:warning:scan/"


@dataclass
class Rescan:
    verification: Verification
    checks: list[Check] = field(default_factory=list)
    scanners: dict[str, str] = field(default_factory=dict)
    # Scan checks that had a signed-off warning when the model was promoted.
    signed_off: set[str] = field(default_factory=set)

    def new_warnings(self) -> list[Check]:
        return [
            c for c in self.checks if c.status is Status.WARNING and c.name not in self.signed_off
        ]

    @property
    def status(self) -> Status:
        statuses = {c.status for c in self.checks}
        if not self.verification.verified or not self.checks:
            return Status.FAILED
        if statuses - {Status.PASSED, Status.WARNING}:
            return Status.FAILED
        return Status.WARNING if self.new_warnings() else Status.PASSED


def signed_off_checks(manifest: Path) -> set[str]:
    """Scan checks the promotion's signed manifest lists a warning for."""
    data = json.loads(manifest.read_text(encoding="utf-8"))
    names = set()
    for prop in data.get("properties", []):
        name = prop.get("name", "") if isinstance(prop, dict) else ""
        if name.startswith(WARNING_PREFIX):
            names.add(name[len(WARNING_PREFIX) :].split(":", 1)[0])
    return names


def rescan_promoted(
    location: str,
    reader: Reader,
    signer: Signer | None,
    work: Path,
    config: Config,
    sandbox: Sandbox,
) -> Rescan:
    """Verify the promoted folder at ``location``, then scan its files again.

    ``work`` must be an empty folder; the files are downloaded there.
    """
    fetched = work / "fetched"
    result = Rescan(verify_promoted(location, reader, signer, fetched))
    verification = result.verification
    if not verification.verified:
        result.checks.append(
            Check(
                name="scan",
                status=Status.FAILED,
                detail="not run: the promoted folder did not verify",
            )
        )
        return result

    model_dir = fetched / MODEL_DIR
    result.signed_off = signed_off_checks(model_dir / MANIFEST)
    quarantine = work / "quarantine"
    files: list[PinnedFile] = []
    for path in sorted(p for p in model_dir.rglob("*") if p.is_file()):
        relative = path.relative_to(model_dir).as_posix()
        if relative in {MANIFEST, provenance.FILE_NAME}:
            continue
        target = quarantine / "files" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, target)
        files.append(
            PinnedFile(
                path=relative,
                size=target.stat().st_size,
                blob_id="",
                kind=classify(relative) or "other",
                downloaded=True,
            )
        )

    run = new_run(parse_model_ref(verification.repo_id), Mode.NORMAL)
    run.source.commit = verification.commit
    run.files = files
    run.step("download").status = Status.PASSED
    run_scan(run, config, sandbox, quarantine)
    result.checks = list(run.step("scan").checks)
    result.scanners = dict(run.scanners)
    return result
