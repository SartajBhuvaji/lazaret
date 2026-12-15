"""Scanner adapters, on real output from the pinned scanners run on synthetic samples."""

import json
from pathlib import Path
from typing import Any

import pytest

from lazaret_ml.sandbox.docker import ProgramOutput
from lazaret_ml.steps.scanners import GgufRadar, ModelAudit, ModelScan, pinned_versions

DATA = Path(__file__).parent / "data" / "scanners"


def real(name: str, code: int) -> ProgramOutput:
    return ProgramOutput(code, (DATA / f"{name}.json").read_text(encoding="utf-8"), "")


def test_versions_come_from_the_lock() -> None:
    versions = pinned_versions()
    assert versions["modelscan"] == "0.8.8"
    assert versions["modelaudit"] == "0.3.0"
    assert versions["gguf-radar"] == "0.2.0"


def test_modelscan_report() -> None:
    report = ModelScan().parse(real("modelscan", 1), [])
    assert report.errors == []
    assert report.version == "0.8.8"
    assert report.scanned == {"evil.pkl", "clean.pkl"}
    assert [(f.level, f.path) for f in report.findings] == [("fail", "evil.pkl")]
    assert report.findings[0].message == "Use of unsafe operator 'system' from module 'posix'"


def test_modelscan_archive_members_map_to_the_file() -> None:
    out = (
        'No settings file.\n{"summary": {"scanned": {"scanned_files":'
        ' ["sub/pytorch_model.bin:archive/data.pkl"]}}, "issues": [], "errors": []}'
    )
    assert ModelScan().parse(ProgramOutput(0, out, ""), []).scanned == {"sub/pytorch_model.bin"}


@pytest.mark.parametrize("code", [2, 4, None])
def test_modelscan_error_exit_codes(code: int | None) -> None:
    report = ModelScan().parse(ProgramOutput(code, "", "boom"), [])
    assert report.errors


def test_modelscan_reported_errors_are_errors() -> None:
    out = '{"summary": {"scanned": {"scanned_files": []}}, "issues": [], "errors": ["bad zip"]}'
    assert ModelScan().parse(ProgramOutput(1, out, ""), []).errors == ["bad zip"]


def test_modelscan_no_supported_files_is_not_an_error() -> None:
    out = '{"summary": {"scanned": {"scanned_files": []}}, "issues": [], "errors": []}'
    report = ModelScan().parse(ProgramOutput(3, out, ""), [])
    assert report.errors == []
    assert report.scanned == set()


def test_modelaudit_report() -> None:
    report = ModelAudit().parse(real("modelaudit", 1), [])
    assert report.errors == []
    assert "evil.pkl" in report.scanned
    assert "onnx/model.onnx" in report.scanned
    assert "notes.xyz" not in report.scanned  # type "unknown": not read by any scanner
    levels = {(f.level, f.path) for f in report.findings}
    assert ("fail", "evil.pkl") in levels
    assert ("fail", "bad_offsets.safetensors") in levels
    assert ("warn", "trailing.gguf") in levels
    assert ("info", "bad_offsets.safetensors") in levels


def test_modelaudit_exit_2_is_an_error() -> None:
    out = ProgramOutput(2, real("modelaudit", 1).stdout, "")
    assert ModelAudit().parse(out, []).errors


def test_gguf_radar_report() -> None:
    paths = ["clean.gguf", "trailing.gguf"]
    report = GgufRadar().parse(real("gguf-radar", 2), paths)
    assert report.errors == []
    assert report.scanned == set(paths)
    by_path = {f.path: f for f in report.findings}
    assert by_path["trailing.gguf"].level == "warn"
    assert by_path["trailing.gguf"].message.startswith("SUSPICIOUS: Trailing EOF overlay")
    assert by_path["clean.gguf"].message.startswith("INCOMPLETE: 27 padding bytes")


