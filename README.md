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

Early. The repo has the scaffold only: package skeleton, tests, CI and the release workflow that
publishes to PyPI. No checks yet.

## Install

```bash
pip install lazaret-ml
```

The package is `lazaret-ml` on PyPI and `lazaret_ml` in Python, because the name `lazaret` is
taken by an unrelated package. The command-line tool will be `lazaret`.

## Layout

| Path | Contents |
| --- | --- |
| `src/lazaret_ml/` | package |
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
