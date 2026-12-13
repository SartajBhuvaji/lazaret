"""Resolve-and-pin checks, against a fake Hub. No network."""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from lazaret_ml.config import Config, Secrets
from lazaret_ml.hub import Account, HubError, ModelInfo, RepoFile
from lazaret_ml.resolve import classify, run_resolve
from lazaret_ml.runs import Mode, RunState, Status, new_run
from lazaret_ml.source import parse_model_ref

NOW = datetime(2026, 12, 12, tzinfo=UTC)
COMMIT = "607a30d783dfa663caf39e06633721c8d4cfcd7e"
SHA = "c" * 64


def file(path: str) -> RepoFile:
    return RepoFile(path=path, size=10, blob_id="b", sha256=SHA if "." in path else None)


INFO = ModelInfo(
    repo_id="org/model",
    commit=COMMIT,
    author="org",
    created_at=NOW - timedelta(days=400),
    last_modified=NOW - timedelta(days=100),
    gated=False,
    disabled=False,
    private=False,
    license="mit",
    license_name=None,
    files=(
        file(".gitattributes"),
        file("README.md"),
        file("config.json"),
        file("tokenizer.json"),
        file("model.safetensors"),
    ),
    config={"model_type": "llama"},
)
ACCOUNT = Account(name="org", kind="user", created_at=NOW - timedelta(days=1000), num_models=12)

CONFIG = Config.model_validate(
    {
        "storage": {
            "trusted_bucket": "s3://b/models/",
            "quarantine_bucket": "s3://b/quarantine/",
            "region": "us-west-2",
        },
        "policy": {
            "allowed_formats": ["safetensors", "gguf", "pytorch-pickle"],
            "allowed_licenses": ["mit", "apache-2.0", "llama3"],
        },
    }
)


@dataclass
class FakeHub:
    info: ModelInfo | HubError = INFO
    account_: Account | HubError | None = ACCOUNT
    oldest: datetime | HubError | None = NOW - timedelta(days=900)
    calls: list[Any] = field(default_factory=list)

    def model_info(self, repo_id: str, revision: str) -> ModelInfo:
        self.calls.append(("model_info", repo_id, revision))
        if isinstance(self.info, HubError):
            raise self.info
        return self.info

    def account(self, name: str) -> Account | None:
        self.calls.append(("account", name))
        if isinstance(self.account_, HubError):
            raise self.account_
        return self.account_

    def oldest_model_created(self, author: str) -> datetime | None:
        self.calls.append(("oldest", author))
        if isinstance(self.oldest, HubError):
            raise self.oldest
        return self.oldest


def resolve(
    hub: FakeHub | None = None,
    ref: str = "org/model",
    revision: str | None = None,
    secrets: Secrets | None = None,
    config: Config = CONFIG,
) -> RunState:
    run = new_run(parse_model_ref(ref, revision), Mode.NORMAL)
    run_resolve(run, config, secrets or Secrets(), hub or FakeHub(), now=NOW)
    return run


def check(run: RunState, name: str) -> tuple[Status, str]:
    found = next(c for c in run.step("resolve").checks if c.name == name)
    return found.status, found.detail


def test_clean_model_passes_and_pins_commit() -> None:
    run = resolve()
    step = run.step("resolve")
    assert [c.name for c in step.checks] == [
        "commit",
        "access",
        "author",
        "license",
        "formats",
        "remote-code",
    ]
    assert all(c.status is Status.PASSED for c in step.checks), step.checks
    assert step.status is Status.PASSED
    assert run.source.commit == COMMIT
    assert run.stopped is None


def test_hub_unavailable_fails_every_check_and_stops() -> None:
    run = resolve(FakeHub(info=HubError("unavailable", "cannot reach the Hub")))
    step = run.step("resolve")
    assert all(c.status is Status.FAILED for c in step.checks)
    assert len(step.checks) == 6
    assert step.status is Status.FAILED
    assert run.source.commit is None
    assert run.stopped is not None
    assert "cannot reach the Hub" in run.stopped


def test_requested_commit_must_match() -> None:
    other = "f" * 40
    run = resolve(revision=other)
    assert check(run, "commit")[0] is Status.FAILED
    assert run.source.commit is None
    assert run.stopped is not None


def test_requested_commit_that_matches_passes() -> None:
    run = resolve(revision=COMMIT)
    assert check(run, "commit") == (Status.PASSED, f"{COMMIT} is {COMMIT}")


def test_repo_redirect_is_a_warning() -> None:
    run = resolve(FakeHub(info=replace(INFO, repo_id="neworg/model")))
    status, detail = check(run, "commit")
    assert status is Status.WARNING
    assert "redirects to neworg/model" in detail
    assert run.source.commit == COMMIT


def test_disabled_model_fails_and_stops() -> None:
    run = resolve(FakeHub(info=replace(INFO, disabled=True)))
    assert check(run, "access")[0] is Status.FAILED
    assert run.stopped is not None


