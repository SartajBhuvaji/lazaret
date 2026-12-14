"""`lazaret rescan`: promote to a file:// bucket, then scan the promoted files again."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from fakes import FakeSandbox
from lazaret_ml.cli import app
from lazaret_ml.runs import Check, Status
from lazaret_ml.sandbox.docker import ProgramOutput
from lazaret_ml.steps.scan import CHECKS as SCAN_CHECKS
from lazaret_ml.trust.rescan import Rescan, rescan_promoted, signed_off_checks
from lazaret_ml.trust.verify import CHECKS, FileReader, Signer, Verification
from test_promote import config_for, key, passed_run, promote, target
from test_scan import fixture

__all__ = ["key"]  # the fixture, used by name


@pytest.fixture
def promoted(tmp_path: Path, key: Path) -> Path:
    run = promote(tmp_path, passed_run(tmp_path), config_for(tmp_path, key))
    assert run.promoted is not None
    return target(tmp_path)


def location(folder: Path) -> str:
    return folder.resolve().as_uri() + "/"


def public(key: Path) -> Signer:
    return Signer(public_key=key.parent / "public.pem")


def rescan(tmp_path: Path, key: Path, folder: Path, sandbox: FakeSandbox) -> Rescan:
    work = tmp_path / "work"
    work.mkdir()
    return rescan_promoted(
        location(folder), FileReader(folder), public(key), work, config_for(tmp_path, key), sandbox
    )


def statuses(result: Rescan) -> dict[str, Status]:
    return {c.name: c.status for c in result.checks}


def audit_warning(path: str) -> ProgramOutput:
    report = {
        "assets": [{"path": f"/quarantine/files/{path}", "type": "safetensors"}],
        "issues": [
            {"severity": "warning", "location": f"/quarantine/files/{path}", "message": "odd"}
        ],
    }
    return ProgramOutput(1, json.dumps(report), "")


def test_a_clean_promoted_model_rescans_clean(tmp_path: Path, key: Path, promoted: Path) -> None:
    sandbox = FakeSandbox()
    result = rescan(tmp_path, key, promoted, sandbox)
    assert result.verification.verified
    assert [c.name for c in result.checks] == list(SCAN_CHECKS)
    assert result.status is Status.PASSED, statuses(result)
    # Every promoted file is scanned; Lazaret's own manifest and provenance are not.
    audit = next(c for c in sandbox.commands if c[0] == "modelaudit")
    assert audit[2] == "/quarantine/files"
    scanned = {j["task"]: j.get("files") for j in sandbox.jobs}
    assert scanned["headers"] == ["model.safetensors"]
    assert "modelaudit" in result.scanners


def test_a_new_threat_fails_the_rescan(tmp_path: Path, key: Path, promoted: Path) -> None:
    sandbox = FakeSandbox(programs={"modelaudit": fixture("modelaudit", 1)})
    result = rescan(tmp_path, key, promoted, sandbox)
    assert statuses(result)["modelaudit"] is Status.FAILED
    assert result.status is Status.FAILED


def test_a_new_warning_needs_a_look(tmp_path: Path, key: Path, promoted: Path) -> None:
    sandbox = FakeSandbox(programs={"modelaudit": audit_warning("model.safetensors")})
    result = rescan(tmp_path, key, promoted, sandbox)
    assert statuses(result)["modelaudit"] is Status.WARNING
    assert [c.name for c in result.new_warnings()] == ["modelaudit"]
    assert result.status is Status.WARNING


def test_an_unverified_folder_is_not_scanned(tmp_path: Path, key: Path, promoted: Path) -> None:
    (promoted / "model" / "config.json").chmod(0o644)
    (promoted / "model" / "config.json").write_text("{}", encoding="utf-8")
    sandbox = FakeSandbox()
    result = rescan(tmp_path, key, promoted, sandbox)
    assert not result.verification.verified
    assert result.status is Status.FAILED
    assert [(c.name, c.status) for c in result.checks] == [("scan", Status.FAILED)]
    assert sandbox.commands == [] and sandbox.jobs == []


def verified() -> Verification:
    result = Verification(location="file:///b/org/model/c/", repo_id="org/model", commit="c")
    result.checks = [Check(name=n, status=Status.PASSED) for n in CHECKS]
    return result


def test_a_warning_signed_off_at_promotion_passes() -> None:
    checks = [Check(name="modelaudit", status=Status.WARNING, detail="odd")]
    assert Rescan(verified(), checks).status is Status.WARNING
    assert Rescan(verified(), checks, signed_off={"modelaudit"}).status is Status.PASSED
    failed = [*checks, Check(name="activity", status=Status.FAILED)]
    assert Rescan(verified(), failed, signed_off={"modelaudit"}).status is Status.FAILED
    assert Rescan(verified(), []).status is Status.FAILED


def test_signed_off_checks_reads_the_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "lazaret.cdx.json"
    properties = [
        {"name": "lazaret:warning:scan/modelaudit", "value": "finding: odd"},
        {"name": "lazaret:warning:scan/modelaudit:1", "value": "x: odd"},
        {"name": "lazaret:warning:template/diff", "value": "finding: new"},
        {"name": "lazaret:check:scan/coverage", "value": "passed: fine"},
    ]
    manifest.write_text(json.dumps({"properties": properties}), encoding="utf-8")
    assert signed_off_checks(manifest) == {"modelaudit"}


def test_cli_rescan(tmp_path: Path, key: Path, promoted: Path, fake_sandbox: FakeSandbox) -> None:
    config = tmp_path / "lazaret.yaml"
    bucket = (tmp_path / "bucket").as_uri()
    text = (
        f"storage:\n  trusted_bucket: {bucket}\n  quarantine_bucket: s3://b/q/\n"
        "  region: us-west-2\n  require_object_lock: false\n"
        "policy:\n  allowed_formats: [safetensors]\n  allowed_licenses: [mit]\n"
    )
    config.write_text(text, encoding="utf-8")
    base = ["--config", str(config), "--env-file", str(tmp_path / ".env"), "rescan"]
    args = [location(promoted), "--public-key", str(key.parent / "public.pem")]
    result = CliRunner().invoke(app, [*base, *args, "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["verified"] is True
    assert data["status"] == "passed"
    assert data["new_warnings"] == []

    fake_sandbox.programs["modelaudit"] = audit_warning("model.safetensors")
    result = CliRunner().invoke(app, [*base, *args])
    assert result.exit_code == 1
    assert "New warnings since promotion" in result.stdout
