"""Whether CI's code jobs need to run for this event (.github/workflows/ci.yml).

    python scripts/ci_changes.py pull_request BASE_SHA HEAD_SHA
    python scripts/ci_changes.py push SHA OWNER/REPO
    python scripts/ci_changes.py call

Writes ``code=true`` or ``code=false`` to $GITHUB_OUTPUT (or stdout) and prints why.

- A pull request skips the code jobs only when every changed file is an added or
  modified file on a short list that nothing builds, packages or tests. Renames,
  deletions, anything else, and any doubt run everything.
- A push to main skips them only when the pushed commit is the merge commit of a pull
  request merged into main: the release workflow runs the full CI on main before it
  tags. A direct push, or one whose pull request cannot be confirmed, runs everything.
- A call from the release workflow always runs everything.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from typing import Any

# Files with no build, package or test input. README.md and CHANGELOG.md are in the
# sdist, docs/results/ is read by the tests, so none of those are here.
DOCS_ONLY = (
    re.compile(r"docs/[^/]+\.md"),
    re.compile(r"SECURITY\.md"),
    re.compile(r"CONTRIBUTING\.md"),
)
BRANCH = "main"


def docs_only(name_status: str) -> tuple[bool, str]:
    """Whether a ``git diff --name-status`` listing only touches DOCS_ONLY files, and
    why not when it does not."""
    lines = [line for line in name_status.splitlines() if line.strip()]
    if not lines:
        return False, "no changed files found"
    for line in lines:
        status, *paths = line.split("\t")
        if status not in ("M", "A") or len(paths) != 1:
            return False, f"{line.replace(chr(9), ' ')}: not a plain change to a docs file"
        if not any(p.fullmatch(paths[0]) for p in DOCS_ONLY):
            return False, f"{paths[0]} can affect the build or tests"
    return True, f"{len(lines)} docs file(s) only"


def merged_pull(sha: str, pulls: list[dict[str, Any]]) -> int | None:
    """The pull request merged into main whose merge commit is ``sha``, if any."""
    for pull in pulls:
        if (
            pull.get("merged_at")
            and pull.get("merge_commit_sha") == sha
            and (pull.get("base") or {}).get("ref") == BRANCH
        ):
            return int(pull["number"])
    return None


def _out(*command: str) -> str:
    """A command's output: git, gh or docker from PATH, as on the runner."""
    return subprocess.run(list(command), check=True, capture_output=True, text=True).stdout  # noqa: S603


def _git(*args: str) -> str:
    return _out("git", *args)


def _pulls(repo: str, sha: str) -> list[dict[str, Any]]:
    out = _out("gh", "api", f"repos/{repo}/commits/{sha}/pulls")
    found = json.loads(out)
    return found if isinstance(found, list) else []


def decide(
    argv: Sequence[str],
    git: Callable[..., str] = _git,
    pulls: Callable[[str, str], list[dict[str, Any]]] = _pulls,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[bool, str]:
    """(run the code jobs, why) for the command line arguments."""
    mode = argv[0] if argv else ""
    if mode == "pull_request" and len(argv) == 3:
        try:
            listing = git("diff", "--name-status", "--find-renames", f"{argv[1]}...{argv[2]}")
        except (subprocess.CalledProcessError, OSError) as exc:
            return True, f"could not list the changes ({exc}): running everything"
        only, why = docs_only(listing)
        return (not only), why
    if mode == "push" and len(argv) == 3:
        sha, repo = argv[1], argv[2]
        # The commit's pull request can take a moment to show up after the push.
        for attempt in range(3):
            try:
                number = merged_pull(sha, pulls(repo, sha))
            except (subprocess.CalledProcessError, OSError, ValueError) as exc:
                return True, f"could not look up pull requests ({exc}): running everything"
            if number is not None:
                return False, f"merge commit of #{number}: the release workflow tests it"
            if attempt < 2:
                sleep(5)
        return True, "not the merge commit of a pull request: a direct push"
    return True, "full run"


def main(argv: Sequence[str]) -> int:
    run, why = decide(argv)
    print(f"code jobs: {'run' if run else 'skip'} ({why})")
    line = f"code={'true' if run else 'false'}\n"
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write(line)
    else:
        sys.stdout.write(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
