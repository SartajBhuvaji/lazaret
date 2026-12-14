"""The release and CI workflows use pinned actions and hash-locked build tools."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
LOCK = ROOT / ".github" / "build-requirements.txt"


def test_every_action_is_pinned_to_a_commit() -> None:
    assert WORKFLOWS
    for workflow in WORKFLOWS:
        for line in workflow.read_text(encoding="utf-8").splitlines():
            found = re.search(r"uses:\s*(\S+)", line)
            if found:
                assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", found.group(1)), (
                    f"{workflow.name}: {line.strip()}"
                )


def test_the_build_lock_has_hashes_and_covers_the_dependencies() -> None:
    text = LOCK.read_text(encoding="utf-8")
    pinned = {
        m.group(1).lower().replace("_", "-") for m in re.finditer(r"^([\w.-]+)==", text, re.M)
    }
    assert text.count("--hash=sha256:") >= len(pinned)
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    needed = [
        re.split(r"[<>=!~\[ ;]", req, maxsplit=1)[0].lower().replace("_", "-")
        for req in [*project["project"]["dependencies"], *project["build-system"]["requires"]]
    ]
    assert {"build", "twine", *needed} <= pinned


def test_the_builds_install_only_from_the_lock() -> None:
    for workflow in WORKFLOWS:
        text = workflow.read_text(encoding="utf-8")
        for line in text.splitlines():
            if "pip install" in line and "tox" not in line:
                assert "--require-hashes -r .github/build-requirements.txt" in line or (
                    "--no-build-isolation --no-deps ." in line
                ), f"{workflow.name}: {line.strip()}"
        assert "python -m build\n" not in text
