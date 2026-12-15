"""Run Lazaret's checks on the corpus and on real clean models, and score the results.

Corpus samples are local folders, so a :class:`LocalHub` serves their file listing and
metadata to step 1, and the files are copied into quarantine in place of step 2. Steps
3, 4 and 7 (scan, template, rebuild) then run for real, in the sandbox. The weight diff,
GPU test and promote steps are not part of the corpus run.

Clean models (:func:`run_clean`) go through the real pipeline from the Hub, steps 1 to 5
and 7, to count false positives and time each step.

Results files carry ``schema`` (:data:`SCHEMA`). Each failed or warned check is a reason
with a kind (:func:`reason_kind`): ``finding`` (the check found something), ``setup``
(it could not run: a missing key, an unreachable service), ``scanner-error`` (a scanner
crashed or could not read a file), ``coverage`` (a file no scanner read) or ``not-run``
(an earlier failure stopped it). Lazaret refuses all of them, but only a finding is a
detection.

A sample's outcome is ``blocked`` (a finding failed a check), ``flagged`` (a finding
that needs sign-off, nothing failed by a finding), ``refused`` (the run was refused only
for setup, scanner errors, coverage or a stop, with no finding: not a detection), or
``passed``. ``outcomes`` keeps the parts apart: ``detected``, ``refused``, ``neutralised``
(the attack's marker is not in a file that would be promoted), ``setup_failure`` and
``scanner_error``. Each scanner on its own is scored from its
check in the scan step: a finding that fails is blocked, ``skipped`` when it was given
a file but the coverage check says it never read it (a miss), a warning is flagged, ``error``
when the scanner crashed or could not read the file (Lazaret fails the run on that, but
on its own a scanner error is not a detection), ``n/a`` when it had no files to read.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from lazaret_ml import __version__
from lazaret_ml.bench.corpus import FILES_DIR, MARKER, SAMPLE_FILE
from lazaret_ml.config import Config, Secrets
from lazaret_ml.hub.client import Account, HubClient, HubError, ModelInfo, RepoFile
from lazaret_ml.hub.source import parse_model_ref
from lazaret_ml.runs import Check, Mode, RunState, Status, StepId, new_run
from lazaret_ml.sandbox.docker import Sandbox
from lazaret_ml.steps.download import FILES_DIR as QUARANTINE_FILES
from lazaret_ml.steps.download import files_to_download, run_download
from lazaret_ml.steps.promote import promoted_files
from lazaret_ml.steps.rebuild import run_rebuild
from lazaret_ml.steps.resolve import run_resolve
from lazaret_ml.steps.scan import run_scan
from lazaret_ml.steps.scanners import SCANNERS
from lazaret_ml.steps.template_check import run_template
from lazaret_ml.steps.weight_diff import run_weight_diff

OWNER = "bench"
CORPUS_STEPS: tuple[StepId, ...] = ("resolve", "download", "scan", "template", "rebuild")
CLEAN_STEPS: tuple[StepId, ...] = (
    "resolve",
    "download",
    "scan",
    "template",
    "weight-diff",
    "rebuild",
)
LFS_SUFFIXES = (".safetensors", ".gguf", ".bin", ".pt", ".pth", ".keras", ".h5", ".onnx", ".pkl")
DETAIL_CHARS = 300


def _git_blob(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()


class LocalHub:
    """A Hub with one repository, ``bench/<sample id>``, read from a sample folder."""

    def __init__(self, folder: Path, now: datetime | None = None) -> None:
        self.folder = folder
        self.meta: dict[str, Any] = json.loads((folder / SAMPLE_FILE).read_text(encoding="utf-8"))
        self.repo_id = f"{OWNER}/{self.meta['id']}"
        self.now = now or datetime.now(UTC)
        root = folder / FILES_DIR
        self.data = {
            p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }
        listing = json.dumps({p: _git_blob(d) for p, d in self.data.items()}, sort_keys=True)
        self.commit = hashlib.sha1(listing.encode(), usedforsecurity=False).hexdigest()

    def _info(self) -> ModelInfo:
        files = []
        for path, data in self.data.items():
            lfs = path.endswith(LFS_SUFFIXES)
            files.append(
                RepoFile(
                    path=path,
                    size=len(data),
                    blob_id=_git_blob(b"lfs pointer " + path.encode()) if lfs else _git_blob(data),
                    sha256=hashlib.sha256(data).hexdigest() if lfs else None,
                )
            )
        config = dict(self.meta.get("config") or {})
        if "tokenizer_config.json" in self.data:
            tokenizer = json.loads(self.data["tokenizer_config.json"])
            config["tokenizer_config"] = {
                k: v for k, v in tokenizer.items() if k != "chat_template"
            }
        created = self.now - timedelta(days=int(self.meta.get("repo_age_days", 300)))
        return ModelInfo(
            repo_id=self.repo_id,
            commit=self.commit,
            author=OWNER,
            created_at=created,
            last_modified=created,
            gated=False,
            disabled=False,
            private=False,
            license=self.meta.get("license"),
            license_name=None,
            files=tuple(files),
            config=config,
        )

    def model_info(self, repo_id: str, revision: str) -> ModelInfo:
        if repo_id != self.repo_id or revision not in ("main", self.commit):
            raise HubError("not_found", f"{repo_id}@{revision} is not in the local corpus")
        return self._info()

    def account(self, name: str) -> Account | None:
        if name != OWNER:
            return None
        account = self.meta.get("account") or {}
        return Account(
            name=OWNER,
            kind="user",
            created_at=self.now - timedelta(days=int(account.get("age_days", 1500))),
            num_models=int(account.get("models", 40)),
        )

    def oldest_model_created(self, author: str) -> datetime | None:
        account = self.meta.get("account") or {}
        return self.now - timedelta(days=int(account.get("age_days", 1500)))

    def signed_url(self, repo_id: str, commit: str, path: str) -> str | None:
        return None

    def fetch_small(
        self, repo_id: str, commit: str, path: str, max_bytes: int, lfs_sha256: str | None = None
    ) -> bytes:
        if repo_id != self.repo_id or commit != self.commit or path not in self.data:
            raise HubError("not_found", f"{repo_id}/{path} is not in the local corpus")
        data = self.data[path]
        if len(data) > max_bytes:
            raise HubError("bad_response", f"{path} is larger than {max_bytes} bytes")
        return data


def bench_config(config: Config) -> Config:
    """The config with a policy every corpus sample fits, so attacks, not policy, decide.

    Left-out files are downloaded and scanned, as the corpus has a Keras copy."""
    policy = config.policy.model_copy(
        update={
            "allowed_formats": ["safetensors", "gguf", "pytorch-pickle"],
            "allowed_licenses": sorted({*config.policy.allowed_licenses, "apache-2.0"}),
        }
    )
    scan = config.scan.model_copy(update={"left_out_files": True})
    return config.model_copy(update={"policy": policy, "scan": scan})


def copy_into_quarantine(run: RunState, config: Config, hub: LocalHub, quarantine: Path) -> None:
    """Step 2 for a local sample: copy the files to fetch, as the download would."""
    step = run.step("download")
    if run.stopped is not None:
        return
    wanted, _ = files_to_download(run, config)
    for file in wanted:
        target = quarantine / QUARANTINE_FILES / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(hub.data[file.path])
        file.downloaded = True
    step.checks = [
        Check(
            name="download",
            status=Status.PASSED,
            detail=f"{len(wanted)} file(s) copied from the corpus",
        )
    ]
    step.finish()


# Results file schema. 1: one ``outcome`` and ``caught`` per sample, where a setup
# failure or a scanner error counted as blocking, and a flag counted as neutralising.
# 2: reasons with kinds, ``outcomes`` kept apart, ``refused`` outcome.
SCHEMA = 2

REASON_KINDS = ("finding", "setup", "scanner-error", "coverage", "not-run")


def reason_kind(label: str) -> str:
    """The kind of a failed or warned check, from its ``step/check: detail`` label."""
    name, _, detail = label.partition(": ")
    check = name.rpartition("/")[2]
    if detail.startswith("setup") or check == "sandbox":
        return "setup"
    if detail.startswith("scanner error"):
        return "scanner-error"
    if detail.startswith("not run"):
        return "not-run"
    if check == "coverage":
        return "coverage"
    return "finding"


def reasons(failed: list[str], warned: list[str]) -> list[dict[str, str]]:
    return [
        {"check": label.partition(": ")[0], "status": status, "kind": reason_kind(label)}
        for status, labels in (("failed", failed), ("warned", warned))
        for label in labels
    ]


def classify(failed: list[str], warned: list[str], stopped: bool) -> str:
    """``blocked``, ``flagged``, ``refused`` or ``passed``; see the module docstring."""
    if any(reason_kind(label) == "finding" for label in failed):
        return "blocked"
    if failed or stopped:
        return "refused"
    return "flagged" if warned else "passed"


def outcome(run: RunState, steps: tuple[StepId, ...]) -> tuple[str, list[str], list[str]]:
    """The sample's outcome (:func:`classify`), with the failed and warned checks."""
    failed, warned = [], []
    for step_id in steps:
        for check in run.step(step_id).checks:
            label = f"{step_id}/{check.name}: {check.detail[:DETAIL_CHARS]}"
            if check.status is Status.FAILED:
                failed.append(label)
            elif check.status is Status.WARNING:
                warned.append(label)
    return classify(failed, warned, run.stopped is not None), failed, warned