def test_gguf_radar_malicious_and_missing() -> None:
    out = (
        '{"results": [{"files": [{"target": "/quarantine/files/a.gguf", "verdict": "MALICIOUS",'
        ' "template_findings": ["exfiltration in chat template"]}]}]}'
    )
    report = GgufRadar().parse(ProgramOutput(2, out, ""), ["a.gguf", "b.gguf"])
    assert report.findings[0].level == "fail"
    assert report.errors == ["no verdict for b.gguf"]


def test_gguf_radar_file_error() -> None:
    out = '{"results": [{"files": [{"target": "/quarantine/files/a.gguf", "verdict": "ERROR", "error": "truncated"}]}]}'
    report = GgufRadar().parse(ProgramOutput(1, out, ""), ["a.gguf"])
    assert report.errors


def test_wrapped_json_is_refused() -> None:
    out = '{"summary": {"scanned": {"scanned_files": ["a very long\npath.bin"]}}, "issues": []}'
    report = ModelScan().parse(ProgramOutput(0, out, ""), [])
    assert report.errors and "cannot read the report" in report.errors[0]


def test_commands() -> None:
    audit = ModelAudit().command(["a"], 600)
    assert audit[:3] == ["modelaudit", "scan", "/quarantine/files"]
    for flag in ("--no-cache", "--no-whitelist"):
        assert flag in audit
    assert audit[audit.index("--timeout") + 1] == "600"
    assert audit[audit.index("--max-size") + 1] == "0"
    assert GgufRadar().command(["x/a.gguf"], 1)[2] == "/quarantine/files/x/a.gguf"
    assert ModelScan().env == {"COLUMNS": "1000000"}


def audit_issue(severity: str, reference: str, untrusted: bool = True) -> dict[str, Any]:
    return {
        "severity": severity,
        "location": "/quarantine/files/pytorch_model.bin:archive/data.pkl (pos 42)",
        "message": "Found source-backed allowlisted global without inert import "
        f"initialization proof: {reference}",
        "details": {
            "import_reference": reference,
            "source_backed_import_initialization_untrusted": untrusted,
        },
    }


@pytest.mark.parametrize(
    ("issue", "level"),
    [
        (audit_issue("warning", "torch._utils._rebuild_tensor_v2"), "info"),
        (audit_issue("warning", "torch._utils._rebuild_tensor_v2", untrusted=False), "warn"),
        (audit_issue("warning", "torch._utils._rebuild_parameter"), "warn"),
        (audit_issue("warning", "posix.system"), "warn"),
        (audit_issue("critical", "torch._utils._rebuild_tensor_v2"), "fail"),
    ],
)
def test_modelaudit_torch_rebuild_warning_is_a_note(issue: dict[str, Any], level: str) -> None:
    out = json.dumps({"assets": [], "issues": [issue], "has_errors": False})
    report = ModelAudit().parse(ProgramOutput(1, out, ""), [])
    assert [f.level for f in report.findings] == [level]


def test_modelaudit_partial_scan_does_not_count() -> None:
    # ModelAudit 0.3.0 marks a partial scan in file_metadata, sometimes with only an
    # info-level issue and without has_errors.
    out = json.dumps(
        {
            "assets": [{"path": "/quarantine/files/big.pkl", "type": "pickle"}],
            "issues": [],
            "has_errors": False,
            "incomplete_coverage": True,
            "file_metadata": {
                "/quarantine/files/big.pkl": {
                    "analysis_incomplete": True,
                    "scan_outcome": "inconclusive",
                    "scan_outcome_reasons": ["byte_limit"],
                }
            },
        }
    )
    report = ModelAudit().parse(ProgramOutput(0, out, ""), ["big.pkl"])
    assert "big.pkl" not in report.scanned
    assert report.partial == {"big.pkl": "byte_limit"}
    assert report.errors == []


def test_modelaudit_incomplete_coverage_without_a_file_is_an_error() -> None:
    out = json.dumps({"assets": [], "issues": [], "incomplete_coverage": True})
    assert ModelAudit().parse(ProgramOutput(0, out, ""), []).errors
