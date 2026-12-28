# Lazaret guides

Start with [a model preview](getting-started.md#preview-an-intake) to see what
Lazaret would download. For a full run, set up a sandbox first.

## Run a model through Lazaret

| Task | Guide |
| --- | --- |
| Install the CLI, configure a run or resume a download | [Getting started](getting-started.md) |
| Test a released wheel, an upgrade and a rollback | [Installation validation](installation.md) |
| Choose a local or remote sandbox and see what data leaves the machine | [Sandbox and data flow](sandbox.md) |
| Understand file checks, code review, tensor anomalies and format support | [Static scans](scanning.md) |
| Check a fine-tune, tokenizer, template or adapter against its base | [Model checks](model-checks.md) |
| Inspect rebuilt files and test the model on a GPU | [Rebuild and GPU testing](runtime.md) |
| Review warnings, set up approvers and publish a signed model | [Approvals and promotion](promotion.md) |
| Check signatures, apply a policy or rescan a model | [Verification](verification.md) |

## How a run works

Run `lazaret request org/model` after you configure the sandbox and storage.

1. Resolve the repository to a specific commit and check its license and file formats.
2. [Download](getting-started.md#interrupted-downloads) the selected files into quarantine and check their hashes.
3. [Scan the files](scanning.md) for suspicious code, format errors and unusual weights.
4. Check the [chat template](model-checks.md#chat-templates) and [tokenizer](model-checks.md#tokenizers).
5. [Compare weights](model-checks.md#weight-diff) with a trusted base when one is available.
6. [Rebuild the files](runtime.md#rebuild) and check the resulting tensors.
7. [Test supported models on a GPU](runtime.md#gpu-test).
8. [Sign and promote](promotion.md#promote) the approved files and their records.

Warnings require sign-off. A failed or skipped check blocks promotion.
Testing runs cannot be promoted. Use [the local web UI](getting-started.md#web-ui)
or `lazaret checks <run-id>` to see individual findings. The [screenshots](screenshot/README.md)
show one run in the web UI.

## Reference

- [Upgrade notes](migration.md) and [release history](../CHANGELOG.md)
- [GPU host monitor runbook](gpu-runbook.md)
- [Benchmarks](benchmark.md), [results and limitations](evaluation.md) and [evaluation roadmap](evaluation-roadmap.md)
- [Development and repository layout](development.md), [contributing](../CONTRIBUTING.md) and [security reports](../SECURITY.md)
