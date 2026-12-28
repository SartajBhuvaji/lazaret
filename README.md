# Lazaret

[![PyPI](https://img.shields.io/pypi/v/lazaret-ml)](https://pypi.org/project/lazaret-ml/)
[![Python](https://img.shields.io/pypi/pyversions/lazaret-ml)](https://pypi.org/project/lazaret-ml/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/SartajBhuvaji/lazaret/blob/main/LICENSE)

Lazaret checks a Hugging Face model before you let it into your own storage. It pins the
model to one commit, scans it in sandboxes, rebuilds the weights, tries the result on a GPU,
then signs it and copies it to a bucket you trust. Your servers load models from that bucket
instead of from the Hub.

[Paper (PDF)](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/latex/main.pdf) ·
[Getting started](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/getting-started.md) ·
[All guides](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/README.md) ·
[Attack corpus](https://doi.org/10.57967/hf/12787)

![A model that passed every step, in the Lazaret web UI](https://raw.githubusercontent.com/SartajBhuvaji/lazaret/main/docs/screenshot/promoted.png)

## Why

Downloading a model means trusting whoever uploaded it:

- A PyTorch checkpoint is a pickle, and loading a pickle can run any code.
- A repository can ship Python files that run when the model loads.
- A chat template is a small program that can add hidden instructions to every conversation.
- The weights can be edited to change what the model says.

Scanners cover parts of this, but one that crashes or does not understand a file may report
nothing, which looks the same as clean. Lazaret runs several scanners, adds its own checks,
and treats a check that could not finish as a failure.

## Try it

You need Python 3.11 or newer. This downloads no weights and needs no account:

```bash
pip install lazaret-ml
lazaret init
lazaret plan Qwen/Qwen2.5-0.5B-Instruct
```

`init` writes a `lazaret.yaml` to edit and makes the keys that promotion needs. `plan` shows
the pinned commit, which files would be used, and the download size and disk space.

## How it works

| Step | What happens |
| --- | --- |
| 1. Resolve | Pins the commit and every file hash. Checks the license, author, file formats and any Python code. |
| 2. Download | Fetches the files into quarantine, from a sandbox that can only reach the Hub, and checks their hashes. |
| 3. Scan | Runs ModelScan, ModelAudit, Fickling and gguf-radar, plus Lazaret's own checks on file structure and tensor values. |
| 4. Template | Compares the chat template and tokenizer with a trusted base model or known templates. |
| 5. Weight diff | Compares a fine-tune with its trusted base and looks for signs of a targeted edit. |
| 6. Rebuild | Writes the weights again as clean files and confirms the tensors did not change. |
| 7. GPU test | Loads the rebuilt files with vLLM, SGLang or llama.cpp, sends a few prompts and watches what the process does. |
| 8. Promote | Signs the files with a record of their source, checks and approvals, then uploads them. |

These rules apply at every step:

- **A check that cannot run is a failure.** So is an unsupported format or a missing key.
- **Warnings need a person.** Something suspicious but often legitimate waits for sign-off.
  An approval never clears a failure.
- **What was checked is what gets promoted.** Commits and files are pinned by hash.
- **Untrusted files stay in a sandbox**, with no secrets. The host never loads a model file.

Lazaret supports safetensors, GGUF and PyTorch checkpoints, and ONNX if you turn it on.

## Run a full check

A full run needs Linux, or WSL2 on Windows, with
[Docker and gVisor](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/sandbox.md).
Promotion also needs a storage bucket and a GPU for the test. The GPU can be your own or one
that Lazaret rents for the run and deletes afterwards.

```bash
lazaret request Qwen/Qwen2.5-0.5B-Instruct   # shows the plan and asks before it starts
lazaret status                               # what blocks the run and what to do next
lazaret approve <run-id> --check <step/check> --reason "..." --by you@example.com
lazaret promote <run-id>
```

Before you serve a promoted model,
[verify it](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/verification.md) with
`lazaret verify`.

You can also do this in a browser with `lazaret ui --by you@example.com`. See the
[screenshots](https://github.com/SartajBhuvaji/lazaret/tree/main/docs/screenshot).

## Provenance

Lazaret signs each promoted model together with a record of its source, checks and approvals.
See [what the record contains](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/promotion.md#provenance).

## Results

From one full benchmark run of version 0.115.1:

| Tested on | Result |
| --- | --- |
| 97 synthetic attacks | All stopped by the check meant for them: 57 blocked, 40 held for sign-off |
| 20 clean samples | No false alarms. 19 passed and 1 was refused because its format is not supported |
| 27 public models | 16 needed no sign-off, 6 needed one, 5 were refused |

At least one of the four scanners reported 30 of the 97 attacks. Most of the rest target parts
of a model that those scanners were not built to read.

We wrote the attacks alongside the checks, and added checks for seven of them after an earlier
run missed them. We also used some of the public models to tune the checks. So these numbers show
that the checks work as designed, not how Lazaret would do against new attacks. The benchmark
does not include the GPU test, which has been run separately on one small model in two formats.

See the [full results](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/evaluation.md)
and [how to run the benchmark](https://github.com/SartajBhuvaji/lazaret/blob/main/docs/benchmark.md).

## What it cannot do

- **It does not detect a backdoor trained into the weights.** The weight diff looks for targeted
  edits, and only when there is a trusted base to compare with.
- **It can miss quiet code.** Code that starts no program and makes no connection would not be
  flagged by the GPU test.
- **It refuses some honest models**, because it does not support their format or could not finish
  a check.
- **It relies on people** to read the warnings they approve.

## Citation

```bibtex
@misc{bhuvaji2026lazaret,
  author = {Bhuvaji, Sartaj},
  title  = {Lazaret: A Fail-Closed Intake Gate for Open Model Weights},
  year   = {2026},
  url    = {https://github.com/SartajBhuvaji/lazaret}
}
```

## Contributing

See [CONTRIBUTING.md](https://github.com/SartajBhuvaji/lazaret/blob/main/CONTRIBUTING.md). Report
security problems as described in
[SECURITY.md](https://github.com/SartajBhuvaji/lazaret/blob/main/SECURITY.md), not in a public
issue. Lazaret is released under the
[MIT license](https://github.com/SartajBhuvaji/lazaret/blob/main/LICENSE).