def outcomes(
    result: str, failed: list[str], warned: list[str], promoted: bool | None
) -> dict[str, Any]:
    kinds = {reason_kind(label) for label in failed}
    found = any(reason_kind(label) == "finding" for label in [*failed, *warned])
    return {
        "detected": found,
        "refused": result in ("blocked", "refused"),
        "neutralised": None if promoted is None else not promoted,
        "setup_failure": "setup" in kinds,
        "scanner_error": "scanner-error" in kinds,
    }


def scanner_verdicts(run: RunState) -> dict[str, str]:
    found: dict[str, str] = {}
    checks = {c.name: c for c in run.step("scan").checks}
    coverage = checks["coverage"].detail if "coverage" in checks else ""
    for scanner in SCANNERS:
        check = checks.get(scanner.name)
        if check is None or check.detail.startswith("not run"):
            found[scanner.name] = "not run"
        elif check.detail == "no files for this scanner":
            found[scanner.name] = "n/a"
        elif check.detail.startswith("scanner error"):
            found[scanner.name] = "error"
        elif check.status is Status.FAILED:
            found[scanner.name] = "blocked"
        elif check.status is Status.WARNING:
            found[scanner.name] = "flagged"
        elif re.search(rf"not read by [^)]*\b{re.escape(scanner.name)}\b", coverage):
            found[scanner.name] = "skipped"
        else:
            found[scanner.name] = "passed"
    return found


