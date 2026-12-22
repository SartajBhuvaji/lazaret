"""Finding runs, saying where they stand, and suggesting the next command."""

import json
from pathlib import Path

import pytest

from fakes import CONFIG
from lazaret_ml import guidance, run_log
from lazaret_ml.config import Secrets, WeightDiffConfig, load_settings
from lazaret_ml.progress import Progress
from lazaret_ml.runs import Check, RunState, RunStateError, RunStore, Status, Step
from lazaret_ml.ui.server import state
from test_decisions import cli, config, saved, store

__all__ = ["config"]  # the fixture

ROOT = Path(__file__).parents[1]


def folder(config: Path, run: RunState) -> Path:
    return store(config).path(run.run_id).parent


def leave_activity(path: Path, step: str = "scan", command: str = "request") -> None:
    """What a killed command leaves: the activity, and a lock file nobody holds."""
    data = {"command": command, "step": step, "started_at": "2026-01-01T00:00:00+00:00"}
    (path / run_log.ACTIVITY_NAME).write_text(json.dumps(data), encoding="utf-8")
    (path / run_log.ACTIVE_LOCK).touch()


def test_find_run_by_part(config: Path) -> None:
    run = saved(config)
    runs = store(config)
    for text in (run.run_id, guidance.short_id(run.run_id), run.run_id[:17]):
        assert guidance.find_run(runs, text) == run.run_id
    assert guidance.find_run(runs, "latest", allow_latest=True) == run.run_id
    for text in ("latest", "ffff0000ffff", "../etc", "", "abc"):
        with pytest.raises(RunStateError):
            guidance.find_run(runs, text)


def test_find_run_refuses_an_ambiguous_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = ["20260101T000000Z-aaaa1111", "20260101T000001Z-bbbb1111"]
    runs = RunStore(tmp_path)
    monkeypatch.setattr(runs, "list_ids", lambda: ids)
    with pytest.raises(RunStateError, match="matches 2 runs"):
        guidance.find_run(runs, "1111")
    assert guidance.find_run(runs, "aaaa1111") == ids[0]


@pytest.mark.parametrize("command", ["approve", "reject", "promote"])
def test_commands_that_change_a_run_never_take_latest(config: Path, command: str) -> None:
    run = saved(config)
    before = store(config).path(run.run_id).read_bytes()
    extra = (
        ["--reason", "ok", "--by", "ana@example.com"] if command in ("approve", "reject") else []
    )
    if command == "approve":
        extra += ["--check", "scan/modelaudit"]
    result = cli(config, command, "latest", *extra)
    assert result.exit_code == 2
    assert "name the run" in result.output
    assert store(config).path(run.run_id).read_bytes() == before


def test_reading_defaults_to_the_latest_run(config: Path) -> None:
    run = saved(config)
    for command in ("status", "checks", "report"):
        result = cli(config, command, "--json")
        assert result.exit_code == 0, result.output
        assert run.run_id in result.stdout


def test_runs_lists_and_filters(config: Path) -> None:
    assert "No runs yet" in cli(config, "runs").stdout
    run = saved(config)
    [row] = json.loads(cli(config, "runs", "--json").stdout)["runs"]
    assert row["run_id"] == run.run_id
    assert row["state"] == "needs-review"
    assert "scan/modelaudit" in row["note"]
    assert guidance.short_id(run.run_id) in cli(config, "runs").stdout
    assert json.loads(cli(config, "runs", "--decision", "failed", "--json").stdout)["runs"] == []
    assert cli(config, "runs", "--decision", "nonsense").exit_code == 2


def test_runs_lists_an_unreadable_run(config: Path) -> None:
    run = saved(config)
    store(config).path(run.run_id).write_text("{", encoding="utf-8")
    [row] = json.loads(cli(config, "runs", "--json").stdout)["runs"]
    assert row["state"] == "unreadable"


def test_activity_is_alive_only_while_the_command_runs(tmp_path: Path) -> None:
    import subprocess
    import sys

    assert run_log.activity(tmp_path) is None
    code = (
        "import sys, pathlib\n"
        "from lazaret_ml import run_log\n"
        "from lazaret_ml.config import Secrets\n"
        "with run_log.capture(pathlib.Path(sys.argv[1]), 0, Secrets(), 'request'):\n"
        "    with run_log.phase('scan'):\n"
        "        print('ready', flush=True)\n"
        "        sys.stdin.read()\n"
    )
    child = subprocess.Popen(  # noqa: S603 - this test's own code
        [sys.executable, "-c", code, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE
    )
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == b"ready"
        found = run_log.activity(tmp_path)
        assert found is not None
        assert (found["command"], found["step"], found["alive"]) == ("request", "scan", True)
    finally:
        child.kill()
        child.communicate()
    found = run_log.activity(tmp_path)
    assert found is not None and found["alive"] is False


def test_activity_is_cleared_when_the_command_ends(tmp_path: Path) -> None:
    with run_log.capture(tmp_path, 0, Secrets(), "request"), run_log.phase("scan"):
        assert (tmp_path / run_log.ACTIVITY_NAME).is_file()
        assert run_log.activity(tmp_path) is None  # not reported to the command itself
    assert not (tmp_path / run_log.ACTIVITY_NAME).exists()


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"command": 1, "step": 2, "started_at": "x"}'])
def test_bad_activity_is_ignored(tmp_path: Path, text: str) -> None:
    (tmp_path / run_log.ACTIVITY_NAME).write_text(text, encoding="utf-8")
    assert run_log.activity(tmp_path) is None