def test_gated_without_token_is_a_setup_failure() -> None:
    run = resolve(FakeHub(info=replace(INFO, gated=True)))
    status, detail = check(run, "access")
    assert status is Status.FAILED
    assert "HF_TOKEN" in detail
    assert run.stopped is None  # setup failure: the run carries on
    assert "check resolve/access is failed" in run.promotion_blockers()


def test_gated_with_token_passes() -> None:
    secrets = Secrets({"HF_TOKEN": "hf_x"})
    run = resolve(FakeHub(info=replace(INFO, gated=True)), secrets=secrets)
    assert check(run, "access")[0] is Status.PASSED


def test_missing_account_fails_and_stops() -> None:
    run = resolve(FakeHub(account_=None))
    assert check(run, "author") == (Status.FAILED, "account org does not exist")
    assert run.stopped is not None


def test_account_lookup_error_is_a_setup_failure() -> None:
    run = resolve(FakeHub(account_=HubError("unavailable", "the Hub returned 503")))
    status, detail = check(run, "author")
    assert status is Status.FAILED
    assert "503" in detail
    assert run.stopped is None


def test_new_account_is_a_warning() -> None:
    account = replace(ACCOUNT, created_at=NOW - timedelta(days=3))
    status, detail = check(resolve(FakeHub(account_=account)), "author")
    assert status is Status.WARNING
    assert "account is 3 days old" in detail


def test_account_age_cutoff_comes_from_config() -> None:
    account = replace(ACCOUNT, created_at=NOW - timedelta(days=40))
    info = replace(INFO, created_at=NOW - timedelta(days=35))
    strict = CONFIG.model_copy(
        update={"policy": CONFIG.policy.model_copy(update={"recent_days": 60})}
    )
    hub = FakeHub(info=info, account_=account)
    assert check(resolve(hub), "author")[0] is Status.PASSED
    assert check(resolve(hub, config=strict), "author")[0] is Status.WARNING


def test_org_dated_by_oldest_model() -> None:
    org = Account(name="org", kind="org", created_at=None, num_models=5)
    hub = FakeHub(account_=org, oldest=NOW - timedelta(days=5))
    status, detail = check(resolve(hub), "author")
    assert status is Status.WARNING
    assert "oldest model in the namespace is 5 days old" in detail
    assert ("oldest", "org") in hub.calls


def test_org_that_cannot_be_dated_is_a_warning() -> None:
    org = Account(name="org", kind="org", created_at=None, num_models=5)
    status, detail = check(resolve(FakeHub(account_=org, oldest=None)), "author")
    assert status is Status.WARNING
    assert "cannot tell how old" in detail


def test_repo_older_than_account_is_a_warning() -> None:
    account = replace(ACCOUNT, created_at=NOW - timedelta(days=100))
    status, detail = check(resolve(FakeHub(account_=account)), "author")
    assert status is Status.WARNING
    assert "re-registered" in detail


def test_new_repo_is_a_warning() -> None:
    info = replace(INFO, created_at=NOW - timedelta(days=2))
    status, detail = check(resolve(FakeHub(info=info)), "author")
    assert status is Status.WARNING
    assert "repo is 2 days old" in detail


def test_author_with_no_other_models_is_a_warning() -> None:
    status, detail = check(resolve(FakeHub(account_=replace(ACCOUNT, num_models=1))), "author")
    assert status is Status.WARNING
    assert "no other models" in detail


def test_several_author_warnings_are_listed_together() -> None:
    account = replace(ACCOUNT, created_at=NOW - timedelta(days=3), num_models=0)
    _, detail = check(resolve(FakeHub(account_=account)), "author")
    assert "account is 3 days old" in detail
    assert "no other models" in detail


@pytest.mark.parametrize(
    ("owner", "looks_like"),
    [
        ("meta-lIama", "meta-llama"),
        ("metallama", "meta-llama"),
        ("mlcrosoft", "microsoft"),
        ("micr0soft", "microsoft"),
        ("mistraiai", "mistralai"),
        ("nvidla", "nvidia"),
        ("Qvven", "Qwen"),
    ],
)
def test_lookalike_author_is_a_warning(owner: str, looks_like: str) -> None:
    info = replace(INFO, repo_id=f"{owner}/model", author=owner)
    account = replace(ACCOUNT, name=owner)
    status, detail = check(
        resolve(FakeHub(info=info, account_=account), ref=f"{owner}/model"), "author"
    )
    assert status is Status.WARNING
    assert f"looks like {looks_like}" in detail


@pytest.mark.parametrize("owner", ["meta-llama", "Qwen", "qwen", "my-lab", "facebookai"])
def test_real_or_unrelated_authors_are_not_lookalikes(owner: str) -> None:
    info = replace(INFO, repo_id=f"{owner}/model", author=owner)
    account = replace(ACCOUNT, name=owner)
    run = resolve(FakeHub(info=info, account_=account), ref=f"{owner}/model")
    assert check(run, "author")[0] is Status.PASSED


def test_author_mismatch_is_a_warning() -> None:
    status, detail = check(resolve(FakeHub(info=replace(INFO, author="someone-else"))), "author")
    assert status is Status.WARNING
    assert "someone-else" in detail


