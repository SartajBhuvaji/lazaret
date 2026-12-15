"""Execution records: provenance says what each step ran, as recorded when it ran."""

import json
from pathlib import Path
from typing import Any

from fakes import COMMIT
from lazaret_ml.runs import Status
from lazaret_ml.trust import provenance
from lazaret_ml.trust.verify import _check_manifest
from test_gpu_test import FakeHost, gpu, gpu_config, ready_run
from test_promote import config_for, key, promote, target

__all__ = ["key"]  # the fixture, used by name


def dependencies(statement: dict[str, Any]) -> dict[str, dict[str, Any]]:
    deps = statement["predicate"]["buildDefinition"]["resolvedDependencies"]
    return {d["name"]: d for d in deps}


def test_provenance_names_the_image_the_gpu_test_ran(tmp_path: Path) -> None:
    run = ready_run(tmp_path)
    gpu(tmp_path, run, FakeHost(), engine="vllm")
    record = run.executions["gpu-test"]
    assert record.status == "executed" and record.tools["engine"] == "vllm"
    ran = gpu_config(tmp_path, engine="vllm").gpu_test.serving_image()
    assert record.images[0].ref == ran
    # The config names another engine by promote time; provenance keeps what ran.
    later = gpu_config(tmp_path, engine="sglang")
    statement = provenance.build(run, [], later, "0" * 64)
    image = dependencies(statement)["gpu-test serving image"]
    assert image["uri"] == f"docker://{ran}"
    assert image["digest"] == {"sha256": ran.rsplit("@sha256:", 1)[1]}
    params = statement["predicate"]["buildDefinition"]["internalParameters"]
    assert params["executions"]["gpu-test"]["tools"]["engine"] == "vllm"


def test_a_gpu_test_that_did_not_apply_claims_no_image(tmp_path: Path) -> None:
    run = ready_run(tmp_path)
    run.rebuilt[0].path = "model.gguf"
    gpu(tmp_path, run, FakeHost())
    assert run.executions["gpu-test"].status == "inapplicable"
    statement = provenance.build(run, [], gpu_config(tmp_path), "0" * 64)
    assert not [n for n in dependencies(statement) if n.startswith("gpu-test")]
    params = statement["predicate"]["buildDefinition"]["internalParameters"]
    assert params["executions"]["gpu-test"]["status"] == "inapplicable"


def test_a_run_from_before_records_claims_nothing(tmp_path: Path) -> None:
    run = ready_run(tmp_path)
    run.step("gpu-test").status = Status.PASSED  # passed, but nothing recorded how
    statement = provenance.build(run, [], gpu_config(tmp_path), "0" * 64)
    assert not [n for n in dependencies(statement) if n.startswith("gpu-test")]
    params = statement["predicate"]["buildDefinition"]["internalParameters"]
    assert params["executions"]["gpu-test"] == {"status": "unrecorded"}


def test_the_record_never_names_the_rented_provider(tmp_path: Path) -> None:
    run = ready_run(tmp_path)
    gpu(tmp_path, run, FakeHost())
    record = run.executions["gpu-test"]
    assert record.machine == "local"
    dumped = json.dumps(record.model_dump(mode="json")).lower()
    for name in ("lambda", "digitalocean", "aws"):
        assert name not in dumped


def test_promotion_refuses_files_the_gpu_test_did_not_load(tmp_path: Path, key: Path) -> None:
    run = ready_run(tmp_path)
    gpu(tmp_path, run, FakeHost())
    assert run.step("gpu-test").status is Status.PASSED
    run.executions["gpu-test"].inputs["model.safetensors"] = "0" * 64
    promote(tmp_path, run, config_for(tmp_path, key))
    files = next(c for c in run.step("promote").checks if c.name == "files")
    assert files.status is Status.FAILED
    assert files.detail == "the GPU test ran on other files: model.safetensors"
    assert run.promoted is None


def test_promotion_carries_the_tested_inventory(tmp_path: Path, key: Path) -> None:
    run = ready_run(tmp_path)
    gpu(tmp_path, run, FakeHost())
    promote(tmp_path, run, config_for(tmp_path, key))
    assert run.promoted is not None, run.step("promote").checks
    folder = target(tmp_path) / "model"
    statement = json.loads((folder / provenance.FILE_NAME).read_text(encoding="utf-8"))
    subjects = {s["name"]: s["digest"]["sha256"] for s in statement["subject"]}
    params = statement["predicate"]["buildDefinition"]["internalParameters"]
    assert params["executions"]["gpu-test"]["inputs"] == subjects
    # Changing the recorded inventory is caught by the provenance check in verify.
    params["executions"]["gpu-test"]["inputs"]["config.json"] = "0" * 64
    problems = provenance.check(statement, "org/model", COMMIT, subjects)
    assert "the GPU test's files differ from the subjects" in problems


def test_verify_refuses_repeated_or_dangling_refs(tmp_path: Path, key: Path) -> None:
    run = ready_run(tmp_path)
    gpu(tmp_path, run, FakeHost())
    promote(tmp_path, run, config_for(tmp_path, key))
    path = target(tmp_path) / "model" / "lazaret.cdx.json"
    bom = json.loads(path.read_text(encoding="utf-8"))
    bom["components"].append(dict(bom["components"][0]))
    bom["dependencies"].append({"ref": "file:nowhere", "dependsOn": []})
    copy = tmp_path / "bom.json"
    copy.write_text(json.dumps(bom), encoding="utf-8")
    problems = _check_manifest(copy, "org/model", COMMIT, {}, None)
    assert any(p.startswith("bom-refs used twice: ") for p in problems)
    assert "dependency names unknown components: file:nowhere" in problems
