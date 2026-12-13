import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from lazaret_ml.runs import (
    STEP_IDS,
    Approval,
    Check,
    Mode,
    RunState,
    RunStateError,
    RunStore,
    Status,
    new_run,
)
from lazaret_ml.source import parse_model_ref

REF = parse_model_ref("org/model")
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def passed_run(mode: Mode = Mode.NORMAL) -> RunState:
    run = new_run(REF, mode)
    run.source.commit = COMMIT
    for step in run.steps:
        if step.id != "promote":
            step.status = Status.PASSED
            step.checks.append(Check(name="example", status=Status.PASSED))
    return run


def test_new_run_has_every_step_pending() -> None:
    run = new_run(REF, now=datetime(2026, 12, 12, 10, 30, 0, tzinfo=UTC))
    assert run.run_id.startswith("20261212T103000Z-")
    assert [s.id for s in run.steps] == list(STEP_IDS)
    assert all(s.status is Status.PENDING for s in run.steps)
    assert run.mode is Mode.NORMAL
    assert run.source.repo_id == "org/model"
    assert run.source.commit is None


def test_run_ids_are_unique() -> None:
    assert len({new_run(REF).run_id for _ in range(50)}) == 50


def test_skip_needs_testing_mode() -> None:
    with pytest.raises(RunStateError, match="testing mode"):
        new_run(REF, Mode.NORMAL, skip=["gpu-test"])


@pytest.mark.parametrize("step", ["resolve", "promote"])
def test_some_steps_cannot_be_skipped(step: str) -> None:
    with pytest.raises(RunStateError, match="cannot be skipped"):
        new_run(REF, Mode.TESTING, skip=[step])  # type: ignore[list-item]


def test_skipped_steps_recorded() -> None:
    run = new_run(REF, Mode.TESTING, skip=["gpu-test", "weight-diff", "gpu-test"])
    assert run.skipped == ["gpu-test", "weight-diff"]
    assert run.step("gpu-test").status is Status.SKIPPED
    assert run.step("weight-diff").status is Status.SKIPPED
    assert run.step("scan").status is Status.PENDING


def test_fully_passed_normal_run_has_no_blockers() -> None:
    assert passed_run().promotion_blockers() == []


def test_testing_mode_always_blocks() -> None:
    blockers = passed_run(Mode.TESTING).promotion_blockers()
    assert blockers == ["run is in testing mode"]


def test_skipped_step_blocks() -> None:
    run = passed_run()
    run.step("gpu-test").status = Status.SKIPPED
    assert "step gpu-test is skipped" in run.promotion_blockers()


def test_skipped_check_blocks() -> None:
    run = passed_run()
    run.step("scan").checks.append(Check(name="modelscan", status=Status.SKIPPED))
    assert "check scan/modelscan is skipped" in run.promotion_blockers()


def test_failed_check_blocks_even_if_step_passed() -> None:
    run = passed_run()
    run.step("scan").checks.append(Check(name="code-review", status=Status.FAILED))
    assert "check scan/code-review is failed" in run.promotion_blockers()


def test_unpinned_commit_blocks() -> None:
    run = passed_run()
    run.source.commit = None
    assert "no pinned commit" in run.promotion_blockers()


def test_new_run_is_blocked() -> None:
    blockers = new_run(REF).promotion_blockers()
    assert "no pinned commit" in blockers
    assert "step resolve is pending" in blockers


def test_save_and_load_round_trip(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = new_run(REF, Mode.TESTING, skip=["gpu-test"])
    path = store.save(run)
    assert path == tmp_path / run.run_id / "run.json"
    loaded = store.load(run.run_id)
    assert loaded == run
    assert store.list_ids() == [run.run_id]
    assert list(path.parent.iterdir()) == [path]  # no temp files left behind


def test_saved_json_records_mode_and_skips(tmp_path: Path) -> None:
    run = new_run(REF, Mode.TESTING, skip=["gpu-test"])
    data = json.loads(RunStore(tmp_path).save(run).read_text(encoding="utf-8"))
    assert data["mode"] == "testing"
    assert data["skipped"] == ["gpu-test"]
    assert data["schema_version"] == 1


@pytest.mark.parametrize("run_id", ["../etc", "x", "20261212T103000Z-ABCDEF12", "", "a/b"])
def test_invalid_run_ids_rejected(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(RunStateError, match="not a valid run id"):
        RunStore(tmp_path).load(run_id)


def test_missing_run(tmp_path: Path) -> None:
    with pytest.raises(RunStateError, match="no run"):
        RunStore(tmp_path).load("20261212T103000Z-0123abcd")


def test_corrupt_run_state(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = new_run(REF)
    path = store.save(run)
    path.write_text('{"run_id": 1}', encoding="utf-8")
    with pytest.raises(RunStateError, match="invalid"):
        store.load(run.run_id)


def test_run_state_from_another_folder_rejected(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    run = new_run(REF)
    other = new_run(REF)
    store.save(other)
    (tmp_path / run.run_id).mkdir()
    (tmp_path / other.run_id / "run.json").replace(tmp_path / run.run_id / "run.json")
    with pytest.raises(RunStateError, match="belongs to"):
        store.load(run.run_id)


def test_list_ids_ignores_other_folders(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    (tmp_path / "not-a-run").mkdir()
    assert store.list_ids() == []
    assert RunStore(tmp_path / "missing").list_ids() == []


def approval() -> Approval:
    return Approval(by="you@example.com", at=datetime(2026, 12, 12, tzinfo=UTC), reason="checked")


def test_warning_needs_sign_off() -> None:
    run = passed_run()
    run.step("resolve").checks.append(Check(name="author", status=Status.WARNING))
    run.step("resolve").finish()
    assert run.promotion_blockers() == ["1 warning(s) need sign-off (0/1 approvals)"]


def test_warning_cleared_by_approval() -> None:
    run = passed_run()
    run.step("resolve").checks.append(Check(name="author", status=Status.WARNING))
    run.step("resolve").finish()
    run.approvals.append(approval())
    assert run.promotion_blockers() == []


def test_warning_needs_enough_approvals() -> None:
    run = passed_run()
    run.step("resolve").checks.append(Check(name="author", status=Status.WARNING))
    run.approvals.append(approval())
    assert run.promotion_blockers(required_approvals=2) == [
        "1 warning(s) need sign-off (1/2 approvals)"
    ]


def test_approval_does_not_clear_failures_or_testing_mode() -> None:
    run = passed_run(Mode.TESTING)
    run.step("scan").checks.append(Check(name="modelscan", status=Status.FAILED))
    run.approvals.append(approval())
    blockers = run.promotion_blockers()
    assert "run is in testing mode" in blockers
    assert "check scan/modelscan is failed" in blockers


def test_stopped_run_blocks() -> None:
    run = passed_run()
    run.stopped = "unsupported format"
    assert run.promotion_blockers() == ["run stopped: unsupported format"]


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], Status.PASSED),
        ([Status.PASSED, Status.PASSED], Status.PASSED),
        ([Status.PASSED, Status.WARNING], Status.WARNING),
        ([Status.WARNING, Status.SKIPPED], Status.SKIPPED),
        ([Status.SKIPPED, Status.FAILED, Status.WARNING], Status.FAILED),
        ([Status.PASSED, Status.PENDING], Status.RUNNING),
    ],
)
def test_step_finish(statuses: list[Status], expected: Status) -> None:
    run = new_run(REF)
    step = run.step("resolve")
    step.checks = [Check(name=f"c{i}", status=s) for i, s in enumerate(statuses)]
    assert step.finish() is expected
    assert step.status is expected
