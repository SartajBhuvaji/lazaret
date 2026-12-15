"""`lazaret verify --policy`: the consumer's own rules, checked on the signed manifest."""

import json
from pathlib import Path

import pytest

from lazaret_ml import approver_keys
from lazaret_ml.config import Config
from lazaret_ml.runs import Check, RunState, Status
from lazaret_ml.trust.consumer import ConsumerPolicy, PolicyError, load_policy
from lazaret_ml.trust.verify import CHECKS, FileReader, Verification, verify_promoted
from test_promote import config_for, key, passed_run, promote, target
from test_verify import cli, location, public

__all__ = ["key"]  # the fixture, used by name

ANA_PRIVATE, ANA_PUBLIC = approver_keys.generate()


def warned(tmp_path: Path) -> RunState:
    run = passed_run(tmp_path)
    scan = run.step("scan")
    scan.checks.append(Check(name="modelaudit", status=Status.WARNING, detail="odd global"))
    scan.status = Status.WARNING
    return run


def team_config(tmp_path: Path, key: Path) -> Config:
    data = config_for(tmp_path, key, ["ana@example.com"]).model_dump(mode="json")
    data["approvals"]["keys"] = {"ana@example.com": ANA_PUBLIC}
    return Config.model_validate(data)


def verify(tmp_path: Path, key: Path, policy: ConsumerPolicy | None) -> Verification:
    folder = target(tmp_path)
    return verify_promoted(
        location(folder), FileReader(folder), public(key), tmp_path / "out", policy
    )


def policy_check(result: Verification) -> tuple[Status, str]:
    [found] = [(c.status, c.detail) for c in result.checks if c.name == "policy"]
    return found


@pytest.fixture
def single(tmp_path: Path, key: Path) -> Path:
    run = warned(tmp_path)
    run.sign_off("ana@example.com", "checked")
    promote(tmp_path, run, config_for(tmp_path, key, ["ana@example.com"]))
    assert run.promoted is not None
    return tmp_path


@pytest.fixture
def team(tmp_path: Path, key: Path) -> Path:
    run = warned(tmp_path)
    approval = run.sign_off("ana@example.com", "checked")
    approval.signature = approver_keys.sign(run, approval, ANA_PRIVATE)
    promote(tmp_path, run, team_config(tmp_path, key))
    assert run.promoted is not None
    return tmp_path


def test_no_policy_adds_no_check(single: Path, key: Path) -> None:
    result = verify(single, key, None)
    assert result.verified
    assert [c.name for c in result.checks] == list(CHECKS)


def test_the_gate_policy_alone_passes(single: Path, key: Path) -> None:
    result = verify(single, key, ConsumerPolicy())
    assert result.verified, result.checks
    assert policy_check(result) == (Status.PASSED, "the manifest meets the consumer policy")


@pytest.mark.parametrize(
    ("policy", "problem"),
    [
        (ConsumerPolicy(warnings="none"), "warning scan/modelaudit (policy allows none)"),
        (ConsumerPolicy(warnings="routine"), "warning scan/modelaudit is a finding"),
        (
            ConsumerPolicy(forbid_warnings=["scan/modelaudit"]),
            "warning scan/modelaudit is forbidden by the policy",
        ),
        (
            ConsumerPolicy(min_approvers=2),
            "warning scan/modelaudit has 1 approver(s), the policy needs 2",
        ),
        (ConsumerPolicy(signed_approvals=True), "the gate was not in team mode"),
        (ConsumerPolicy(passed_steps=["scan"]), "step scan is warning, not passed"),
        (ConsumerPolicy(allowed_kinds=["safetensors"]), "config.json is data"),
    ],
)
def test_stricter_rules_fail_verification(
    single: Path, key: Path, policy: ConsumerPolicy, problem: str
) -> None:
    result = verify(single, key, policy)
    assert not result.verified
    status, detail = policy_check(result)
    assert status is Status.FAILED
    assert problem in detail


def test_signed_approvals_from_team_mode_pass(team: Path, key: Path) -> None:
    result = verify(team, key, ConsumerPolicy(signed_approvals=True, min_approvers=1))
    assert result.verified, result.checks
    bom = json.loads((team / "out" / "model" / "lazaret.cdx.json").read_text("utf-8"))
    props = {p["name"]: p["value"] for p in bom["properties"]}
    assert props["lazaret:approvals_mode"] == "team"
    assert props["lazaret:approval:1:signed"] == "true"
    assert props["lazaret:approval:1:covers"] == "scan/modelaudit"


def test_an_unsigned_approval_in_team_mode_does_not_count(tmp_path: Path, key: Path) -> None:
    """Promotion refuses it anyway; the manifest of an older team-mode run could still
    carry one, and the policy must not count it."""
    from lazaret_ml.trust import consumer

    manifest = tmp_path / "bom.json"
    manifest.write_text(
        json.dumps(
            {
                "properties": [
                    {"name": "lazaret:approvals_mode", "value": "team"},
                    {"name": "lazaret:warning:scan/x", "value": "finding: odd"},
                    {"name": "lazaret:approval:1:by", "value": "ana@example.com"},
                    {"name": "lazaret:approval:1:covers", "value": "scan/x"},
                    {"name": "lazaret:approval:1:signed", "value": "false"},
                ]
            }
        ),
        encoding="utf-8",
    )
    problems = consumer.check(ConsumerPolicy(signed_approvals=True, min_approvers=1), manifest)
    assert problems == ["warning scan/x has 0 signed approver(s), the policy needs 1"]


def test_policy_is_not_read_from_a_manifest_whose_signature_failed(single: Path, key: Path) -> None:
    from lazaret_ml.trust.verify import Signer

    folder = target(single)
    result = verify_promoted(
        location(folder),
        FileReader(folder),
        Signer(public_key=single / "missing.pem"),
        single / "out",
        ConsumerPolicy(),
    )
    assert policy_check(result) == (Status.FAILED, "not run: the signature did not verify")


def test_policy_file(tmp_path: Path) -> None:
    path = tmp_path / "policy.yaml"
    path.write_text("warnings: routine\nmin_approvers: 2\n", encoding="utf-8")
    assert load_policy(path) == ConsumerPolicy(warnings="routine", min_approvers=2)
    path.write_text("warnings: sometimes\n", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_policy(path)
    path.write_text("unknown_rule: 1\n", encoding="utf-8")
    with pytest.raises(PolicyError):
        load_policy(path)


def test_cli_policy(single: Path, key: Path) -> None:
    policy = single / "policy.yaml"
    policy.write_text("warnings: none\n", encoding="utf-8")
    folder = location(target(single))
    pem = str(key.parent / "public.pem")
    result = cli(folder, "--public-key", pem, "--policy", str(policy), "--json")
    assert result.exit_code == 1
    data = json.loads(result.stdout)
    assert data["verified"] is False
    assert data["checks"][-1]["name"] == "policy"
    policy.write_text("warnings: [", encoding="utf-8")
    broken = cli(folder, "--public-key", pem, "--policy", str(policy), "--json")
    assert broken.exit_code == 2
    assert "cannot read the policy" in json.loads(broken.stdout)["error"]
