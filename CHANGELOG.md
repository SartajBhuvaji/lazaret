# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [semantic versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.5.0] - 2026-12-13

### Added

- Monitoring inside sandbox containers. Worker containers run on a `runsc-monitor` gVisor
  runtime that reports programs started, processes, sockets, connections and file opens to
  Lazaret. A new `activity` check fails the download if the worker starts a program, creates
  a process, connects anywhere but the proxy, writes outside quarantine or reads secrets.
- The `sandbox` check now also fails if the monitor did not see the self-test's own probes,
  so monitoring that is off or broken blocks the run.

### Changed

- `scripts/setup-wsl-sandbox.sh` also installs the trace config and registers the
  `runsc-monitor` runtime. Run it again after upgrading.

## [0.4.0] - 2026-12-13

### Added

- Download step, run by `lazaret request` after resolve. Files are fetched into
  `runs/<run_id>/quarantine` inside a Docker container under gVisor, through a proxy that
  only reaches Hugging Face. The host then checks every file against the Hub's hashes at the
  pinned commit, checks that nothing else was written, and fails the run if the proxy refused
  any connection.
- A sandbox self-test at the start of each sandboxed step: gVisor, non-root, no secrets,
  read-only root, no direct route out, and the proxy reaching only Hugging Face. Missing
  Docker or gVisor is a failed check, never a fallback to the host.
- Gated and private models: the host gets short-lived signed links, so `HF_TOKEN` never
  enters the sandbox. Small files without a signed link are fetched by the host as bytes.
- `lazaret sandbox build` and `lazaret sandbox check`, `scripts/setup-wsl-sandbox.sh`, and
  `scan` and `sandbox` config sections.

### Changed

- Left-out files (other runtimes' copies of the weights) are now downloaded so the scan step
  can check them, when `scan.left_out_files` is on and they are under
  `scan.left_out_max_gb`. They are still never promoted.

## [0.3.0] - 2026-12-13

### Added

- Resolve and pin step, run by `lazaret request`. Using Hub metadata only, it pins the
  revision to a commit and checks access, the author, the license, file formats and remote
  code.
- A `warning` result for findings that are suspicious but not necessarily wrong, such as a
  new account, a name that looks like a well-known org, or remote code. Warnings show in
  yellow, do not stop the run, and block promotion until an approver signs off.
- `policy.recent_days` (default 30): accounts, namespaces and repos newer than this get a
  warning.
- Copies of the weights in other runtimes' formats (ONNX, TF Lite, Keras, Flax, CoreML,
  OpenVINO and others) are left out of the run and listed in it. They are never downloaded or
  promoted. Any other file Lazaret does not recognize still fails the run.

## [0.2.0] - 2026-12-13

### Added

- `lazaret` command with `config`, `request` and `status`, each with `--json`. `checks`,
  `approve`, `reject` and `verify` are listed but not built yet.
- Config loading from `lazaret.yaml`, with secrets read only from the environment or `.env`.
  A key or value in the YAML that looks like a secret is refused. See `lazaret.example.yaml`.
- Run state saved as JSON per run in `runs/<run-id>/run.json`, recording the mode and every
  skipped step. Steps can only be skipped in testing mode, and testing runs are never
  promotable.

## [0.1.0] - 2026-12-13

### Added

- Project scaffold: `lazaret_ml` package skeleton, tox, pre-commit, CI, and a release workflow
  that tags each merged PR and publishes `lazaret-ml` to PyPI with trusted publishing and
  attestations.
