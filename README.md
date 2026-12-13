# lazaret

An open-source gate between Hugging Face and a trusted model bucket. Lazaret pulls a model at a
pinned commit, checks it in throwaway sandboxes, rebuilds it into a safe format, signs it, and
promotes it to a write-once bucket only if every check passes or a person approves it.

Scanners such as ModelScan, ModelAudit and gguf-radar each cover one format or attack, and
signing (OpenSSF `model-signing`) is a separate project. Lazaret is the layer that combines them,
and it fails closed: a scanner error, an unsupported format or a check that cannot run blocks
promotion.

## Pipeline

1. Resolve and pin: exact commit, author, licence and file formats, with nothing downloaded
2. Download into quarantine, in a sandbox, with every SHA256 checked
3. Static scans: ModelScan, ModelAudit, gguf-radar, safetensors header validation
4. Chat template check
5. Weight diff against the base model, for fine-tunes
6. Behaviour test on a throwaway GPU machine
7. Rebuild: pickle to safetensors, GGUF in canonical form, tensor hashes unchanged
8. Sign, write a CycloneDX ML-BOM manifest, and promote

## Status

Early. `lazaret request` runs step 1, resolve and pin. The later steps are not built yet.

Each check ends as passed, warning, failed or skipped. A warning means suspicious but not
necessarily wrong: the run carries on, but it cannot be promoted until an approver signs off.
A failure or a skipped check always blocks promotion.

## Install

```bash
pip install lazaret-ml
```

The package is `lazaret-ml` on PyPI and `lazaret_ml` in Python, because the name `lazaret` is
taken by an unrelated package. The command-line tool is `lazaret`.

## Usage

Copy `lazaret.example.yaml` to `lazaret.yaml` and `.env.example` to `.env`, then:

```bash
lazaret config                                    # loaded settings, and which secrets are set
lazaret request https://huggingface.co/org/model  # start a run
lazaret request org/model --testing --skip gpu-test,weight-diff   # testing mode, never promotable
lazaret status <run-id>
```

Every command takes `--json`.

## Layout

| Path | Contents |
| --- | --- |
| `src/lazaret_ml/` | package: `cli.py`, `config.py`, `runs.py`, `source.py`, `hub.py`, `resolve.py` |
| `tests/` | pytest suite |

## Development

```bash
make install    # editable install and pre-commit hooks
make check      # lint, types, tests
make build      # wheel and sdist into dist/
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for branches, PR labels and releases, and
[SECURITY.md](SECURITY.md) to report a bypass.

## License

MIT