def test_interrupted_run_is_shown_but_the_gate_ignores_it(config: Path) -> None:
    run = saved(config, warn=False)
    leave_activity(folder(config, run))
    [row] = json.loads(cli(config, "runs", "--json").stdout)["runs"]
    assert row["state"] == "interrupted"
    data = json.loads(cli(config, "status", "--json").stdout)
    assert data["promotable"] is True and data["decision"] == "promotable"
    busy = run_log.activity(folder(config, run))
    assert state(run, [], busy) == (
        "interrupted",
        "Interrupted: the command stopped during static scans",
    )


def test_next_steps(config: Path) -> None:
    settings = load_settings(config, config.parent / ".env")
    run = saved(config)
    ref = guidance.short_id(run.run_id)

    def commands(**kwargs: object) -> list[str]:
        return [s.command for s in guidance.next_steps(run, settings, **kwargs)]  # type: ignore[arg-type]

    assert commands()[0] == f"lazaret checks {ref} --status warning"
    assert f"approve {ref} --check scan/modelaudit" in commands()[1]
    # A run whose state cannot be authenticated is never told to approve or promote.
    assert not any("approve" in c or "promote" in c for c in commands(problem="no key"))
    run.sign_off("ana@example.com", "ok", warnings=[("scan", run.step("scan").checks[-1])])
    assert commands() == [f"lazaret promote {ref}"]
    run.step("rebuild").status = Status.FAILED
    run.step("rebuild").checks = [Check(name="hashes", status=Status.FAILED, detail="differs")]
    assert commands() == [f"lazaret checks {ref} --status failed"]
    assert commands(busy={"alive": True, "command": "request", "step": "scan"}) == []


def test_notes_stay_visible(config: Path) -> None:
    run = saved(config, warn=False)
    run.step("scan").checks += [
        Check(name="quiet", status=Status.PASSED, detail="nothing here"),
        Check(name="loud", status=Status.PASSED, detail="note: unusual value"),
    ]
    store(config).save(run)
    text = cli(config, "status").stdout
    assert "unusual value" in text and "nothing here" not in text
    assert "nothing here" in cli(config, "status", "--all").stdout


def test_checks_by_status(config: Path) -> None:
    saved(config)
    rows = json.loads(cli(config, "checks", "--status", "warning", "--json").stdout)["checks"]
    assert [r["name"] for r in rows] == ["modelaudit"]


def test_output_drops_terminal_control_characters(config: Path) -> None:
    run = saved(config)
    run.step("scan").checks[-1].detail = "odd \x1b[2Jglobal"
    store(config).save(run)
    for command in ("status", "checks", "runs"):
        assert "\x1b[2J" not in cli(config, command).stdout


def test_init_writes_the_example_once(tmp_path: Path) -> None:
    path = tmp_path / "lazaret.yaml"
    result = cli(path, "init")
    assert result.exit_code == 0, result.output
    assert path.read_bytes() == (ROOT / "lazaret.example.yaml").read_bytes()
    load_settings(path, tmp_path / ".env")
    path.write_text("mine", encoding="utf-8")
    assert cli(path, "init").exit_code == 2
    assert path.read_text(encoding="utf-8") == "mine"


def test_missing_config_suggests_init(tmp_path: Path) -> None:
    result = cli(tmp_path / "lazaret.yaml", "status")
    assert result.exit_code == 2
    assert "lazaret init" in result.output


def test_progress_lines(capsys: pytest.CaptureFixture[str]) -> None:
    step = Step(id="scan", status=Status.PASSED)
    progress = Progress(2, shown=True, live=False)
    with progress.step("scan", lambda: step):
        pass
    with pytest.raises(RuntimeError), progress.step("rebuild", lambda: step):
        raise RuntimeError
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[1/2] scan" in captured.err and "passed" in captured.err
    assert "[2/2] rebuild" in captured.err and "stopped" in captured.err
    with Progress(1, shown=False).step("scan", lambda: step):
        pass
    assert capsys.readouterr().err == ""


def test_a_missing_review_extra_is_said_before_a_run() -> None:
    import importlib.util

    config = CONFIG.model_copy(update={"review_model": "anthropic/claude-opus-5-5"})
    lines = guidance.setup_warnings(config)
    if importlib.util.find_spec("anthropic") is None:
        assert lines and "lazaret-ml[review]" in lines[0]
    else:
        assert lines == []
    other = CONFIG.model_copy(update={"review_model": "digitalocean/some-model"})
    assert guidance.setup_warnings(other) == []


def test_the_review_extra_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("importlib.util.find_spec", lambda name: None)
    config = CONFIG.model_copy(update={"review_model": "anthropic/claude-opus-5-5"})
    assert "lazaret-ml[review]" in guidance.setup_warnings(config)[0]


def test_the_base_disk_check(tmp_path: Path) -> None:
    from lazaret_ml.preflight import base_disk

    small = CONFIG.model_copy(update={"weight_diff": WeightDiffConfig(max_base_gb=0.001)})
    assert base_disk(1000, small, tmp_path)["status"] == "passed"
    huge = CONFIG.model_copy(update={"weight_diff": WeightDiffConfig(max_base_gb=10_000_000)})
    found = base_disk(1000, huge, tmp_path / "not-yet")
    assert found["status"] == "warning"
    assert "weight_diff.max_base_gb" in found["detail"]
