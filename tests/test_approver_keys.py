"""Team mode: approvals signed with each reviewer's own key; single-operator mode."""

import json
from pathlib import Path

import pytest

from lazaret_ml import approver_keys, decisions
from lazaret_ml.config import SECRET_NAMES, ConfigError, load_config
from lazaret_ml.runs import Approval, Check, Status
from test_decisions import CONFIG, cli, saved, store

ANA_PRIVATE, ANA_PUBLIC = approver_keys.generate()
BEN_PRIVATE, BEN_PUBLIC = approver_keys.generate()

TEAM = CONFIG.replace(
    "approvals:\n  required: 1\n",
    f"approvals:\n  required: 2\n  keys:\n    ana@example.com: {ANA_PUBLIC}\n"
    f"    Ben@Example.com: {BEN_PUBLIC}\n",
)


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in [*SECRET_NAMES, "LAZARET_APPROVER", "LAZARET_APPROVER_KEY"]:
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "lazaret.yaml"
    path.write_text(CONFIG, encoding="utf-8")
    return path


@pytest.fixture
def team(config: Path) -> Path:
    config.write_text(TEAM, encoding="utf-8")
    return config


def approve(config: Path, who: str, key: str | None, *extra: str):  # type: ignore[no-untyped-def]
    env = {"LAZARET_APPROVER_KEY": key} if key is not None else {}
    return cli(
        config,
        "approve",
        saved_id(config),
        "--check",
        "scan/modelaudit",
        "--reason",
        "checked",
        "--by",
        who,
        "--json",
        *extra,
        env=env,
    )


def saved_id(config: Path) -> str:
    [run_id] = [p.name for p in (config.parent / "runs").iterdir() if p.is_dir()]
    return run_id


def test_keys_parse_and_round_trip() -> None:
    assert approver_keys.public_of(ANA_PRIVATE) == ANA_PUBLIC
    assert approver_keys.check_public(ANA_PUBLIC) == ANA_PUBLIC
    for bad in ["ana", "ed25519:", "ed25519:!!!", "ed25519:" + "QUFB" * 3, ANA_PRIVATE]:
        with pytest.raises(approver_keys.ApproverKeyError):
            approver_keys.check_public(bad)


