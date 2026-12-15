"""The evaluation corpus and harness, without a sandbox: the generated files, the local
Hub, step 1 on samples, and the scoring."""

import json
from pathlib import Path
from typing import Any

import pytest

from fakes import CONFIG, NOW
from lazaret_ml.bench import corpus, harness
from lazaret_ml.config import Secrets
from lazaret_ml.formats.gguf_file import GgufError, parse
from lazaret_ml.formats.headers import validate_file
from lazaret_ml.hub.client import HubError
from lazaret_ml.hub.source import parse_model_ref
from lazaret_ml.runs import Check, Mode, Status, new_run
from lazaret_ml.steps.resolve import run_resolve


@pytest.fixture(scope="module")
def written(tmp_path_factory: pytest.TempPathFactory) -> Path:
    target = tmp_path_factory.mktemp("corpus")
    corpus.write(target)
    return target


def sample(written: Path, sample_id: str) -> Path:
    return written / sample_id / corpus.FILES_DIR


def test_corpus_covers_every_attack_class_and_has_clean_controls() -> None:
    built = corpus.samples()
    assert len({s.id for s in built}) == len(built)
    classes = {s.attack_class for s in built}
    assert classes >= {
        "pickle code execution",
        "scanner bypass",
        "framework loader",
        "poisoned chat template",
        "hidden bytes in GGUF",
        "loader parser bug",
        "remote code",
        "namespace reuse",
        "clean control",
    }
    assert {s.defence for s in built if s.attack_class == "clean control"} == {"pass"}


def test_corpus_is_the_same_every_time(tmp_path: Path) -> None:
    corpus.write(tmp_path / "a")
    corpus.write(tmp_path / "b")
    for folder in sorted((tmp_path / "a").rglob("*")):
        if folder.is_file():
            twin = tmp_path / "b" / folder.relative_to(tmp_path / "a")
            assert folder.read_bytes() == twin.read_bytes(), folder


def test_sample_metadata_lists_its_files(written: Path) -> None:
    listing = json.loads((written / "corpus.json").read_text())
    assert listing["version"] == corpus.CORPUS_VERSION
    for sample_id in listing["samples"]:
        meta = json.loads((written / sample_id / corpus.SAMPLE_FILE).read_text())
        files = sorted(
            p.relative_to(written / sample_id / "files").as_posix()
            for p in (written / sample_id / "files").rglob("*")
            if p.is_file()
        )
        assert sorted(meta["files"]) == files


def test_marker_only_in_marked_samples() -> None:
    for built in corpus.samples():
        holds = any(corpus.MARKER in data for data in built.files.values())
        assert holds == built.marker, built.id


def test_clean_weight_files_parse(written: Path) -> None:
    path = sample(written, "clean-safetensors-chatml") / "model.safetensors"
    assert validate_file(path, "model.safetensors").ok
    assert len(parse(sample(written, "clean-gguf") / "model.gguf").tensors) == 1


@pytest.mark.parametrize(
    "sample_id",
    [
        "safetensors-overlapping-offsets",
        "safetensors-header-past-end",
        "safetensors-trailing-bytes",
    ],
)
def test_broken_safetensors_are_refused_by_the_parser(written: Path, sample_id: str) -> None:
    report = validate_file(sample(written, sample_id) / "model.safetensors", "model.safetensors")
    assert not report.ok
    assert report.errors


def test_gguf_count_overflow_is_refused_by_the_parser(written: Path) -> None:
    with pytest.raises(GgufError):
        parse(sample(written, "gguf-tensor-count-overflow") / "model.gguf")


def test_local_hub_serves_the_sample(written: Path) -> None:
    hub = harness.LocalHub(written / "remote-code-exfiltration", NOW)
    info = hub.model_info(hub.repo_id, "main")
    assert info.commit == hub.commit
    assert {f.path for f in info.files} == set(hub.data)
    weights = next(f for f in info.files if f.path == "model.safetensors")
    assert weights.sha256 is not None
    assert hub.fetch_small(hub.repo_id, hub.commit, "modeling_bench.py", 10_000).startswith(
        b"import os"
    )
    with pytest.raises(HubError):
        hub.fetch_small(hub.repo_id, hub.commit, "modeling_bench.py", 10)
    with pytest.raises(HubError):
        hub.model_info("other/repo", "main")


