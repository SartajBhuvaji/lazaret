"""SLSA v1 provenance for a promoted model, as an in-toto v1 Statement.

The statement says which files Lazaret produced (the subjects, with their SHA-256),
from what (the Hub repo at the pinned commit, every source file with its hash, pinned
adapter bases, the GPU test's serving image), how (the run mode, the checks and their
results, the approvals), and by which Lazaret version. It is written into the model
folder next to the CycloneDX manifest, so the model signature covers it: it is not a
separate DSSE envelope, and needs no second key. Never any secret: only run state and
non-secret config go in.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from lazaret_ml import __version__
from lazaret_ml.config import Config
from lazaret_ml.runs import RunState, Status
from lazaret_ml.sandbox.docker import IMAGE_IN_DESCRIPTION
from lazaret_ml.trust.manifest import PromotedFile

FILE_NAME = "lazaret.intoto.json"
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PREDICATE_TYPE = "https://slsa.dev/provenance/v1"
BUILD_TYPE = "https://github.com/SartajBhuvaji/lazaret/blob/main/README.md#provenance"
BUILDER_ID = "https://github.com/SartajBhuvaji/lazaret"
HUB = "https://huggingface.co"
_DIGEST = re.compile(r"@sha256:(?P<hex>[0-9a-f]{64})$")


def worker_images(run: RunState) -> list[dict[str, str]]:
    """The worker images the run's sandboxed steps ran, by name and image id, from what
    each step's sandbox check recorded."""
    seen: dict[str, str] = {}
    for step in run.steps:
        for check in step.checks:
            if check.name == "sandbox":
                for name, image_id in IMAGE_IN_DESCRIPTION.findall(check.detail):
                    seen.setdefault(image_id, name)
    return [{"image": name, "id": image_id} for image_id, name in sorted(seen.items())]


def _repo_uri(repo_id: str, commit: str) -> str:
    return f"git+{HUB}/{repo_id}@{commit}"


def build(
    run: RunState,
    files: list[PromotedFile],
    config: Config,
    manifest_sha256: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    source = run.source
    commit = source.commit or ""
    subjects = [
        {"name": f.path, "digest": {"sha256": f.sha256}}
        for f in sorted(files, key=lambda f: f.path)
    ]

    dependencies: list[dict[str, Any]] = [
        {
            "name": "source",
            "uri": _repo_uri(source.repo_id, commit),
            "digest": {"gitCommit": commit},
        }
    ]
    used = {f.source for f in files}
    for pinned in sorted(run.files, key=lambda f: f.path):
        if pinned.path not in used:
            continue
        digest = {"sha256": pinned.sha256} if pinned.sha256 else {"gitBlob": pinned.blob_id}
        dependencies.append(
            {
                "name": pinned.path,
                "uri": f"{HUB}/{source.repo_id}/resolve/{commit}/{pinned.path}",
                "digest": digest,
            }
        )
    for base in source.adapter_bases:
        dependencies.append(
            {
                "name": f"adapter base ({base.config})",
                "uri": _repo_uri(base.repo_id, base.commit),
                "digest": {"gitCommit": base.commit},
            }
        )
    gpu_ran = any(
        s.id == "gpu-test" and s.status in (Status.PASSED, Status.WARNING) for s in run.steps
    )
    if gpu_ran:
        image = config.gpu_test.serving_image()
        found = _DIGEST.search(image)
        entry: dict[str, Any] = {"name": "gpu-test serving image", "uri": f"docker://{image}"}
        if found:
            entry["digest"] = {"sha256": found["hex"]}
        dependencies.append(entry)

    checks = {
        f"{step.id}/{check.name}": f"{check.status.value}: {check.detail}"
        for step in run.steps
        if step.id != "promote"
        for check in step.checks
    }
    return {
        "_type": STATEMENT_TYPE,
        "subject": subjects,
        "predicateType": PREDICATE_TYPE,
        "predicate": {
            "buildDefinition": {
                "buildType": BUILD_TYPE,
                "externalParameters": {
                    "repo": source.repo_id,
                    "requestedRevision": source.requested_revision,
                    "mode": run.mode.value,
                },
                "internalParameters": {
                    "commit": commit,
                    "steps": {s.id: s.status.value for s in run.steps if s.id != "promote"},
                    "checks": checks,
                    "warningsDigest": run.warnings_digest(),
                    "approvals": [
                        {
                            "by": a.by,
                            "at": a.at.isoformat(),
                            "warningsDigest": a.warnings_digest,
                            "checks": a.checks,
                            "reason": a.reason,
                        }
                        for a in run.approvals
                    ],
                    "scanners": dict(sorted(run.scanners.items())),
                    "sandboxProvider": config.sandbox.provider,
                    "workerImages": worker_images(run),
                    "reviewModel": config.review_model,
                },
                "resolvedDependencies": dependencies,
            },
            "runDetails": {
                "builder": {"id": BUILDER_ID, "version": {"lazaret-ml": __version__}},
                "metadata": {
                    "invocationId": run.run_id,
                    "startedOn": run.created_at.isoformat(timespec="seconds"),
                    "finishedOn": now.isoformat(timespec="seconds"),
                },
                "byproducts": [{"name": "lazaret.cdx.json", "digest": {"sha256": manifest_sha256}}],
            },
        },
    }


def check(statement: Any, repo_id: str, commit: str, files: dict[str, str]) -> list[str]:  # noqa: ANN401
    """Problems with a promoted folder's provenance. ``files``: model folder path -> sha256."""
    try:
        subjects = {s["name"]: s["digest"]["sha256"] for s in statement["subject"]}
        predicate = statement["predicate"]
        build_def = predicate["buildDefinition"]
        source = build_def["resolvedDependencies"][0]
        external = build_def["externalParameters"]
        manifest = predicate["runDetails"]["byproducts"][0]["digest"]["sha256"]
    except (KeyError, TypeError, IndexError):
        return [f"{FILE_NAME} is not a Lazaret provenance statement"]
    problems: list[str] = []
    if statement.get("_type") != STATEMENT_TYPE:
        problems.append(f"statement type is {statement.get('_type')}")
    if statement.get("predicateType") != PREDICATE_TYPE:
        problems.append(f"predicate type is {statement.get('predicateType')}")
    if build_def.get("buildType") != BUILD_TYPE:
        problems.append(f"build type is {build_def.get('buildType')}")
    if source.get("uri") != _repo_uri(repo_id, commit) or source.get("digest") != {
        "gitCommit": commit
    }:
        problems.append(f"source is {source.get('uri')}, not {repo_id}@{commit}")
    if external.get("mode") != "normal":
        problems.append(f"run mode is {external.get('mode')}, not normal")
    produced = {k: v for k, v in files.items() if k not in (FILE_NAME, "lazaret.cdx.json")}
    problems += [f"subject missing: {k}" for k in sorted(set(subjects) - set(produced))]
    problems += [f"not a subject: {k}" for k in sorted(set(produced) - set(subjects))]
    problems += [
        f"hash differs from the provenance: {k}"
        for k in sorted(set(subjects) & set(produced))
        if subjects[k] != produced[k]
    ]
    if "lazaret.cdx.json" in files and manifest != files["lazaret.cdx.json"]:
        problems.append("the manifest's hash differs from the provenance")
    return problems
