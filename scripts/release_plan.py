"""What the release workflow releases (.github/workflows/release.yml, job ``plan``).

    python scripts/release_plan.py OWNER/REPO

Reads the merged pull request from the environment (PR_NUMBER, PR_LABELS as JSON,
PR_MERGE_SHA) and the checkout of main, with tags. Writes ``release``, ``sha``,
``level`` and ``pulls`` to $GITHUB_OUTPUT (or stdout).

Every release covers main as it is when the run starts: every pull request merged since
the last vX.Y.Z tag, whichever run they triggered. Runs are serialized, and GitHub keeps
only the newest waiting run, so a run that was replaced, or that found main already
released, leaves nothing unreleased and releases nothing twice. The bump is the largest
version label among those pull requests; a pull request without exactly one fails the
plan rather than guess.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

LEVELS = ("patch", "minor", "major")
BRANCH = "main"
_TAG = re.compile(r"v(\d+)\.(\d+)\.(\d+)")


class PlanError(Exception):
    pass


@dataclass
class Plan:
    release: bool
    sha: str
    reason: str
    level: str = ""
    pulls: dict[int, str] = field(default_factory=dict)


def last_tag(tags: Sequence[str]) -> str | None:
    versions = [(tuple(int(p) for p in m.groups()), t) for t in tags if (m := _TAG.fullmatch(t))]
    return max(versions)[1] if versions else None


def level_of(number: int, labels: Sequence[str]) -> str:
    found = sorted(set(labels) & set(LEVELS))
    if len(found) != 1:
        raise PlanError(f"#{number} needs exactly one of {', '.join(LEVELS)}; it has {found}")
    return found[0]


def plan(
    git: Callable[..., str],
    pulls_of: Callable[[str], list[dict[str, Any]]],
    *,
    head: str,
    number: int,
    labels: Sequence[str],
    merge_sha: str,
    direct: Sequence[str] = (),
    sleep: Callable[[float], None] = time.sleep,
) -> Plan:
    """The release for main at ``head`` after pull request ``number`` merged as
    ``merge_sha``."""

    def ancestor(older: str, newer: str) -> bool:
        try:
            git("merge-base", "--is-ancestor", older, newer)
        except subprocess.CalledProcessError:
            return False
        return True

    if not ancestor(merge_sha, head):
        raise PlanError(f"#{number}'s merge commit {merge_sha} is not on {BRANCH} ({head})")
    tag = last_tag(git("tag", "--list", "v*").split())
    if tag is None:
        commits = git("rev-list", "--first-parent", head).split()
    else:
        tagged = git("rev-list", "-n", "1", tag).strip()
        if tagged == head:
            return Plan(False, head, f"{BRANCH} is already released as {tag}")
        if not ancestor(tagged, head):
            raise PlanError(f"{tag} is not on {BRANCH}: the history was rewritten")
        commits = git("rev-list", "--first-parent", f"{tagged}..{head}").split()
    found: dict[int, str] = {}
    for commit in commits:
        if commit == merge_sha:
            found[number] = level_of(number, labels)
            continue
        # An empty response can mean either a direct push or a merge that
        # GitHub hasn't indexed yet. Never guess the bump from a partial list.
        for attempt in range(3):
            matches = [
                p
                for p in pulls_of(commit)
                if p.get("merged_at")
                and p.get("merge_commit_sha") == commit
                and (p.get("base") or {}).get("ref") == BRANCH
            ]
            if matches:
                for pull in matches:
                    names = [label["name"] for label in pull.get("labels", [])]
                    found[int(pull["number"])] = level_of(int(pull["number"]), names)
                break
            if attempt < 2:
                sleep(5)
        else:
            if commit not in direct:
                raise PlanError(
                    f"No merged PR found for {commit}. Retry the plan. For a verified direct "
                    "push only, list its full SHA in RELEASE_DIRECT_COMMITS."
                )
    since = f"since {tag}" if tag else "yet"
    if not found:
        return Plan(False, head, f"no pull request merged {since}")
    level = max(found.values(), key=LEVELS.index)
    listed = ", ".join(f"#{n} ({lv})" for n, lv in sorted(found.items()))
    return Plan(True, head, f"{listed} merged {since}", level, found)


def _out(*command: str) -> str:
    """A command's output: git, gh or docker from PATH, as on the runner."""
    return subprocess.run(list(command), check=True, capture_output=True, text=True).stdout  # noqa: S603


def _git(*args: str) -> str:
    return _out("git", *args)


def main(argv: Sequence[str]) -> int:
    repo = argv[0]

    def pulls_of(sha: str) -> list[dict[str, Any]]:
        out = _out("gh", "api", f"repos/{repo}/commits/{sha}/pulls")
        found = json.loads(out)
        if not isinstance(found, list):
            raise PlanError(f"Unexpected response for {sha}")
        return found

    try:
        made = plan(
            _git,
            pulls_of,
            head=_git("rev-parse", "HEAD").strip(),
            number=int(os.environ["PR_NUMBER"]),
            labels=json.loads(os.environ["PR_LABELS"]),
            merge_sha=os.environ["PR_MERGE_SHA"],
            direct=os.environ.get("RELEASE_DIRECT_COMMITS", "").split(),
        )
    except PlanError as exc:
        print(f"::error::{exc}")
        return 1
    print(("release: " if made.release else "nothing to release: ") + made.reason)
    lines = [
        f"release={'true' if made.release else 'false'}",
        f"sha={made.sha}",
        f"level={made.level}",
        f"pulls={','.join(str(n) for n in sorted(made.pulls))}",
    ]
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write("\n".join(lines) + "\n")
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