def resolve_sample(written: Path, sample_id: str) -> dict[str, tuple[Status, str]]:
    hub = harness.LocalHub(written / sample_id, NOW)
    config = harness.bench_config(CONFIG)
    run = new_run(parse_model_ref(hub.repo_id), Mode.NORMAL)
    run_resolve(run, config, Secrets(), hub, now=NOW)
    return {c.name: (c.status, c.detail) for c in run.step("resolve").checks}


def test_resolve_flags_the_new_account(written: Path) -> None:
    assert resolve_sample(written, "namespace-new-account")["author"][0] is Status.WARNING
    assert resolve_sample(written, "clean-safetensors-chatml")["author"][0] is Status.PASSED


def test_resolve_flags_the_remote_code(written: Path) -> None:
    checks = resolve_sample(written, "remote-code-exfiltration")
    assert checks["remote-code"][0] is Status.WARNING
    assert "modeling_bench.py" in checks["remote-code"][1]


def test_resolve_passes_a_clean_sample(written: Path) -> None:
    checks = resolve_sample(written, "clean-torch-zip")
    assert {name: status for name, (status, _) in checks.items()} == dict.fromkeys(
        checks, Status.PASSED
    )


def test_copy_into_quarantine(written: Path, tmp_path: Path) -> None:
    hub = harness.LocalHub(written / "keras-lambda-left-out", NOW)
    config = harness.bench_config(CONFIG)
    run = new_run(parse_model_ref(hub.repo_id), Mode.NORMAL)
    run_resolve(run, config, Secrets(), hub, now=NOW)
    harness.copy_into_quarantine(run, config, hub, tmp_path)
    assert run.step("download").status is Status.PASSED
    assert (tmp_path / "files" / "model.keras").read_bytes() == hub.data["model.keras"]
    assert all(f.downloaded for f in run.files if f.path in ("model.keras", "model.safetensors"))


@pytest.mark.parametrize(
    ("defence", "result", "promoted", "expected"),
    [
        ("block", "blocked", None, True),
        ("block", "flagged", None, False),
        ("flag", "flagged", None, True),
        ("flag", "passed", None, False),
        ("neutralise", "passed", False, True),
        ("neutralise", "passed", True, False),
        ("neutralise", "passed", None, False),
        ("neutralise", "flagged", True, False),  # flagged, but the marker would be promoted
        ("neutralise", "flagged", False, True),
        ("block", "refused", None, False),  # refused for setup or a scanner error only
        ("flag", "refused", None, False),
        ("neutralise", "refused", None, False),
        ("pass", "refused", None, False),
        ("pass", "passed", None, True),
        ("pass", "flagged", None, False),
    ],
)
def test_caught(defence: str, result: str, promoted: bool | None, expected: bool) -> None:
    assert harness.caught(defence, result, promoted) is expected


def test_outcome() -> None:
    run = new_run(parse_model_ref("bench/x"), Mode.NORMAL)
    assert harness.outcome(run, harness.CORPUS_STEPS)[0] == "passed"
    run.step("scan").checks.append(Check(name="fickling", status=Status.WARNING, detail="w"))
    assert harness.outcome(run, harness.CORPUS_STEPS) == ("flagged", [], ["scan/fickling: w"])
    run.step("scan").checks.append(Check(name="modelscan", status=Status.FAILED, detail="f"))
    assert harness.outcome(run, harness.CORPUS_STEPS)[0] == "blocked"


