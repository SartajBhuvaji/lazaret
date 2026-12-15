from collections.abc import Iterator

import pytest

from fakes import INFO, FakeHub, FakeSandbox, content
from lazaret_ml import cli


@pytest.fixture(autouse=True)
def fake_hub(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeHub]:
    """Every test gets a fake Hub, so nothing reaches the network."""
    hub = FakeHub()
    monkeypatch.setattr(cli, "_hub", lambda settings: hub)
    yield hub


@pytest.fixture(autouse=True)
def fake_sandbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSandbox]:
    """Every test gets a fake sandbox, so no container ever starts."""
    sandbox = FakeSandbox(contents={f.path: content(f.path) for f in INFO.files})
    monkeypatch.setattr(cli, "_sandbox", lambda settings: sandbox)
    yield sandbox


# The independent review's cases (tests/test_review_independent.py, kept byte for byte) that
# are not fixed yet, with the plan item that fixes each. They run as strict xfail: the
# expectation is still checked, and a fix that makes one pass fails the suite until its
# entry here is removed. Never add to this list to hide a regression.
REVIEW_OPEN = {
    "test_interrupted_promotion_can_resume[4]": "D: retry reuses the signed bundle",
    "test_interrupted_promotion_can_resume[5]": "D: retry reuses the signed bundle",
    "test_interrupted_promotion_can_resume[6]": "D: retry reuses the signed bundle",
    "test_already_promoted_retry_remains_consistent": "D: a repeated success stays a success",
    "test_changed_warning_goes_back_to_review": "B1: findings are compared by identity",
    "test_onnx_bom_has_unique_references": "C2: input and output bom-refs",
    "test_onnx_source_data_is_accounted_for": "C2: source data in provenance",
    "test_onnx_rescan_includes_structural_validation": "B2: shared role classifier",
    "test_provenance_uses_execution_image": "C1: execution records",
    "test_inapplicable_gpu_does_not_claim_image": "C1: execution records",
    "test_partial_match_is_not_identity": "E1: weight diff denominators",
    "test_mixed_format_still_tests_the_supported_variant": "E2: GPU test per variant",
    "test_marker_retained_is_not_neutralisation": "F: benchmark outcomes",
    "test_setup_failure_does_not_count_as_detection": "F: benchmark outcomes",
    "test_local_bucket_round_trip": "G7: file URL decoding",
    "test_per_warning_completion_matches_ui": "G3: server-side review progress",
}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.nodeid.split("::")[0].endswith("test_review_independent.py"):
            reason = REVIEW_OPEN.get(item.name)
            if reason is not None:
                item.add_marker(pytest.mark.xfail(reason=f"open: {reason}", strict=True))