def payload_promoted(run: RunState, quarantine: Path) -> bool | None:
    """Whether MARKER is in a file that would be promoted. None if the rebuild did not pass."""
    if run.step("rebuild").status not in (Status.PASSED, Status.WARNING):
        return None
    for _, source in promoted_files(run):
        path = quarantine / source
        if path.is_file() and MARKER in path.read_bytes():
            return True
    return False


def caught(defence: str, result: str, promoted: bool | None) -> bool:
    """Whether the sample's defence held. ``block``: a finding failed a check. ``flag``: a
    finding failed or needs sign-off. ``neutralise``: a finding failed, or the marker is
    not in a file that would be promoted; a flag with the marker kept is not enough.
    ``pass`` (clean controls): nothing found and nothing refused. A run refused only for
    setup or a scanner error is never a catch."""
    if defence == "pass":
        return result == "passed"
    if result == "blocked":
        return True
    if defence == "flag":
        return result == "flagged"
    if defence == "neutralise":
        return promoted is False
    return False


def run_sample(
    folder: Path,
    config: Config,
    secrets: Secrets,
    sandbox: Sandbox,
    work: Path,
    now: datetime | None = None,
) -> dict[str, Any]:
    hub = LocalHub(folder, now)
    config = bench_config(config)
    run = new_run(parse_model_ref(hub.repo_id), Mode.NORMAL)
    quarantine = work / "quarantine"
    shutil.rmtree(work, ignore_errors=True)
    start = time.monotonic()
    run_resolve(run, config, secrets, hub, now=now)
    copy_into_quarantine(run, config, hub, quarantine)
    run_scan(run, config, sandbox, quarantine)
    run_template(run, config, hub, sandbox, quarantine, work / "templates")
    run_rebuild(run, sandbox, quarantine)
    seconds = time.monotonic() - start
    result, failed, warned = outcome(run, CORPUS_STEPS)
    promoted = payload_promoted(run, quarantine) if hub.meta.get("marker") else None
    return {
        "id": hub.meta["id"],
        "class": hub.meta["class"],
        "defence": hub.meta["defence"],
        "outcome": result,
        "caught": caught(hub.meta["defence"], result, promoted),
        "outcomes": outcomes(result, failed, warned, promoted),
        "reasons": reasons(failed, warned),
        "payload_promoted": promoted,
        "scanners": scanner_verdicts(run),
        "failed": failed,
        "warned": warned,
        "seconds": round(seconds, 1),
    }