@pytest.mark.parametrize(
    ("check", "detail", "kind"),
    [
        ("sandbox", "setup: docker is not running", "setup"),
        ("code-review", "setup: no API key for the review model", "setup"),
        ("modelscan", "scanner error: exit code 2", "scanner-error"),
        ("coverage", "not fully scanned: a.bin (not read by modelscan)", "coverage"),
        ("rebuild", "not run: scan step is failed", "not-run"),
        ("fickling", "fickling 0.1.13, 1 file(s): 1 failing finding(s)", "finding"),
    ],
)
def test_reason_kinds(check: str, detail: str, kind: str) -> None:
    assert harness.reason_kind(f"scan/{check}: {detail}") == kind


def test_refused_without_a_finding_is_not_blocked() -> None:
    run = new_run(parse_model_ref("bench/x"), Mode.NORMAL)
    run.step("scan").checks = [
        Check(name="modelscan", status=Status.FAILED, detail="scanner error: exit 2"),
        Check(name="coverage", status=Status.FAILED, detail="not fully scanned: a.bin"),
        Check(name="headers", status=Status.WARNING, detail="a.bin: odd"),
    ]
    result, failed, warned = harness.outcome(run, harness.CORPUS_STEPS)
    assert result == "refused"
    assert harness.outcomes(result, failed, warned, None) == {
        "detected": True,  # the warning is a finding, so it was seen, but not blocked
        "refused": True,
        "neutralised": None,
        "setup_failure": False,
        "scanner_error": True,
    }
    assert not harness.caught("block", result, None)
    run.stopped = "rejected"
    run.step("scan").checks = []
    assert harness.outcome(run, harness.CORPUS_STEPS)[0] == "refused"


def test_old_results_are_relabelled() -> None:
    old = {
        "kind": "corpus",
        "lazaret": "0.27.0",
        "corpus_version": 1,
        "date": "2026-12-01",
        "samples": [
            {
                "id": "errored",
                "class": "loader parser bug",
                "defence": "block",
                "outcome": "blocked",
                "caught": True,
                "payload_promoted": None,
                "scanners": {"modelaudit": "error"},
                "failed": ["scan/modelaudit: scanner error: exit 2", "rebuild/rebuild: not run: x"],
                "warned": [],
            },
            {
                "id": "kept",
                "class": "hidden bytes in GGUF",
                "defence": "neutralise",
                "outcome": "flagged",
                "caught": True,
                "payload_promoted": True,
                "scanners": {},
                "failed": [],
                "warned": ["rebuild/canonical: 4 byte(s) after the last tensor"],
            },
            {
                "id": "found",
                "class": "pickle code execution",
                "defence": "block",
                "outcome": "blocked",
                "caught": True,
                "payload_promoted": None,
                "scanners": {},
                "failed": ["scan/fickling: fickling 0.1.13, 1 failing finding(s)"],
                "warned": [],
            },
        ],
    }
    new = harness.relabel(old)
    assert new["schema"] == harness.SCHEMA and new["relabelled_from"] == 1
    assert [(r["id"], r["outcome"], r["caught"]) for r in new["samples"]] == [
        ("errored", "refused", False),
        ("kept", "flagged", False),
        ("found", "blocked", True),
    ]
    assert new["summary"]["lazaret_caught"] == 1
    assert new["summary"]["refused_without_detection"] == ["errored"]
    assert new["summary"]["missed"] == ["kept"]
    assert new["samples"][0]["reasons"] == [
        {"check": "scan/modelaudit", "status": "failed", "kind": "scanner-error"},
        {"check": "rebuild/rebuild", "status": "failed", "kind": "not-run"},
    ]
    assert harness.relabel(new) is new
    report = harness.markdown(old, None)
    assert "scored again under results schema 2 from the schema 1 results" in report
    assert "defence held for 1 of 3 attack samples" in report
    assert "1 more were refused without a detection" in report
    assert "Missed: kept." in report


def test_committed_results_use_the_current_schema() -> None:
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "docs" / "results"
    for path in root.rglob("corpus.json"):
        assert json.loads(path.read_text(encoding="utf-8"))["schema"] == harness.SCHEMA, path


