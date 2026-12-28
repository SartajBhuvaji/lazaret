# Development

[All guides](README.md)

Run these commands from the repository root.

```bash
make install    # editable install and pre-commit hooks
make check      # lint, types, tests
make build      # wheel and sdist into dist/
```

`tox -e sandbox` runs the tests that start real containers under gVisor, as CI does. They
include an end-to-end test (`tests/test_e2e_real.py`) that takes a tiny public GGUF model
through every step with the CLI: request, sign-off, promote to a `file://` bucket with a
key made for the test, and `verify`, which must then fail once a promoted byte changes.

See [CONTRIBUTING.md](../CONTRIBUTING.md) for branches, PR labels and releases, and
[SECURITY.md](../SECURITY.md) to report a bypass.

## S3 acceptance test

The regular suite exercises S3 recovery with an in-memory store. Run
`python -m pytest tests/test_s3_acceptance.py tests/test_s3_live_guards.py`
for the offline scenario and the checks on live test setup and teardown.

The live test is separate and incurs AWS charges. Use a dedicated private
S3 Standard test bucket with versioning enabled, all four public access
blocks on and Object Lock off. Never use the trusted model bucket. For a
new bucket, [allow 15 minutes for versioning to propagate](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html).
Use temporary credentials with permission to inspect these settings, list
objects, versions, uploads and parts, upload and read files, abort multipart
uploads and delete individual object versions in the test prefix. The
dedicated bucket must start without a bucket policy. The test role also
needs permission to read, install and remove the temporary bucket policy.

For profiles created by `aws login`, install the [AWS CRT dependency for
Boto3](https://docs.aws.amazon.com/sdkref/latest/guide/feature-login-credentials.html)
with `python -m pip install 'boto3[crt]'`. Run the test from a development
environment with a configured AWS profile.

```sh
AWS_PROFILE=lazaret-test AWS_DEFAULT_REGION=us-east-1 \
LAZARET_S3_TEST_BUCKET=your-private-test-bucket LAZARET_S3_LIVE=1 \
python -m pytest -s tests/s3_live.py
```

The test uses a disposable signing key and 16 MiB of synthetic weights.
It lowers the part threshold to exercise adaptive sizing with two parts,
then stops the publisher process after the first receipt. It checks that
only the second part is resent, refuses an overwrite, and finishes the
signed plan after removing staging and quarantine. A separate interrupted
upload survives a fresh cleanup pass. Advancing only the test clock makes
it eligible for automatic cleanup. The consumer downloads and verifies
the signed result. Model detection and production retention policies
are outside this test's scope.

Expect about 26 MiB of uploads and 16 MiB of downloads plus metadata
without retries. The test prints a random `lazaret-acceptance/` prefix.
It removes test versions and unfinished uploads under that prefix and
checks that it is empty. If the parent process is killed, inspect the
printed prefix and temporary policy for leftovers. The test removes its
prefix-scoped write-once policy before deleting the test object versions.
It refuses to replace or remove a preexisting policy.

### Live acceptance result

The test passed against a temporary private, versioned S3 Standard bucket
in Ohio (`us-east-2`) using the v0.73.0 implementation. After the publisher
exited, the retry sent only the second part. S3 refused a duplicate write.
After staging and quarantine were removed, promotion finished with the
original signed plan and the consumer verified the downloaded files.

Cleanup left a fresh multipart upload alone and aborted it after the test
clock advanced. The runner checked the expected object versions and found
no remaining multipart uploads. Teardown removed the test object versions,
verified the prefix was empty, and successfully deleted the temporary bucket.

The run used 16 MiB of synthetic weights and a lowered part-count threshold.
Multi-terabyte transfers and production Object Lock policies were outside
the scope of this run. Estimated S3 charges were under one cent.

## Export run evidence

Use the state key that authenticated the saved run.

```sh
lazaret report RUN_ID > report.md
lazaret report RUN_ID --json > report.json
```

In the web UI, **Export the evidence report** on the **Record** tab downloads the same Markdown view.
The report uses the saved run state and decisions. It identifies the
currently configured review policy and shows which steps did not run.
Publication digests are copied from the saved run. An unavailable GPU
chamber report appears explicitly in its own section.

## Layout

| Path | Contents |
| --- | --- |
| `src/lazaret_ml/` | `cli.py` (commands), `config.py`, `runs.py` (run state), `decisions.py` (approve, reject) |
| `src/lazaret_ml/hub/` | Hugging Face Hub client, model references |
| `src/lazaret_ml/steps/` | the pipeline steps: `resolve`, `download`, `scan` (with `scanners`), `template_check`, `weight_diff`, `rebuild`, `gpu_test`, `promote` |
| `src/lazaret_ml/formats/` | strict readers and writers: safetensors `headers`, `tensors` (and PyTorch checkpoints), `gguf_file`, `gguf_meta`, `onnx_file`, `data_files` |
| `src/lazaret_ml/sandbox/` | `docker.py` (containers under gVisor), `monitor.py`, `proxy.py` (egress proxy) |
| `src/lazaret_ml/worker/` | code that runs inside the sandbox: `main.py` (jobs), `rebuild`, `templates`, `weightdiff` |
| `src/lazaret_ml/trust/` | `bucket.py` (trusted bucket), `manifest.py` (CycloneDX ML-BOM), `provenance.py` (SLSA), `verify.py` |
| `src/lazaret_ml/ui/` | `server.py` (`lazaret ui`) and the page in `static/` |
| `src/lazaret_ml/gpu/` | the GPU test's machine, serving harness and probes |
| `src/lazaret_ml/providers/` | `aws.py`, `digitalocean.py`, `lambdalabs.py`: storage and rented machines |
| `src/lazaret_ml/bench/` | `harness.py` (runs a built attack corpus and clean models), `catalog.py` (pinned models) and the other suites |
| `src/lazaret_ml/data/` | `known_templates.json`, `worker-requirements.txt` (image packages, hash-locked) |
| `scripts/` | `setup-wsl-sandbox.sh`, `gvisor-trace.json` (what gVisor reports), `known-templates.py` |
| `tests/` | pytest suite; `tox -e sandbox` runs the tests that start real containers |
| `docs/` | [Guides](README.md), evaluation results and upgrade notes |

## Run diagnostics

`lazaret request` writes `run.log` under the run directory. Later
`gpu-test` and `promote` commands append to the same log. The active file
rotates at approximately 50 MiB and older parts are compressed.

Use `lazaret -v request MODEL --json` for live step and operation summaries,
or `-vv` to include check statuses and detailed scanner, proxy, pickle,
and GPU monitor events. Set `LAZARET_VERBOSE=1` or `2`
for the same views. Live diagnostics go to stderr. The log records
operation outcomes without copying command arguments, subprocess output,
HTTP headers, or signed download URLs.

Scanner entries contain parsed findings, errors and coverage gaps. Proxy
entries record the destination and allow or deny result. Pickle diagnostics
include audit event names and a bounded static opcode listing with offsets.
An opcode in the listing is not evidence that it executed. GPU entries
include captured process starts and NVIDIA ioctl request metadata when that
capture is enabled. Capture limits are recorded where events are omitted.