@pytest.mark.parametrize(
    ("license_", "license_name", "expected"),
    [
        ("MIT", None, Status.PASSED),
        ("other", "llama3", Status.PASSED),
        ("cc-by-nc-4.0", None, Status.FAILED),
        ("other", None, Status.FAILED),
        (None, None, Status.FAILED),
    ],
)
def test_license(license_: str | None, license_name: str | None, expected: Status) -> None:
    info = replace(INFO, license=license_, license_name=license_name)
    run = resolve(FakeHub(info=info))
    assert check(run, "license")[0] is expected
    assert (run.stopped is not None) is (expected is Status.FAILED)


@pytest.mark.parametrize(
    "path",
    [
        "model.onnx",
        "tf_model.h5",
        "flax_model.msgpack",
        "model.pkl",
        "weights.npz",
        "64-8bits.tflite",
    ],
)
def test_unsupported_format_fails_closed(path: str) -> None:
    info = replace(INFO, files=(*INFO.files, file(path)))
    run = resolve(FakeHub(info=info))
    status, detail = check(run, "formats")
    assert status is Status.FAILED
    assert f"not supported yet: {path}" in detail
    assert run.stopped is not None


def test_format_not_allowed_by_policy() -> None:
    strict = CONFIG.model_copy(
        update={"policy": CONFIG.policy.model_copy(update={"allowed_formats": ["safetensors"]})}
    )
    info = replace(INFO, files=(*INFO.files, file("pytorch_model.bin")))
    status, detail = check(resolve(FakeHub(info=info), config=strict), "formats")
    assert status is Status.FAILED
    assert "pytorch_model.bin (pytorch-pickle)" in detail


def test_no_weights_fails() -> None:
    info = replace(INFO, files=(file("README.md"), file("config.json")))
    assert check(resolve(FakeHub(info=info)), "formats") == (
        Status.FAILED,
        "no model weights found",
    )


@pytest.mark.parametrize(
    "path",
    [
        "../evil.safetensors",
        "/abs.safetensors",
        "a\\b.safetensors",
        "c:model.gguf",
        "a//b.gguf",
        "x\x00.gguf",
    ],
)
def test_unsafe_paths_fail(path: str) -> None:
    info = replace(INFO, files=(*INFO.files, file(path)))
    status, detail = check(resolve(FakeHub(info=info)), "formats")
    assert status is Status.FAILED
    assert "unsafe file paths" in detail


def test_weights_counted_by_format() -> None:
    info = replace(
        INFO, files=(*INFO.files, file("model-q4.gguf"), file("model-00002.safetensors"))
    )
    assert check(resolve(FakeHub(info=info)), "formats") == (
        Status.PASSED,
        "1 gguf, 2 safetensors",
    )


def test_python_file_is_a_remote_code_warning() -> None:
    info = replace(INFO, files=(*INFO.files, file("modeling_custom.py")))
    run = resolve(FakeHub(info=info))
    status, detail = check(run, "remote-code")
    assert status is Status.WARNING
    assert "modeling_custom.py" in detail
    assert run.stopped is None
    assert run.step("resolve").status is Status.WARNING


def test_auto_map_is_a_remote_code_warning() -> None:
    info = replace(INFO, config={"auto_map": {"AutoModel": "x.Y"}})
    assert "auto_map in config.json" in check(resolve(FakeHub(info=info)), "remote-code")[1]


def test_tokenizer_auto_map_is_a_remote_code_warning() -> None:
    info = replace(INFO, config={"tokenizer_config": {"auto_map": {"AutoTokenizer": ["x.Y"]}}})
    detail = check(resolve(FakeHub(info=info)), "remote-code")[1]
    assert "auto_map in tokenizer_config.json" in detail


def test_warning_run_needs_sign_off() -> None:
    info = replace(INFO, files=(*INFO.files, file("modeling_custom.py")))
    run = resolve(FakeHub(info=info))
    assert "1 warning(s) need sign-off (0/1 approvals)" in run.promotion_blockers()


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("model.safetensors", "safetensors"),
        ("sub/model-q4_K_M.GGUF", "gguf"),
        ("pytorch_model.bin", "pytorch-pickle"),
        ("model.pt", "pytorch-pickle"),
        ("tokenizer.model", "data"),
        ("chat_template.jinja", "data"),
        ("merges.txt", "data"),
        ("LICENSE", "docs"),
        ("assets/plot.png", "docs"),
        ("modeling.py", "code"),
        ("model.onnx", None),
        ("random.model", None),
    ],
)
def test_classify(path: str, kind: str | None) -> None:
    assert classify(path) == kind


def test_resolve_reruns_cleanly() -> None:
    run = new_run(parse_model_ref("org/model"))
    hub = FakeHub()
    run_resolve(run, CONFIG, Secrets(), hub, now=NOW)
    run_resolve(run, CONFIG, Secrets(), hub, now=NOW)
    assert len(run.step("resolve").checks) == 6
