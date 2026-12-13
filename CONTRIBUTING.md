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

1. Runs the full test suite. If it fails, nothing is tagged or uploaded.
2. Picks the next version from the latest `vX.Y.Z` tag and the PR's label, moves the
   `Unreleased` changelog entries under it, commits, and tags `vX.Y.Z`.
3. Builds the wheel and sdist from that tag. The version comes from the tag, so the tag and the
   PyPI version always match.
4. Uploads to PyPI as `lazaret-ml` with trusted publishing (OIDC) and attestations. No PyPI API
   token exists anywhere; never add one to the repo or to CI secrets.
5. Publishes a GitHub release with the same files attached.

Put user-visible changes under `## [Unreleased]` in `CHANGELOG.md` as part of
your PR.

Python dependencies are `>=` floors with no lockfile. Bump the actions in
`.github/workflows/` by hand when a runner image or action version is retired.