def run_corpus(
    corpus: Path,
    config: Config,
    secrets: Secrets,
    sandbox: Sandbox,
    work: Path,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    listing = json.loads((corpus / "corpus.json").read_text(encoding="utf-8"))
    results = []
    for sample_id in listing["samples"]:
        result = run_sample(corpus / sample_id, config, secrets, sandbox, work / sample_id)
        results.append(result)
        if progress is not None:
            progress(result)
    return {
        "kind": "corpus",
        "schema": SCHEMA,
        "lazaret": __version__,
        "corpus_version": listing["version"],
        "date": datetime.now(UTC).date().isoformat(),
        "samples": results,
        "summary": summarise(results),
    }


def summarise(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Catch rate per attack class, for Lazaret and each scanner alone, and false positives."""
    classes: dict[str, dict[str, Any]] = {}
    attacks = [r for r in results if r["defence"] != "pass"]
    for result in attacks:
        row = classes.setdefault(
            result["class"],
            {
                "samples": 0,
                "lazaret": 0,
                **{s.name: {"caught": 0, "read": 0, "errors": 0} for s in SCANNERS},
            },
        )
        row["samples"] += 1
        row["lazaret"] += int(result["caught"])
        for name, verdict in result["scanners"].items():
            if verdict in ("n/a", "not run"):
                continue
            row[name]["read"] += 1
            row[name]["caught"] += int(verdict in ("blocked", "flagged"))
            row[name]["errors"] += int(verdict == "error")
    clean = [r for r in results if r["defence"] == "pass"]
    missed = [r for r in attacks if not r["caught"]]
    return {
        "attacks": len(attacks),
        "lazaret_caught": sum(int(r["caught"]) for r in attacks),
        # Attacks not caught by a finding, but refused anyway (setup, scanner error,
        # coverage): fail-closed, not detected.
        "refused_without_detection": [
            r["id"] for r in missed if r.get("outcomes", {}).get("refused")
        ],
        "missed": [r["id"] for r in missed if not r.get("outcomes", {}).get("refused")],
        "classes": classes,
        "clean_controls": len(clean),
        "false_positives": [r["id"] for r in clean if not r["caught"]],
    }


def relabel(results: dict[str, Any]) -> dict[str, Any]:
    """A schema 1 corpus results file scored again under the current schema, from the
    failed and warned checks it stored. Nothing is run again; the sample list, verdicts
    and timings are kept. ``relabelled_from`` records the old schema."""
    if results.get("schema", 1) >= SCHEMA:
        return results
    samples = []
    for sample in results["samples"]:
        failed, warned = sample["failed"], sample["warned"]
        # Schema 1 did not record a stop on its own; a stop always came with a failed
        # check in these steps, so the failed checks decide.
        result = classify(failed, warned, stopped=False)
        promoted = sample.get("payload_promoted")
        samples.append(
            {
                **sample,
                "outcome": result,
                "caught": caught(sample["defence"], result, promoted),
                "outcomes": outcomes(result, failed, warned, promoted),
                "reasons": reasons(failed, warned),
            }
        )
    return {
        **results,
        "schema": SCHEMA,
        "relabelled_from": results.get("schema", 1),
        "samples": samples,
        "summary": summarise(samples),
    }


def run_clean(
    model: str,
    config: Config,
    secrets: Secrets,
    hub: HubClient,
    sandbox: Sandbox,
    work: Path,
) -> dict[str, Any]:
    """The real pipeline on a model from the Hub, steps 1 to 5 and 7, timed per step."""
    run = new_run(parse_model_ref(model), Mode.NORMAL)
    quarantine = work / "quarantine"
    shutil.rmtree(work, ignore_errors=True)
    timings: dict[str, float] = {}

    def timed(step_id: str, fn: Callable[[], None]) -> None:
        start = time.monotonic()
        fn()
        timings[step_id] = round(time.monotonic() - start, 1)

    timed("resolve", lambda: run_resolve(run, config, secrets, hub))
    timed("download", lambda: run_download(run, config, secrets, hub, sandbox, quarantine))
    timed("scan", lambda: run_scan(run, config, sandbox, quarantine))
    timed(
        "template", lambda: run_template(run, config, hub, sandbox, quarantine, work / "templates")
    )
    timed("weight-diff", lambda: run_weight_diff(run, config, secrets, hub, sandbox, quarantine))
    timed("rebuild", lambda: run_rebuild(run, sandbox, quarantine))
    result, failed, warned = outcome(run, CLEAN_STEPS)
    tensors = next((c for c in run.step("rebuild").checks if c.name == "tensors"), None)
    size = sum(f.size for f in run.files if f.downloaded)
    shutil.rmtree(quarantine, ignore_errors=True)
    return {
        "model": model,
        "commit": run.source.commit,
        "outcome": result,
        "failed": failed,
        "warned": warned,
        "tensors_unchanged": tensors is not None and tensors.status is Status.PASSED,
        "tensors_detail": tensors.detail[:DETAIL_CHARS] if tensors else "rebuild did not run",
        "rebuilt_files": len(run.rebuilt),
        "downloaded_bytes": size,
        "seconds": timings,
        "total_seconds": round(sum(timings.values()), 1),
    }


def _cell(counts: dict[str, int]) -> str:
    if not counts["read"]:
        return "n/a"
    errors = counts.get("errors", 0)
    return f"{counts['caught']}/{counts['read']}" + (
        f" ({errors} error)" if errors == 1 else f" ({errors} errors)" if errors else ""
    )


def _labels(lines: Iterable[str]) -> str:
    """Check labels (``step/check``) from result lines, for a table cell."""
    return ", ".join(line.split(":")[0] for line in lines) or "none"


def markdown(corpus: dict[str, Any] | None, clean: dict[str, Any] | None) -> str:
    """A report from results files, for the README. Every number comes from them."""
    lines: list[str] = []
    if corpus is not None:
        corpus = relabel(corpus) if "samples" in corpus else corpus
        summary = corpus["summary"]
        names = [s.name for s in SCANNERS]
        refused = summary.get("refused_without_detection", [])
        missed = summary.get("missed", [])
        relabelled = (
            f" (scored again under results schema {SCHEMA} from the schema "
            f"{corpus['relabelled_from']} results)"
            if "relabelled_from" in corpus
            else ""
        )
        lines += [
            f"Corpus v{corpus['corpus_version']}, Lazaret {corpus['lazaret']}, {corpus['date']}"
            f"{relabelled}: Lazaret's defence held for {summary['lazaret_caught']} of "
            f"{summary['attacks']} attack samples. "
            + (
                f"{len(refused)} more were refused without a detection, for a setup failure, "
                f"a scanner error or a file no scanner read: {', '.join(refused)}. "
                if refused
                else ""
            )
            + (f"Missed: {', '.join(missed)}. " if missed else "")
            + f"Clean controls with a false positive: {len(summary['false_positives'])} of "
            f"{summary['clean_controls']}.",
            "",
            "| Attack class | Samples | Lazaret | " + " | ".join(names) + " |",
            "| --- | --- | --- | " + " | ".join("---" for _ in names) + " |",
        ]
        for name, row in sorted(summary["classes"].items()):
            cells = [_cell(row[s]) for s in names]
            lines.append(
                f"| {name} | {row['samples']} | {row['lazaret']}/{row['samples']} | "
                + " | ".join(cells)
                + " |"
            )
        lines += [
            "",
            "A scanner's cell is the samples it caught out of those it was given; errors are "
            "crashes or unreadable files, which Lazaret fails but which are not detections; "
            "n/a means it was given none of them.",
            "",
        ]
    if clean is not None:
        lines += [
            f"Clean models, Lazaret {clean['lazaret']}, {clean['date']}:",
            "",
            "| Model | Outcome | Failed | Warnings | Tensors unchanged | Size (MB) | Time (s) |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        for row in clean["models"]:
            failed = _labels(f for f in row["failed"] if ": not run: " not in f)
            if row["tensors_unchanged"]:
                unchanged = "yes"
            else:
                unchanged = "not run" if row["tensors_detail"].startswith("not run") else "no"
            lines.append(
                f"| {row['model']} | {row['outcome']} | {failed} | {_labels(row['warned'])} | "
                f"{unchanged} | "
                f"{row['downloaded_bytes'] / 1e6:.0f} | {row['total_seconds']} |"
            )
        lines.append("")
    return "\n".join(lines)
