# Lazaret

Lazaret checks models from Hugging Face before you add them to trusted storage.
It pins a revision, downloads files into quarantine and scans them in isolated
sandboxes. Review the results in the CLI or local web UI, which also shows what each
run tested: every check, the model family's tier, the GGUF results and which parts of
the GPU test ran.

## What Lazaret checks

| Area | Checks |
| --- | --- |
| [Files and code](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/scanning.md) | Malformed files, unsafe pickle operations and custom code required to load a model |
| [Weights](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/scanning.md#standalone-tensor-checks) | Unusual tensor values, repeated layers and dimensions that disagree with the model configuration |
| [Fine-tunes](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/model-checks.md) | Changes to weights, tokenizers and chat templates compared with a trusted base |
| [Runtime](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/runtime.md) | Whether the rebuilt model loads and responds to test prompts on a GPU |

Lazaret supports safetensors, GGUF, PyTorch checkpoints and opt-in ONNX models.
GPU testing depends on the model format. Warnings need approval. Failed or
skipped checks block promotion. A passing scan cannot rule out a backdoor.

## Try it without downloading weights

Use Python 3.11 or newer. Run these commands in a new directory. `lazaret init` saves the
[example configuration](https://github.com/SartajBhuvaji/lazaret/blob/main/lazaret.example.yaml) there as `lazaret.yaml`
and makes the keys that a full run needs.

```bash
python -m pip install lazaret-ml
lazaret init
lazaret plan Qwen/Qwen2.5-0.5B-Instruct
```

The plan shows the pinned commit, selected files, download size and disk space
required. It only reads Hub metadata. A full scan needs [Docker and gVisor](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/sandbox.md).

## Provenance

Before uploading a model to your trusted bucket, Lazaret signs the rebuilt files
and a record of their source, checks and approvals.
See [how to verify a model](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/verification.md) and [what the record contains](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/promotion.md#provenance).

[Getting started](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/getting-started.md) · [All guides](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/README.md) · [Benchmarks](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/benchmark.md) · [Contributing](https://github.com/SartajBhuvaji/lazaret/blob/main/CONTRIBUTING.md) · [Security](https://github.com/SartajBhuvaji/lazaret/blob/main/SECURITY.md) · [MIT license](https://github.com/SartajBhuvaji/lazaret/blob/main/LICENSE)
