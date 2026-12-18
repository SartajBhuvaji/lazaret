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
| `src/lazaret_ml/bench/` | `corpus.py` (synthetic attack corpus), `harness.py` (benchmark) |
| `src/lazaret_ml/data/` | `known_templates.json`, `worker-requirements.txt` (image packages, hash-locked) |
| `scripts/` | `setup-wsl-sandbox.sh`, `gvisor-trace.json` (what gVisor reports), `known-templates.py` |
| `tests/` | pytest suite; `tox -e sandbox` runs the tests that start real containers |
| `docs/` | [Guides](README.md), evaluation results and upgrade notes |