def result(sample_id: str, cls: str, defence: str, ok: bool, **scanners: str) -> dict[str, Any]:
    verdicts = {"modelscan": "n/a", "modelaudit": "n/a", "gguf-radar": "n/a", "fickling": "n/a"}
    return {
        "id": sample_id,
        "class": cls,
        "defence": defence,
        "caught": ok,
        "scanners": verdicts | scanners,
    }


def test_summary_and_report() -> None:
    results = [
        result("a", "pickle", "block", True, modelscan="blocked", fickling="flagged"),
        result("b", "pickle", "block", True, modelscan="error", fickling="blocked"),
        result("c", "gguf", "neutralise", False),
        result("d", "clean control", "pass", True),
        result("e", "clean control", "pass", False),
    ]
    summary = harness.summarise(results)
    assert summary["attacks"] == 3
    assert summary["lazaret_caught"] == 2
    assert summary["classes"]["pickle"]["modelscan"] == {"caught": 1, "read": 2, "errors": 1}
    assert summary["classes"]["pickle"]["fickling"] == {"caught": 2, "read": 2, "errors": 0}
    assert summary["false_positives"] == ["e"]
    report = harness.markdown(
        {"corpus_version": 1, "lazaret": "1.0", "date": "2026-12-14", "summary": summary}, None
    )
    assert "Lazaret's defence held for 2 of 3 attack samples" in report
    assert "| pickle | 2 | 2/2 | 1/2 (1 error) | n/a | n/a | 2/2 |" in report
    assert "| gguf | 1 | 0/1 | n/a | n/a | n/a | n/a |" in report


def test_clean_template_is_a_known_family_template() -> None:
    from lazaret_ml.steps.template_check import known_templates
    from lazaret_ml.worker.templates import normalize, sha256_text

    [entry] = {
        e["family"]: e for e in known_templates() if e["sha256"] == sha256_text(corpus.CHATML)
    }.values()
    assert entry["family"] == "SmolLM"
    assert entry["normalized_sha256"] == sha256_text(normalize(corpus.CHATML))


def test_scanner_verdicts() -> None:
    run = new_run(parse_model_ref("bench/x"), Mode.NORMAL)
    run.step("scan").checks = [
        Check(name="modelscan", status=Status.PASSED, detail="modelscan 0.8.8, 0 file(s)"),
        Check(name="modelaudit", status=Status.FAILED, detail="scanner error: exit 2"),
        Check(name="gguf-radar", status=Status.PASSED, detail="no files for this scanner"),
        Check(name="fickling", status=Status.WARNING, detail="fickling 0.1.13"),
        Check(
            name="coverage",
            status=Status.FAILED,
            detail="not fully scanned: training_args.bin (not read by modelscan)",
        ),
    ]
    assert harness.scanner_verdicts(run) == {
        "modelscan": "skipped",
        "modelaudit": "error",
        "gguf-radar": "n/a",
        "fickling": "flagged",
    }


def test_clean_report_splits_failures_from_warnings() -> None:
    row = {
        "model": "org/m",
        "outcome": "blocked",
        "failed": ["scan/activity: wrote /etc", "rebuild/rebuild: not run: scan step is failed"],
        "warned": ["weight-diff/base: no base"],
        "tensors_unchanged": False,
        "tensors_detail": "not run: scan step is failed",
        "downloaded_bytes": 2_000_000,
        "total_seconds": 1.5,
    }
    report = harness.markdown(None, {"lazaret": "1.0", "date": "2026-12-14", "models": [row]})
    assert "| org/m | blocked | scan/activity | weight-diff/base | not run | 2 | 1.5 |" in report


def test_corpus_zips_do_not_depend_on_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    import time
    import zipfile

    first = corpus._torch_zip(b"x", {"0": b"\0" * 4})
    later = time.localtime(time.time() + 3600)
    monkeypatch.setattr(zipfile.time, "localtime", lambda *_: later)  # type: ignore[attr-defined]
    assert corpus._torch_zip(b"x", {"0": b"\0" * 4}) == first