@pytest.mark.parametrize(
    ("approvals", "message"),
    [
        ("approvals:\n  required: 2\n  approvers: [a@x.com, b@x.com]\n", "without approvals.keys"),
        (
            f"approvals:\n  approvers: [a@x.com]\n  keys:\n    c@x.com: {ANA_PUBLIC}\n",
            "names people not in approvals.approvers",
        ),
        (
            f"approvals:\n  approvers: [a@x.com, b@x.com]\n  keys:\n    a@x.com: {ANA_PUBLIC}\n",
            "every approver needs a key; missing: b@x.com",
        ),
        ("approvals:\n  approvers: [a@x.com]\n  keys:\n    a@x.com: nope\n", "must start with"),
    ],
)
def test_config_rules(tmp_path: Path, approvals: str, message: str) -> None:
    text = CONFIG.split("approvals:")[0] + approvals
    (tmp_path / "lazaret.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ConfigError, match=message):
        load_config(tmp_path / "lazaret.yaml")


def test_team_mode_needs_each_reviewer_to_sign(team: Path) -> None:
    run = saved(team)
    first = approve(team, "ana@example.com", ANA_PRIVATE)
    assert first.exit_code == 0, first.output
    data = json.loads(first.stdout)
    assert data["approvals"][0]["signature"]
    assert data["review"]["mode"] == "team"
    assert data["promotable"] is False  # 1 of 2
    second = approve(team, "ben@example.com", BEN_PRIVATE)
    assert second.exit_code == 0, second.output
    assert json.loads(second.stdout)["promotable"] is True
    loaded = store(team).load(run.run_id, require_mac=True)
    approvals = load_config(team).approvals
    assert not loaded.promotion_blockers(approvals.required, approvals.approvers, approvals.keys)


@pytest.mark.parametrize(
    ("key", "message"),
    [
        (None, "team mode: set LAZARET_APPROVER_KEY"),
        (BEN_PRIVATE, "LAZARET_APPROVER_KEY is not the key listed for ana@example.com"),
        ("ed25519-private:abc", "LAZARET_APPROVER_KEY: "),
    ],
)
def test_approving_without_your_own_key_is_refused(
    team: Path, key: str | None, message: str
) -> None:
    run = saved(team)
    result = approve(team, "ana@example.com", key)
    assert result.exit_code != 0
    assert message in result.output
    assert store(team).load(run.run_id).approvals == []


def test_forged_approvals_do_not_count(team: Path) -> None:
    """Someone with the run state key, but not the reviewers' keys, writes approvals."""
    run = saved(team)
    approvals = load_config(team).approvals
    [(step_id, check)] = run.warnings()
    genuine = run.sign_off("ana@example.com", "checked", warnings=[(step_id, check)])
    genuine.signature = approver_keys.sign(run, genuine, ANA_PRIVATE)
    unsigned = run.sign_off("ben@example.com", "typed my name", warnings=[(step_id, check)])
    assert run.approvers_of(step_id, check, approvals.approvers, approvals.keys) == [
        "ana@example.com"
    ]
    # Ana's signature copied onto an approval in Ben's name.
    unsigned.signature = genuine.signature
    assert not run.approval_counts(unsigned, approvals.keys)
    # Ben's own key, but over another reason than the one recorded.
    unsigned.signature = approver_keys.sign(
        run, unsigned.model_copy(update={"reason": "other"}), BEN_PRIVATE
    )
    assert not run.approval_counts(unsigned, approvals.keys)
    # A signature over another run.
    other = saved(team)
    moved = Approval.model_validate(genuine.model_dump())
    assert not other.approval_counts(moved, approvals.keys)
    assert run.promotion_blockers(approvals.required, approvals.approvers, approvals.keys)
    # Without keys (single operator) the same records would count.
    assert not run.promotion_blockers(1, approvals.approvers)


def test_reservation_counts_signed_approvals_only(team: Path) -> None:
    run = saved(team)
    approvals = load_config(team).approvals
    run.sign_off("ana@example.com", "checked")
    run.sign_off("ben@example.com", "checked")
    store(team).save(run)
    reservation, blockers = store(team).reserve_publication(
        run, approvals.required, approvals.approvers, keys=approvals.keys
    )
    assert reservation is None
    assert blockers[-1].startswith("1 warning(s) need sign-off: scan/modelaudit (0/2)")


def test_single_operator_mode_is_unchanged_and_says_so(config: Path) -> None:
    run = saved(config)
    result = approve(config, "ana@example.com", None)
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout)
    assert data["approvals"][0]["signature"] == ""
    assert data["review"]["mode"] == "single-operator"
    assert data["promotable"] is True
    assert store(config).load(run.run_id).approvals[0].by == "ana@example.com"


def test_rejection_needs_no_key(team: Path) -> None:
    run = saved(team)
    rejected = decisions.reject(
        store(team), load_config(team).approvals, run.run_id, "ana@example.com", "no"
    )
    assert rejected.rejected is not None


def test_approver_key_command(tmp_path: Path, config: Path) -> None:
    out = tmp_path / "ana.key"
    result = cli(config, "approver-key", "--out", str(out))
    assert result.exit_code == 0, result.output
    private = out.read_text(encoding="utf-8").strip()
    assert private.startswith(approver_keys.PRIVATE_PREFIX)
    assert approver_keys.public_of(private) in result.stdout
    assert private not in result.stdout
    again = cli(config, "approver-key", "--out", str(out))
    assert again.exit_code != 0 and "not overwriting" in again.output
    assert out.read_text(encoding="utf-8").strip() == private


def test_review_warning_check(team: Path) -> None:
    """A changed warning needs a new signed approval, as in single-operator mode."""
    run = saved(team)
    approvals = load_config(team).approvals
    [(step_id, check)] = run.warnings()
    approval = run.sign_off("ana@example.com", "checked")
    approval.signature = approver_keys.sign(run, approval, ANA_PRIVATE)
    assert run.approvers_of(step_id, check, approvals.approvers, approvals.keys)
    run.step("scan").checks[-1] = Check(name="modelaudit", status=Status.WARNING, detail="new")
    [(step_id, changed)] = run.warnings()
    assert not run.approvers_of(step_id, changed, approvals.approvers, approvals.keys)
