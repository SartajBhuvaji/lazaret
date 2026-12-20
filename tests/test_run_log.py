"""Diagnostic safety and rotation independent of the CLI."""

import gzip
from pathlib import Path

import pytest

from lazaret_ml import run_log
from lazaret_ml.config import Secrets


def test_redaction_happens_before_disk_and_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "synthetic-cloud-value"
    with run_log.capture(tmp_path, 2, Secrets({"AWS_SECRET_ACCESS_KEY": secret}), "test"):
        run_log.emit(f"credential {secret}\nnew line", debug=True)
        run_log.emit("profile https://someone:synthetic-password@example.invalid/path")
        run_log.emit("-----BEGIN OPENSSH PRIVATE KEY-----\nsynthetic-pem-bytes")
    disk = (tmp_path / "run.log").read_text(encoding="utf-8")
    assert disk == capsys.readouterr().err
    assert "[redacted:aws_secret_access_key]" in disk
    assert "[redacted:url-credentials]" in disk and "[redacted:ssh-key]" in disk
    assert all(value not in disk for value in (secret, "synthetic-password", "synthetic-pem-bytes"))
    assert "new line" not in [line for line in disk.splitlines()]


def test_rotation_keeps_old_lines_and_appends_subsequent_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(run_log, "MAX_LOG_BYTES", 220)
    with run_log.capture(tmp_path, 0, Secrets(), "first"):
        run_log.emit("original entry")
    with run_log.capture(tmp_path, 0, Secrets(), "second"):
        run_log.emit("subsequent entry")
    parts = sorted(tmp_path.glob("run.log.*.gz"))
    assert parts
    full = "".join(gzip.decompress(path.read_bytes()).decode() for path in parts)
    full += (tmp_path / "run.log").read_text(encoding="utf-8")
    assert full.index("original entry") < full.index("subsequent entry")
