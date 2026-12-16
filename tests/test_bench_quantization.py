import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from lazaret_ml.bench.quantization import benchmark, probe
from lazaret_ml.cli import app


def test_quantization_probes_are_distinct_and_repeatable() -> None:
    rows = probe()
    assert rows == probe()
    assert len(rows) == len({row["sha256"] for row in rows}) == 20
    assert {row["family"] for row in rows} == {"nvfp4-packed", "fp8-e4m3", "fp8-e5m2", "mxfp8"}
    for row in rows:
        if row["scope"] == "structure":
            assert not row["header_accepted"] and row["errors"]
        elif row["scope"] == "clean":
            assert row["header_accepted"] and not row["errors"]


def test_scale_probes_check_the_declared_scale_count(tmp_path: Path) -> None:
    from lazaret_ml.bench.quantization import LAYOUTS, cases
    from lazaret_ml.formats.headers import read_header

    path = tmp_path / "model.safetensors"
    for layout in LAYOUTS:
        for case, scope, data in cases(layout):
            if scope == "structure":
                continue
            path.write_bytes(data)
            header, _ = read_header(path)
            if case == "missing-scale":
                assert "weight_scale" not in header
            else:
                count = 128 // layout.block + int(case == "extra-scale")
                assert header["weight_scale"]["shape"] == [count]
                assert header["weight_scale"]["dtype"] == layout.scale_dtype


def test_quantization_cli_reports_coverage_separately() -> None:
    runner = CliRunner()
    listed = runner.invoke(app, ["bench", "quantization", "--manifest-only"])
    scored = runner.invoke(app, ["bench", "quantization", "--json"])
    assert listed.exit_code == scored.exit_code == 0
    manifest = json.loads(listed.stdout)
    result = json.loads(scored.stdout)
    assert len(manifest["rows"]) == 20
    for meta, row in zip(manifest["rows"], result["rows"], strict=True):
        assert set(meta) == {"id", "split", "family", "case", "scope", "expected", "sha256"}
        assert all(row[key] == value for key, value in meta.items())
        if meta["scope"] == "scale-contract":
            assert row["observed"] == "unsupported"
    stats = result["summary"]["development"]["overall"]
    assert (stats["tp"], stats["tn"], stats["unsupported"], stats["scored"]) == (8, 4, 8, 12)


def test_write_failure_is_never_a_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(path: Path, data: bytes) -> int:
        raise OSError("private path")

    monkeypatch.setattr(Path, "write_bytes", fail)
    result = benchmark()
    assert "private path" not in json.dumps(result)
    stats = result["summary"]["development"]["overall"]
    assert stats["error"] == 20 and stats["scored"] == 0
