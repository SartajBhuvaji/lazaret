# Contributing

## Setup

```bash
make install
```

## Before pushing

```bash
make check
```

`make check` runs `tox -e lint,type,py`, which is what CI runs.
`make fmt` fixes formatting and the autofixable lint findings.

## Security rules

- Never load an untrusted model file in the host process: no `torch.load`, `pickle.load`,
  `joblib.load` or Keras loading outside a sandbox.
- A check that errors, times out or returns something unparseable is a fail, never a pass.
- Never commit real model files or real malware. Tests build small synthetic samples at run
  time; real samples stay out of git behind a download script with pinned hashes.
- Secrets come from the environment or `.env` only, and are never logged or written to run
  state or the manifest.

## Commits and branches

Branch off `main`. Make one commit per unit of work, with a short message that
says what changed. Open a PR when the branch is ready.

## Pull requests

Every PR needs exactly one version label:

| Label | Version bump | Use for |
| --- | --- | --- |
| `patch` | 0.1.0 to 0.1.1 | bug fixes, docs, internal changes |
| `minor` | 0.1.0 to 0.2.0 | new functionality, backwards compatible |
| `major` | 0.1.0 to 1.0.0 | breaking changes to the CLI, config or JSON output |

The `PR label` check fails until one is set. It also fails on two or more, so
remove the old label when changing your mind.

Add any of these as well, as many as apply. They do not affect the release.

| Label | Use for |
| --- | --- |
| `bug` | something broken |
| `enhancement` | new feature or improvement |
| `documentation` | docs and READMEs |
| `refactor` | restructuring with no behaviour change |
| `tests` | test coverage and test tooling |
| `security` | security and safety |
| `scanner` | scanner adapters and static checks |
| `sandbox` | sandboxing and isolation |
| `eval` | evaluation corpus and benchmarks |
| `dependencies` | dependency changes |
| `github_actions` | workflow changes |
| `blocked` | waiting on something else |
| `needs-discussion` | design choice to settle first |

## Releases

Every merged PR is a release. When a PR merges into `main`, the release workflow:

1. Takes `main` as it is and every PR merged since the last `vX.Y.Z` tag. Two PRs that
   merge close together go out in one release, with the larger of their labels.
2. Runs the whole CI workflow on that commit. If any job fails, is skipped or is
   cancelled, nothing is tagged or uploaded. (CI does not run again for the merge push
   itself. Direct pushes to `main` still get full CI.)
3. Picks the next version from the latest `vX.Y.Z` tag and the label, moves the
   `Unreleased` changelog entries under it, commits, and tags `vX.Y.Z`. If `main` moved
   in the meantime the job fails before tagging. Check for a newer merge run. If
   none exists, re-run all jobs to plan and test the current head.
4. Builds the wheel and sdist from that tag. The version comes from the tag, so the tag and the
   PyPI version always match.
5. Uploads to PyPI as `lazaret-ml` with trusted publishing (OIDC) and attestations. No PyPI API
   token exists anywhere; never add one to the repo or to CI secrets.
6. Publishes a GitHub release with the same files attached.

If GitHub has not associated a commit with a merged PR after three lookups, the
plan stops to avoid missing a version label. Retry the plan first. For a confirmed
direct push, put its full commit SHA in the repository Actions variable
`RELEASE_DIRECT_COMMITS` (space-separated for multiple commits) and retry the plan.
Remove those SHAs after release. Never list a merged PR in this variable.

If a release run fails after the tag was pushed, use "Re-run failed jobs", not "Re-run
all jobs": a full re-run finds `main` already released and does nothing. A pushed
worker image is never replaced; if the image job is re-run after a rebuild produced a
different image, it stops, and the version has to be skipped with a new PR.

A PR that only adds or edits `docs/*.md`, `SECURITY.md` or `CONTRIBUTING.md` skips the
test jobs. A required `CHANGELOG.md` edit still runs full CI because the changelog
ships in the source distribution. Renames and deletions also run full CI. `CI
result` is the check that sums up the run.

Put user-visible changes under `## [Unreleased]` in `CHANGELOG.md` as part of
your PR.

Python dependencies are `>=` floors with no lockfile. Bump the actions in
`.github/workflows/` by hand when a runner image or action version is retired.
