"""ModelOpt linear weight validation in the read-only worker."""

import json
import struct
from pathlib import Path

import pytest

from fakes import CONFIG, FakeSandbox
from lazaret_ml.formats import modelopt
from lazaret_ml.runs import Status
from lazaret_ml.steps.scan import run_scan
from lazaret_ml.worker import main as worker
from test_scan import make_run, quarantine_with
from weightfiles import safetensors

ONE = struct.pack("<f", 1)
W = "model.layers.2.mlp.up_proj.weight"
WEIGHTS = {"a.safetensors": "safetensors", "b.safetensors": "safetensors"}


@pytest.mark.parametrize("profile", ["nvfp4", "fp8"])
def test_worker_scan_across_shards(
    profile: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run = make_run(WEIGHTS)
    q = quarantine_with(tmp_path, run)
    root = q / "files"
    if profile == "nvfp4":
        safetensors(root / "a.safetensors", {W: ("U8", [2, 16], bytes(32))})
        safetensors(
            root / "b.safetensors",
            {W + "_scale": ("F8_E4M3", [2, 2], b"8888"), W + "_scale_2": ("F32", [], ONE)},
        )
    else:
        safetensors(root / "a.safetensors", {W: ("F8_E4M3", [2, 16], bytes(32))})
        safetensors(root / "b.safetensors", {W + "_scale": ("F32", [1], ONE)})
    config = CONFIG.model_copy(
        update={"scan": CONFIG.scan.model_copy(update={"modelopt": profile})}
    )
    sandbox = FakeSandbox()
    run_scan(run, config, sandbox, q)
    assert next(c for c in run.step("scan").checks if c.name == "headers").status is Status.FAILED
    job = next(j for j in sandbox.jobs if j["task"] == "headers")
    monkeypatch.setattr(worker, "QUARANTINE", q)
    spec = tmp_path / "job.json"
    spec.write_text(json.dumps(job))
    worker.main([str(spec)])
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["layers"] == 1
    sandbox.headers_result = result
    run_scan(run, config, sandbox, q)
    assert next(c for c in run.step("scan").checks if c.name == "headers").status is Status.PASSED
    safetensors(root / "b.safetensors", {W + "_scale": ("F32", [], bytes(4))})
    worker.main([str(spec)])
    result = json.loads(capsys.readouterr().out)
    assert not result["ok"] and "ModelOpt" in result["index_errors"][0]


@pytest.mark.parametrize("raw", [0x7F, 0x80, 0xFF])
def test_invalid_block_scale(raw: int, tmp_path: Path) -> None:
    safetensors(
        tmp_path / "a.safetensors",
        {
            W: ("U8", [1, 8], bytes(8)),
            W + "_scale": ("F8_E4M3", [1, 1], bytes([raw])),
            W + "_scale_2": ("F32", [], ONE),
        },
    )
    with pytest.raises(ValueError, match="block scales"):
        modelopt.validate(tmp_path, ["a.safetensors"], "nvfp4")


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1.0, 0.0])
def test_invalid_scalar(value: float, tmp_path: Path) -> None:
    safetensors(
        tmp_path / "a.safetensors",
        {W: ("F8_E4M3", [1, 8], bytes(8)), W + "_scale": ("F32", [], struct.pack("<f", value))},
    )
    with pytest.raises(ValueError, match="FP8"):
        modelopt.validate(tmp_path, ["a.safetensors"], "fp8")


def test_invalid_optional_input_scale(tmp_path: Path) -> None:
    safetensors(
        tmp_path / "a.safetensors",
        {
            W: ("F8_E4M3", [1, 2], bytes(2)),
            W + "_scale": ("F32", [], ONE),
            W.removesuffix("weight") + "input_scale": ("F32", [], bytes(4)),
        },
    )
    with pytest.raises(ValueError, match="input scale"):
        modelopt.validate(tmp_path, ["a.safetensors"], "fp8")


def test_duplicate_and_unmatched(tmp_path: Path) -> None:
    for name in WEIGHTS:
        safetensors(
            tmp_path / name, {W: ("F8_E4M3", [1, 2], bytes(2)), W + "_scale": ("F32", [], ONE)}
        )
    with pytest.raises(ValueError, match="duplicate"):
        modelopt.validate(tmp_path, list(WEIGHTS), "fp8")
    safetensors(tmp_path / "b.safetensors", {"other.weight_scale": ("F32", [], ONE)})
    with pytest.raises(ValueError, match="unmatched"):
        modelopt.validate(tmp_path, list(WEIGHTS), "fp8")


@pytest.mark.parametrize("profile", ["nvfp4", "fp8"])
def test_rebuild_preserves_weights_and_scales(tmp_path: Path, profile: str) -> None:
    from lazaret_ml.formats.tensors import read_safetensors
    from lazaret_ml.worker.rebuild import rebuild_one

    name = "model.safetensors"
    source = tmp_path / "files"
    target = tmp_path / "rebuilt"
    source.mkdir()
    if profile == "nvfp4":
        safetensors(
            source / name,
            {
                W: ("U8", [1, 8], bytes(range(8))),
                W + "_scale": ("F8_E4M3", [1, 1], b"8"),
                W + "_scale_2": ("F32", [], ONE),
            },
        )
    else:
        safetensors(
            source / name, {W: ("F8_E4M3", [1, 8], bytes(range(8))), W + "_scale": ("F32", [], ONE)}
        )
    job = {"kind": "safetensors", "source": name, "target": name}
    result = rebuild_one(source, target, job)
    assert result["ok"], result
    assert modelopt.validate(target, [name], profile) == 1
    assert list(read_safetensors(source / name)[1]) == list(read_safetensors(target / name)[1])
