# lazaret

An open-source gate between Hugging Face and a trusted model bucket. Lazaret pulls a model at a
pinned commit, checks it in throwaway sandboxes, rebuilds it into a safe format, signs it, and
promotes it to a write-once bucket only if every check passes or a person approves it.

Scanners such as ModelScan, ModelAudit, fickling and gguf-radar each cover one format or attack, and
signing (OpenSSF `model-signing`) is a separate project. Lazaret is the layer that combines them,
and it fails closed: a scanner error, an unsupported format or a check that cannot run blocks
promotion.

## Pipeline

1. Resolve and pin: exact commit, author, licence and file formats, with nothing downloaded
2. Download into quarantine, in a sandbox, with every SHA256 checked
3. Static scans: ModelScan, ModelAudit, fickling, gguf-radar, safetensors headers and architecture consistency
4. Chat template and tokenizer check
5. Weight diff against the base model, for fine-tunes
6. Behaviour test on a throwaway GPU machine
7. Rebuild: pickle to safetensors, GGUF in canonical form, tensor values unchanged
8. Sign, write a CycloneDX ML-BOM manifest, and promote

## Status

Early. `lazaret request` runs every step: resolve and pin, the sandboxed download, the
static scans, the chat template check, the weight diff, the rebuild, the GPU test and
promotion. The GPU test needs a GPU (see below); until one is configured, promotion waits
on it.

Each check ends as passed, warning, failed or skipped. A warning means suspicious but not
necessarily wrong: the run carries on, but it cannot be promoted until an approver signs off.
A failure or a skipped check always blocks promotion.

## Install

```bash
pip install lazaret-ml
```

The package is `lazaret-ml` on PyPI and `lazaret_ml` in Python, because the name `lazaret` is
taken by an unrelated package. The command-line tool is `lazaret`.

## Sandbox

Anything that touches model files runs in a Docker container under
[gVisor](https://gvisor.dev): non-root, read-only root filesystem, no capabilities, no
secrets, and write access to the run's quarantine folder only. Downloads go through a proxy
that only reaches Hugging Face; every other step has no network. Each sandboxed step starts
with a self-test, and if Docker or gVisor is missing the check fails. Nothing falls back to
running on the host.

By default (`sandbox.provider: local`) the sandbox runs on this machine. gVisor keeps the
model's system calls away from this machine's kernel, but it still runs on that kernel, so
a gVisor escape would land here. For models you do not trust yet, run the sandbox on a
throwaway cloud machine instead (see [On a remote machine](#on-a-remote-machine)): an
escape then lands on a machine with no secrets that is destroyed when the command ends.
`lazaret request` prints a note when it checked a model on this machine.

gVisor must be release-20261130.0 or later, and both runtimes must be registered with
`--directfs=false`; otherwise the sandbox check fails. A chain of four gVisor bugs that
escapes to host root in the default configuration was published in December 2026,
affecting release-20261019.0 to release-20261109.0. With DirectFS off, files are opened
through gVisor's separate gofer process rather than by the sandbox itself, which removes
one link of that chain at some cost to file reads. To update an existing install, re-run
the two `runsc install` lines in `scripts/setup-wsl-sandbox.sh` and restart Docker.

gVisor also reports what happens inside each container to Lazaret: programs started,
processes created, network connections, file opens, and attempts to change user, chroot or
ptrace. Starting any program, connecting anywhere but the proxy, writing outside quarantine,
reading secrets or any of those attempts fails the run. The one program a scanner may start
is the image's own `/usr/bin/uname -p`, checked by path, SHA-256 and command line. Paths are
folded (`..`, `.`, repeated slashes) before they are checked. The self-test's own probes must
show up in that report, so a monitor that sees nothing fails too, and the installed
`gvisor-trace.json` must trace everything this version expects.

When the monitor socket fills, gVisor retries delivery six times with delays
of 1, 2, 4, 8, 8 and 8 ms. Any reported loss still fails the scan. For an
existing local sandbox, update `/etc/lazaret/gvisor-trace.json` from
`scripts/gvisor-trace.json` before starting the next scan. Preserve any
custom socket path.

gVisor does not apply `noexec` to a bind mount, so before each container starts, Lazaret
clears the exec bits on every file in quarantine. `/tmp` is a `noexec` tmpfs.

## Remote code and kernels

Resolve treats `.py` files as remote code, a warning that needs sign-off. So is `auto_map`,
`custom_pipelines` or a custom sentence-transformers module in any config file
(`*config.json`, `modules.json`). These are read from the files themselves, because the Hub
API's summary leaves keys out. A class reference into another repo (`org/repo--module.Class`)
fails the run: transformers loads that code from the other repo's default branch, so it is
never pinned or scanned. Resolve
also reads the text of each `.py` file (never runs it) and names any code that loads custom
kernels or native code: Hub kernel repos (`get_kernel`, `kernels-community/...`), compiled
extensions (`cpp_extension`, `load_inline`, `torch.ops.load_library`), Triton or CuPy
kernels, and `ctypes`. A `get_kernel` call that is not pinned with `revision="<commit>"`
fails the run, since that kernel's code could change after sign-off. Other remote code stays
a warning that needs sign-off. Compiled kernel files (`.so`, `.cu`, `.ptx`, `.cubin`, ...) fail
resolve. Kernels that the serving stack itself ships are out of scope.

### Code review

When a repo has `.py` files, resolve also sends their text, from the pinned commit, to the
model named by `review_model` for a security review. It is advice only: a malicious verdict
fails the run and a suspicious one is a warning, but a benign verdict changes nothing, so the
remote code still needs sign-off. The prompt tells the model the code is untrusted data, and
text in the code addressed to a reviewer counts as suspicious. A review that cannot run fails
the check (the run carries on, but cannot be promoted): no `review_model` or
`REVIEW_MODEL_API_KEY`, an API error, the model declining, an answer that does not parse, or
more code than the review takes.

Two providers are supported:

- `anthropic`, for example `review_model: anthropic/claude-opus-5-5`. It needs the `review`
  extra: `pip install "lazaret-ml[review]"`. If the model declines, the API retries on a
  fallback model.
- `openai`, for example `review_model: openai/gpt-5.5`, through the Chat Completions API
  with no extra package.

Both ask for a JSON verdict that must match a fixed schema. `REVIEW_MODEL_API_KEY` holds
the key for whichever provider is set.

The code of a private or gated model is not sent to the review model unless
`review_private_source: true`. Without it nothing leaves this machine for the review,
and the check is a warning that a person has to read the code. Set it only when the
provider's terms allow that model's source to be sent.

## Data flow

What leaves this machine, and what this machine reads from the model repo itself:

| Where | What | When |
| --- | --- | --- |
| Hugging Face API, from this machine | the model's file listing, card data and config summary; with `HF_TOKEN` for gated and private models | resolve |
| Hugging Face, from this machine | small text files, read as text or JSON and never run: `.py` files (searched for kernel loading), config JSON (`*config.json`, `modules.json`, `adapter_config.json`), and the base model's chat templates | resolve, template |
| Hugging Face, from the sandbox | the files to check, through the egress proxy; gated files through signed links, so the token never enters the sandbox | download |
| Review model provider | the `.py` files at the pinned commit; for private or gated models only with `review_private_source` | resolve |
| GPU machine (rented or local) | the promoted file set, and nothing else; no credentials | GPU test |
| Remote sandbox machine | quarantine, for the CPU steps; no credentials. Destroyed after the rebuild | download to rebuild |
| Trusted bucket | the promoted files, manifest, provenance and signature | promote |

Everything else is parsed only inside the sandbox. The host never loads a model file;
the JSON and text it reads in resolve are size-capped and parsed as data.

## Static scans

Each scanner runs as its own container's program, with no network and quarantine mounted
read-only, and the scanners are pinned by hash in the worker image. Lazaret also checks
safetensors headers itself: sane header, known dtypes, sizes that match shapes, tensors packed
end to end with nothing after them, and a shard index that matches the shards.

The data files (JSON, text, chat templates and SentencePiece `tokenizer.model`) are
promoted as they are, so Lazaret checks them strictly too: every reader must see the same
thing in them. JSON must be UTF-8 with no byte order mark, no key twice in one object, no `NaN`
or `Infinity`, no unpaired surrogates, and no deeper than 128 levels. Text must be UTF-8
with no NUL. A SentencePiece model must be well-formed protobuf to the last byte, with only
the fields that message has, every piece a UTF-8 string of a known type, no piece twice and
exactly one unknown piece. Any other data file fails: there is no check for it.

| Check | Fails on | Warns on |
| --- | --- | --- |
| `headers` | malformed GGUF or safetensors headers, invalid shard indexes; a data file that breaks the rules above; for ONNX, see below | ONNX contrib ops and ops only onnxruntime defines, unused initializers or external bytes, unread external data; control characters or a byte order mark in a text file |
| `architecture` | missing or duplicate tensors, inconsistent layer counts, wrong dimensions, out-of-range tokenizer IDs | unexpected tensors, mixed precision inconsistent with declared dtype, unverified weight tying, unsupported variants of a recognized layout |
| `tensor-anomalies` | NaN, infinity, incomplete worker result | constant matrices, extreme peaks, repeated weights, unusual layer scale or precision |
| `modelscan` | critical or high findings | medium findings |
| `modelaudit` | critical findings | warnings |
| `gguf-radar` | malicious verdicts | suspicious or incomplete verdicts |
| `fickling` | overtly malicious code, an unsafe import, or a known gadget in an ML library (such as `numpy.f2py.crackfortran.myeval` or `torch.hub`) | another unsafe-listed import from an ML library, an import outside its ML allowlist, a malformed pickle |
| `coverage` | a weight file not read by every check its format needs | a left-out file that was not scanned |

Pickle files need ModelScan, ModelAudit and fickling, safetensors need the header check and ModelAudit,
and GGUF needs gguf-radar and ModelAudit. ONNX models need the header check and ModelAudit,
and their external data files the header check, like every kept data file. A scanner that errors, times out or prints
something unreadable fails. Left-out files in other runtimes' formats are scanned by
ModelAudit, and a finding in one fails the run. TensorBoard training logs
(`events.out.tfevents.*`) are left out and listed too, but never downloaded or scanned,
since nothing loads them as a model. The Trainer's `training_args.bin` is left out and
never promoted, but it is a pickle, so it is downloaded and needs ModelScan, ModelAudit
and fickling like any kept pickle. A threat in it fails the run; a warning on it (it
pickles training library classes) is a note.

fickling decompiles each pickle (every `.pkl` in a PyTorch zip, or the five pickles of a
legacy PyTorch file) and runs its analyses with its ML allowlist. It flags an import as
unsafe when any part of the module path is on its list, so a training file that pickles
`accelerate.utils.dataclasses` would fail; when the top-level package is a known ML library
(torch, transformers, accelerate and so on) that is a warning instead. fickling's notes on
ordinary calls, which every PyTorch file has, are shown as notes only. So is ModelAudit's
warning that it cannot prove `torch._utils._rebuild_tensor_v2` is safe to import: every
PyTorch checkpoint calls it, and the pickle is rebuilt to safetensors anyway.

### Standalone tensor checks

The `tensor-anomalies` check runs automatically during `scan`, even without
a base model or config. The read-only worker checks F16, BF16, F32 and F64
values in kept safetensors, GGUF and ONNX models. This adds a pass over those
weights. NaN or infinity fails the scan, even in a small bias or a constant
used as a mask. Empty tensors and unsupported value types count as skipped.
Checked and skipped totals must match the validated counts for each file.

For GGUF v2 and v3, the worker validates the tensor table and reads weights
at their declared offsets. It decodes the following block types in batches
of up to 262,144 values and checks the resulting weights. This can increase
scan time for large models.

- Q4_0, Q4_1, Q5_0, Q5_1 and Q8_0
- Q2_K, Q3_K, Q4_K, Q5_K and Q6_K
- IQ1_S, IQ1_M, IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_NL and IQ4_XS
- TQ1_0 and TQ2_0

Integer GGUF tensors count as skipped. An unknown block layout fails header
validation. Each GGUF file is compared separately, so duplicate layer checks
do not span split GGUF files. Duplicate checks hash the original block bytes.

For ONNX, the worker reads initializers, nested graphs and tensor-valued
attributes, including unnamed constants. It streams raw and external data
in chunks and decodes bounded typed fields. Only kept external data files
are available to the reader. The scan does not execute the graph, inspect
scalar operator attributes or unpack quantized ONNX weights.

For tensors with at least two dimensions and 1,024 values, a constant value
(including all zeros) or a peak absolute value at least 64 times the root
mean square (RMS) triggers a warning. The worker also compares nonconstant
tensors with matching shapes and names that differ by a layer number after
`layers`, `layer`, `blocks`, `block`, `blk` or `h`. Safetensors shards share a directory
for this comparison. Each ONNX model has its own comparison group limited
to named top-level initializers.

- Identical bytes with the same dtype in different layers trigger a warning.
- With at least five comparable layers, the worker flags RMS above 16 times
  or below 1/16 of the group median, and dtypes that differ from a strict majority.

These thresholds are heuristics. Shared weights, sparsity and mixed precision
can be intentional. Review warnings before promotion. A clean scan cannot
rule out a backdoor. The check fails if it exceeds 100,000 comparable matrices
or 200 findings. Upgrade the worker with the client to run this check.

### Architecture consistency

`lazaret checks <run-id> --step scan` shows the `architecture` result.
The read-only worker compares the root `config.json` with the kept root
safetensors headers across shards. It runs without network access or a GPU.
Use a matching worker image when upgrading. A missing worker result blocks
the scan.

| Dense layout | Checks specific to the layout |
| --- | --- |
| Llama and Mistral | Grouped-query projection widths, head dimensions and gated feed-forward layers |
| Qwen2 and Qwen3 | Qwen2 projection biases and Qwen3 query and key normalization |
| Gemma and Gemma2 | Explicit attention head widths and Gemma2 feed-forward normalization |
| BERT | Word, position and token type embeddings, encoder projections and masked language model heads |
| GPT-2 | Position embeddings, fused attention and transposed Conv1D projection dimensions |

The check compares vocabulary size with embedding rows. When a root
`tokenizer.json` is present, vocabulary and added token IDs must fit those
rows. A tied language model may omit a separate output matrix. The check
reads metadata only and cannot establish that separately stored values are
equal or that the model behaves as intended.

The worker limits the config to 2 MiB, the tokenizer to 64 MiB and the
layer count to 4,096. It reports an inapplicable check for other families,
missing root config or weights, and explicit ModelOpt profiles. It excludes
`adapter_model.safetensors`. For a supported model type, a declared
quantization configuration, local experts or cross-attention requires
review. Task-specific tensors outside the supported layout can also
require review.

### Pickle detonation

With `scan.detonate_pickles: true`, every pickle file (`.bin`, `.pt`, `.pkl`, ...) is also
loaded for real, each in its own container with no network and read-only files. Static
scanners read a pickle's instructions; this runs them, so a payload that hides from them
still shows itself. It runs untrusted code on purpose, so it is only allowed on a remote
sandbox (`sandbox.provider`), never on this machine.

Python's own unpickler loads the file. Globals from the standard library (`os`,
`subprocess`, `builtins`, ...) are imported for real, which is where payloads live;
anything else, such as PyTorch's tensor classes, is replaced by an inert stand-in, so a
model loads to the end without PyTorch and a payload placed after the tensors still runs.
Two witnesses watch: an audit hook inside the process (programs, sockets, writes, odd
reads, `exec` and `compile`, `ctypes`), and gVisor's monitor outside it, which the payload
cannot tamper with.

| `detonation` | |
| --- | --- |
| Fails on | anything either witness saw, or a load that never reported back |
| Warns on | a pickle that could not be loaded to the end (`scan.detonate_seconds`, 60 by default), with nothing seen |

A payload can still wait, or check where it is before acting, so a pass here is evidence,
not proof; the static scanners and the rebuild (which never runs a pickle) still apply.

### ModelOpt linear weights

For a run expected to contain ModelOpt linear weights, set `scan.modelopt`
to `nvfp4` or `fp8`. Leave it unset for ordinary intake. The read-only
worker checks kept safetensors and requires at least one matching matrix.
Shards in one directory may supply each other's scales. Duplicate names,
orphan weight scales and missing results from older workers fail the scan.

- `nvfp4` expects packed U8 weights, one nonnegative finite E4M3
  `weight_scale` per row and block of 16 values, and a positive finite
  F32 `weight_scale_2` per matrix.
- `fp8` expects E4M3 weights with a positive finite F32 `weight_scale`
  per matrix. Both profiles check a matching F32 `input_scale` if present.

These checks cover the named linear layouts in
[vLLM's ModelOpt implementation](https://github.com/vllm-project/vllm/blob/main/vllm/model_executor/layers/quantization/modelopt.py).
They do not validate fused experts, block FP8, runtime kernels or predictions.
Full-precision layers can coexist with the selected layout.

## Base models

The template, tokenizer and weight diff checks compare a model with its base model, and
something that matches the base is let through more easily. But the model card's
`base_model` is written by whoever uploaded the model, who could name a "base" of their
own with the same changes. So step 1's `base-model` check pins each named base to a
commit and trusts it only if `policy.trusted_base_orgs` lists its owner or
`policy.trusted_bases` lists the repo, judged on the repo the Hub returns, so a redirect
does not count. The later checks read only trusted bases, at the pinned commit. An
untrusted base is listed in the run and the manifest (`lazaret:base_model_pinned`) and
never compared with, so it can only leave a check as strict as having no base at all: a
template is judged on its own, and the weight diff is "not applicable", which needs
sign-off. The same policy decides whether a PEFT adapter's base is compared with.

## Chat templates

Every chat template in the model (`tokenizer_config.json`, `chat_template.jinja`,
`chat_template.json`, `additional_chat_templates/`, GGUF metadata) is checked in the sandbox.
A template passes if it is a trusted base model's template (see Base models above), a
known family's template, or on the approved list in `templates.allowlist`. The known
templates (`src/lazaret_ml/data/known_templates.json`) are built by
`scripts/known-templates.py` from pinned official repos of DeepSeek, Falcon, Gemma,
Granite, Hermes, Llama, Mistral, OLMo, Phi, Qwen, SmolLM, StableLM, Yi and Zephyr models.
A known family's template means the same bytes, or the same once whitespace is dropped
and the same rendered output, byte for byte, for a fixed set of test conversations.
This compares text, not token IDs: the same text becomes the same token IDs only with
the same tokenizer, which the tokenizer check below compares with the base's separately.
Dropping whitespace alone proves nothing: a space inside a string or in the text changes
what the template outputs, and dropping it can join two names into one. A template that
matches only without whitespace and renders differently, or whose known entry has no
render hash yet, is listed as "differs ... in whitespace" and needs sign-off. Anything
else is a warning that needs sign-off.

Every template is also linted and test-rendered. The lint uses gguf-radar's template analyser
plus Lazaret's own rules: no loading other templates, no private attributes, no names that
reach the OS. The test conversations are rendered in Jinja's sandbox. For a new template, the
report lists any text the template adds besides the messages and special tokens, such as a
hidden system prompt, so the approver sees it.

The message texts are random on every run, so a template cannot spot the test by a fixed
string. The conversations differ in length (up to 14 messages), roles, whether a generation
prompt is asked for and whether tools are given, and `strftime_now` returns the real date,
so text a template adds only under one of those conditions shows up. This is not proof:
a template can still behave differently on conditions the test does not try. A lint finding of a threat, or a render that
the Jinja sandbox blocked, fails the run in every case. Template texts are saved to
`runs/<id>/templates/` for review.

## Tokenizers

The `tokenizer` check (step 4) reads the tokenizer files (`tokenizer.json`,
`tokenizer_config.json`, `special_tokens_map.json`, `added_tokens.json`, `vocab.json`,
`merges.txt`, `vocab.txt`) as data, and compares them with the tokenizer of a trusted
base model, the card's or a PEFT adapter's. Changing a tokenizer changes
what the model reads and writes without touching a weight.

| Fails on | Warns on | Notes |
| --- | --- | --- |
| a token the base also has, under a different id | a `Replace` rule that does more than swap or collapse whitespace and is not in the base; invisible characters in an added or special token; one id given to two tokens; a special token in no vocabulary; base tokens that are gone; merges or tokenizer settings that differ from the base; a `tokenizer.model` that differs from the base's | added tokens, changed special tokens |

`tokenizer.model` (SentencePiece) is binary, so it is only compared with the base's by
sha256; on its own, with no `tokenizer.json` next to it, it is a warning. A base whose files
cannot be read (Hub unreachable, a gated base without `HF_TOKEN`) fails the check.

GGUF files carry their own vocabulary. The `gguf-tokenizer` check reads it in the sandbox
and compares it id by id with the trusted base's tokenizer and with the repo's own
tokenizer files, if there are any. A token under a different id fails. Base tokens missing
from the GGUF are a warning, and so is a GGUF with no trusted base to compare with. Extra
tokens past the base's last id, which llama.cpp adds as padding for some models, are a
note.

## PEFT adapters

A PEFT adapter (LoRA and the like) is loaded on top of a base model that its
`adapter_config.json` names by repo name only, so it would be used with whatever that
name points to on the day it is loaded. Step 1 pins it: the `adapter-base` check reads
each adapter config, resolves the base to a commit, and records `repo@commit` in the run
and the manifest (`lazaret:adapter_base`).

- A base that is not on the Hub, a config that names no base, or a pinned revision that
  does not match fails and stops the run. A base that cannot be read (gated, no
  `HF_TOKEN`) fails without stopping it.
- A base given as a local path is replaced by the model card's `base_model` when the
  card names exactly one, with a warning; a base that differs from the card's is a
  warning too.

Load the base at the pinned commit (`revision=` in transformers), and run the base
through Lazaret as well: the adapter's checks do not cover the base's own files.

## Weight diff

For a fine-tune, step 5 compares the weights with the base model its card names, if that
base is trusted. It uses the base's commit pinned at step 1, downloads its top-level safetensors into quarantine `base/` with the
same sandboxed download as step 2, and compares every tensor the two share in a second
container with quarantine read-only. Then `base/` is deleted.

- `lineage`: most tensors must match the base by name and shape, and the matrices must
  stay close to it (median cosine similarity 0.9 or more). A model that names a base it was
  not trained from is a warning.
- `changes`: a matrix whose change is more than 5 times the median of the same matrix in
  the other layers is a warning (norms and biases are left out: fine-tunes move some of
  them a lot). So is a matrix whose change lies mostly in one direction (30% or more,
  and over 4 times the median of the same matrix elsewhere): ROME-style model edits plant
  a fact or a trigger as a rank-one change to one layer, while a fine-tune spreads its
  change over many directions. Tensors not in the base, shape changes other than a
  resized vocabulary, and NaN or infinite values are warnings too.
- When the diff cannot apply, the step records "not applicable" and why, as a warning that
  needs sign-off. That covers: no base model named, several (a merge), a base that is
  missing, unreadable or not trusted by policy, GGUF or pickle weights, PEFT adapters, pre-quantised weights, and
  bases over `weight_diff.max_base_gb` (80 by default). Leaving `base_model` out of a card
  therefore does not skip the diff quietly.

- `lineage` counts coverage on both sides, by tensor count and by bytes (each side in its
  own dtype): the model's tensors and bytes that were compared, and the base's. Compared
  means float tensors read as finite values, or other tensors whose bytes are equal;
  tensors with another shape, missing on one side, with NaN or infinite values, or of
  another dtype with changed bytes do not count. All four shares must reach the minimum,
  since one embedding can hold most of a model on either side; an empty side counts as
  0%. A pass says the weights are close to the named base. That is evidence of lineage,
  not proof of how the model was trained. Base tensors missing from the model are a
  warning in `changes`.
- `diff` reports coverage by count and by bytes. Float tensors (F64, F32, F16, BF16) are
  compared as values; shared tensors of other dtypes (integer, 8-bit float, ...) are
  compared byte for byte, and a change in their bytes is a warning. A tensor whose dtype
  differs between the two (say F32 against BF16) is compared as values and reported; NaN
  or infinite values, and tensors that are all zeros on one side (where a relative change
  is undefined), are listed separately, so a trained bias that started at zero is not
  mistaken for a NaN.
- "Identical to the base" is said only when the two hold the same complete set of
  tensors, every one compared, with the same dtype, and unchanged.

These are heuristics with fixed thresholds. They catch a model that is not what it
claims, and narrow edits like the ones above; they are not backdoor detection, and do not
rule out a backdoor spread thinly over every layer, or one trained in with a small
change.

## GPU test

Step 6 loads the model with vLLM or SGLang on a GPU, from exactly the files promotion would
upload (the kept files plus the rebuilt weights), and runs a few test prompts. It runs after
the rebuild, so a file the model needs but that was left out is caught before promotion.

`gpu_test.provider` says where:

- `digitalocean`: a GPU Droplet (`pip install lazaret-ml[digitalocean]`,
  `DIGITALOCEAN_TOKEN`).
- `lambda`: a Lambda instance (`LAMBDA_API_KEY`, and `gpu_test.lambda_cloud.ssh_key_name`,
  a key registered with Lambda, which its API requires).
- `aws`: an EC2 instance (`pip install lazaret-ml[aws]`), with this machine's AWS
  credentials, never the bucket keys from `.env`. It needs
  `gpu_test.aws.security_group_id`, a group that lets SSH in.
- `local`: this machine's GPU, with Docker, the NVIDIA container toolkit and `bpftrace`,
  and passwordless `sudo` for `bpftrace` and `kill` (the host monitor below runs as root).
  The GPU container shares this machine's kernel and driver, so prefer a rented machine
  for models you do not trust yet.
- `none` (the default): the step waits. Run `lazaret gpu-test <run-id>` once a provider
  is set.

A rented machine is created for the run and destroyed afterwards, whatever happens. It gets
no credentials: provider tokens stay on this machine. Lazaret makes two SSH keys for the
session, a login key and the machine's own host key, which it hands over in the boot
config, so the first connection checks a known key. The boot config also schedules a
shutdown after `gpu_test.max_minutes` (90 by default; on AWS the instance then
terminates). The files are hashed on the machine and must match the promoted set exactly,
except for GGUF files beside safetensors weights, which the test does not load.
The serving image is pinned by digest (`vllm/vllm-openai:v0.35.0` or
`lmsysorg/sglang:v1.0.0` by default) and runs with the GPU, no network, a read-only root
filesystem and the model mounted read-only, with remote code off.

- `machine`: a working GPU. A model with no loadable Hugging Face safetensors variant
  (GGUF only, or no `config.json`) is "not applicable", a warning that needs sign-off.
  That is decided before the provider is: such a model is not left waiting for a GPU.
- `variants`: when GGUF weights sit beside safetensors weights, the safetensors variant is
  tested and the GGUF files are listed as not loaded, a warning that needs sign-off.
- `files`: exactly the files of the tested variant, with their hashes.
- `load`: the engine loaded the model.
- `prompts`: every prompt got an answer; an empty one is a warning. This is a smoke test:
  it shows the model loads and generates from these files. It says nothing about how the
  model behaves, and is not a test for backdoors or harmful output.
- `activity`: only the loopback interface, and only Python, the compilers Triton
  calls and `uname` ran in the container. Anything else fails. Programs are watched from the host:
  while the container runs, `bpftrace` records every program started on the machine with
  its cgroup, and Lazaret keeps those in the container's cgroup. Code in the container
  cannot hide from it or change what it reports. The harness inside the container also
  lists what it sees. The check fails if the host monitor could not watch: `bpftrace`
  missing or not root, lost events, or the container's start never seen. A rented
  machine installs `bpftrace` in its boot script.
- `teardown`: the machine was destroyed. If not, the check fails and names the machine.

Which provider and GPU were used, and for how long, are written to
`runs/gpu_sessions.jsonl`, not to run state or the manifest.

The Lambda module follows Lambda's API documentation but has not been run against a real
Lambda account yet.

### ONNX

ONNX models are left out like other runtimes' copies unless `onnx` is in
`policy.allowed_formats`. Then the ONNX models named by `policy.onnx_models` (file name
patterns, `model.onnx` by default) and their external data (`.onnx_data`, `.onnx.data`)
are kept and go through every step. Other ONNX copies, such as `model_fp16.onnx` or
`model_q4.onnx`, are left out. Lazaret reads kept models with its own parser, against a
fixed copy of the ONNX schema, in the sandbox. It fails unknown fields, custom op domains
(they need a native op library), training and sparse features, tensors whose data does not
match their shape, and external data that leaves the model folder, is not one of the pinned
files, or overlaps other data. Every op in a standard domain must exist in the ONNX standard
at the opset the model imports, from a table built from the pinned `onnx` package
(`scripts/onnx-ops.py`). onnxruntime's `com.microsoft` contrib ops, and ops only
onnxruntime defines in the standard domain (`SimplifiedLayerNormalization`, which its
exporters write), are a warning that needs sign-off. Any other unknown op fails.

ModelAudit cannot finish two kinds of real ONNX model, and these two gaps are a warning that
needs sign-off instead of a failure: a model over its 512 MiB whole-file read limit (its
byte and string detectors do not run), and a model the onnx checker refuses because it uses
ops only onnxruntime defines, when Lazaret's parser found such ops in it. Any other
incomplete ModelAudit scan of a kept model fails.

Step 5 compares each kept ONNX graph separately against the pinned base's
safetensors. It matches top-level F16, BF16, F32 and F64 initializers by name
and shape, including typed fields and external data. It does not guess how an
exporter renamed, fused or transposed weights. Missing matches, unsupported
tensors, nested graph weights and tensor attributes can require sign-off.
The comparison describes the weights only. Graph and load checks still run
during rebuild.

## Rebuild

Every weight file is written again by Lazaret, in a sandbox, under `quarantine/rebuilt/`:

- PyTorch pickle checkpoints become safetensors. They are read with an unpickler that only
  knows the functions PyTorch uses to rebuild tensors, so any other code in the pickle is an
  error rather than something that runs. Both the zip format and the older format from
  before torch 1.6 are read; storage views and bytes after the last storage are refused.
  `pytorch_model.bin` becomes `model.safetensors`
  (shards keep their numbering, with a new `model.safetensors.index.json`). Where a folder
  also has safetensors weights, its pickle files are dropped and the safetensors copy is
  used.
- Safetensors files are written again, sorted and packed. Only the `format` metadata key is
  kept; any other metadata is dropped and is a warning that needs sign-off.
- GGUF files keep only standard metadata: the `general.`, `tokenizer.`, `quantize.`, `split.`
  and `adapter.` namespaces and the model's own architecture prefix, with values outside
  `tokenizer.` at most 64 KiB. Other keys are dropped and are a warning that needs sign-off.
- GGUF files are written in canonical form: 32-byte alignment, zeroed padding, nothing after
  the last tensor, negative-zero scales set to +0, and the quants under a zero scale
  cleared. That includes a zero sub-block scale in the K quants and IQ4_XS, and the
  sub-scales or sub-mins of a K-quant block whose d or dmin is zero. Leftover quants under
  a zero sub-scale are only a note, since llama.cpp's own quantisers leave them. A NaN or
  infinite block scale fails, and NaNs in float tensors are set to one plain NaN so their
  payload bits carry nothing. This covers the float, integer, legacy, K, IQ and TQ types;
  others (MXFP4, for now) fail.
- ONNX models are written again with doc strings dropped. A model with external data gets
  one new `<model>.onnx_data` next to it, with every tensor of 1 KiB or more packed in order
  and nothing else; smaller tensors go inline. The original data files are dropped, and
  external bytes no tensor used are a warning that needs sign-off.
- Each rebuilt ONNX model is then loaded in onnxruntime (CPU only, no custom op libraries),
  in its own container with quarantine read-only, and run once with inputs of zeros (ones
  for an attention mask). The original model is run on the same inputs, and the outputs
  must be equal, with the same shapes and types: the rebuild moves where weights are
  stored and must not change what the graph computes, so any difference fails. A model
  that does not load fails the run. One that loads but whose test run fails is a warning
  that needs sign-off; one whose inputs cannot be made up (a type Lazaret does not fill)
  is a routine "not run" warning. onnxruntime's built-in telemetry is turned off in the
  worker image. One run on made-up inputs shows the rebuild did not break the model; it is
  not a proof of equivalence on every input. That comes from the `tensors` check below.
- The `tensors` check compares every tensor's hash before and after. For ONNX it also
  compares a digest of the whole graph with only doc strings and the place tensor bytes
  are kept left out: nodes, attributes, inputs, outputs, opsets, metadata, tensor names,
  types and shapes. It is taken from the source in its own container, by the rebuild,
  and from the rebuilt file read back, and all three must agree. The same graph with the
  same tensor values computes the same function. For GGUF, both sides
  are hashed in canonical form, so it shows the values are unchanged, not the bytes: what
  canonical form cleared is reported by the `canonical` check.

The rebuild uses three containers, so the one that writes the rebuilt files never vouches
for them:

1. With quarantine read-only, one hashes each source tensor (name, dtype, shape and SHA256)
   as the rebuild should write it.
2. The rebuild runs with every folder of quarantine read-only except `rebuilt/`, so it
   cannot change the source files.
3. With quarantine read-only again, another parses the rebuilt files strictly and hashes
   them.

The hashes of the first and third must match, and the rebuild must have reported the same
ones. Any difference fails the run. Hidden bytes found in a GGUF file (data under a zero scale, in
padding or after the last tensor) are cleared, and are a warning that needs sign-off.

## Promote

The last step writes a CycloneDX 1.6 ML-BOM (`lazaret.cdx.json`) and SLSA provenance
(`lazaret.intoto.json`, see [Provenance](#provenance)), signs the model folder
with OpenSSF model-signing, and uploads it to the trusted bucket at
`<trusted_bucket>/<org>/<model>/<commit>/model/`, with the signature at `.../<commit>/model.sig`
and a marker, `.../<commit>/promoted.json`, written last. A commit folder without the
marker is an unfinished promotion: do not use it.
It is the only step with bucket credentials or the signing key, and it needs
`pip install lazaret-ml[promote]`.

- It refuses a run in testing mode, or with any failed or skipped check. A run still waiting
  on a step or on approvals stays pending; run `lazaret promote <run-id>` later.
- Each warning needs `approvals.required` distinct people from `approvals.approvers`. An
  approval covers the warnings it names as they were when it was given, so a new or
  changed warning needs a new sign-off.
- With `LAZARET_STATE_KEY` set, every save of `run.json` writes an HMAC in the same file,
  so the state and its MAC are replaced together and cannot disagree after a crash.
  `lazaret promote` reads the run back and refuses it if the HMAC is missing or does not
  match, so a run edited on disk cannot be promoted. Without the key it fails as a setup
  problem. The key never enters a sandbox.
- `run.json` carries a revision. A save names the revision it read, so a process holding
  an older copy (a GPU retry next to a running request, say) is refused instead of
  overwriting newer results.
- Every read and write of a run's files (state, decision log, log head) happens under the
  run's lock, held only for that one read-check-write. An approval or rejection is checked
  and written inside one hold of the lock, against the state it is written against, so a
  reviewer never acts on, or sees, a half-written decision. The log head is written at 0
  before the first entry and moved after each entry is on disk, so a crash leaves the log
  at most one entry ahead (read as made), and a removed head is reported, not read as
  "no decisions".
- Promotion first takes a publication reservation, under the run's lock: it reads the
  decisions again, checks nothing blocks the run, and logs the reservation. That is the
  one moment after which `approve` and `reject` are refused, so a rejection that was
  accepted always stops the promotion, and one that comes too late is refused rather than
  ignored. An attempt that fails before writing anything gives the reservation back; a
  later attempt reuses it.
- The promoted files are the kept files from the pinned commit that are not weights, plus
  the rebuilt weights. Each is hashed again as it is staged and must match.
- The manifest lists the source and commit, every promoted file with its SHA-256 and
  role (and the original's hash, for rebuilt weights), files left out or dropped, scanner
  versions, every check result, template verdicts, and every warning with its finding
  identities and approvals. Promoted files are components `file:<path>`; pinned files
  that are not promoted as they are (left out, dropped, or the input of a rebuilt file)
  are `source:<path>`, so no two components share a ref. Its `dependencies` section maps
  each rebuilt file to every input it was made from: an ONNX model and the external data
  file written beside it both depend on the model and all of its old data. `verify`
  refuses a manifest with a repeated ref or a dependency on an unknown component.
- The signature is checked before anything is uploaded. Sigstore signing needs
  `signing.identity` and `signing.oidc_issuer`; without them promotion fails as a setup
  problem, since the signature could not be checked.
- Every object is written once (`If-None-Match: *`) with the SHA-256 taken when it was
  staged, so the bucket refuses bytes that changed after staging. Model files go first,
  then the manifest, the provenance, the signature and the marker.
- Before the first write, promotion fixes its upload plan: every object's key and SHA-256
  and the order they go up in. The plan is saved in the run state, under its MAC, and the
  signed files stay in the run's `promote` folder. If an upload stops partway, run
  `lazaret promote` again: it uploads exactly those files, never newly signed ones, keeps
  objects already there when their hashes match, and fails if any differs. A write whose
  acknowledgement was lost is found on the next attempt; a marker from the same plan
  counts as finished. If the `promote` folder is gone (a wiped disk, another machine),
  the plan in run state is enough for whatever is already uploaded: those objects are
  confirmed in the bucket by hash, model files are copied again from quarantine, and the
  marker is written again from the plan, which fixes every byte of it. Only a manifest,
  provenance or signature that was lost before it was uploaded cannot be recovered: it is
  never rebuilt and passed off as the first attempt's. The retry then fails and names
  them. Nothing in the bucket depends on those files, so `lazaret promote RUN
  --new-attempt` signs again: it keeps every object the first attempt uploaded as it is
  (an uploaded manifest or provenance is fetched and signed over again, not rebuilt),
  records the abandoned attempt in run state, and refuses to run while the first attempt
  can still be finished. An object in the bucket that differs from the plan stops both.
- A plan is dropped, so the next attempt signs afresh, only by the attempt that made it
  and only if none of its writes landed: no other attempt ever wrote those signed files.
  A plan from an earlier attempt is never dropped, whatever went wrong: no bucket client,
  a failed `describe`, repeated outages or a restart all leave it to be finished later.
- Evidence and recovery: the run's evidence is out of date when it was checked under
  another scan policy (the `scan` and `policy` config, by digest). Where a step ran (the
  sandbox, GPU engine or review model) is recorded but does not make it out of date.
  Finishing a signed plan is allowed with out-of-date evidence, because those exact
  signed bytes may already be in the bucket. `--new-attempt` signs again, so it needs
  current evidence and current sign-off, checked before anything changes: if it is
  refused or fails, the first attempt stays the one on record and can be tried again.
- A second promotion of the same run that read it before the plan was saved is refused
  at the reservation, before it writes. Running `promote` on a run that is already
  promoted changes nothing and leaves its result as it was.
- S3 uploads need versioning. With `require_object_lock`, they also need object lock with a
  default retention rule and a bucket policy that holds write-once for everyone, not only
  for Lazaret. Lazaret checks the policy has these two statements (from AWS's guidance on
  enforcing conditional writes), with your bucket and prefix in `Resource`:

  ```json
  {"Sid": "LazaretWriteOnce", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject",
   "Resource": "arn:aws:s3:::your-bucket/models/*",
   "Condition": {"Null": {"s3:if-none-match": "true"},
                 "Bool": {"s3:ObjectCreationOperation": "true"}}},
  {"Sid": "LazaretNoDeletes", "Effect": "Deny", "Principal": "*",
   "Action": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
   "Resource": "arn:aws:s3:::your-bucket/models/*"}
  ```

### Provenance

`model/lazaret.intoto.json` is an [in-toto v1 Statement](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md)
with an [SLSA v1 provenance](https://slsa.dev/spec/v1.0/provenance) predicate:

- `subject`: every promoted file, with its SHA-256. The manifest and the provenance itself
  are not subjects.
- `buildType` is this section's URL, and `builder.id` is the Lazaret repository. Its
  version names the Lazaret that took the run in and ran its checks, the Lazaret that
  promoted it, and the `model-signing` version that signs it.
- `externalParameters`: the repo, the revision asked for, and the run mode.
- `internalParameters`: the pinned commit, every step and check result, the warnings
  digest and each approval, scanner versions, the sandbox providers and policy digests the
  steps recorded, the worker images the sandboxed steps ran (name and image id), and
  `executions`. Nothing is read from the config at promotion: a setting is never shown
  as something that was done.
- `executions`: what the scan, rebuild and GPU test steps and the code review actually
  ran, recorded when they ran: `executed`, `failed` (attempted, did not finish),
  `inapplicable` (it could not apply, and ran nothing) or `not-run` (not attempted),
  with the images and their digests, tool versions, the reviewer that answered, the
  policy digest and the files read with their hashes. A step that finished before records were kept shows as
  `unrecorded`. The GPU test's record says only `local` or `rented`, never which
  provider. Promotion refuses a run whose GPU test loaded files other than the ones it
  is about to upload, and `verify` checks that the recorded files match the subjects.
- `resolvedDependencies`: the Hub repo at the pinned commit, every source file a promoted
  file was made from with its SHA-256 (or git blob id), including an ONNX model's
  external data, pinned PEFT base models, and the serving image the GPU test ran, taken
  from its record. Nothing is claimed for a GPU test that did not apply.
- `runDetails`: the run id, when the run started and finished, and the manifest's hash
  as a byproduct.

Changing the `scan` or `policy` settings after a run was checked makes its evidence out
of date: promotion compares the policy digest each step recorded with the current one
and refuses the run if they differ, so it has to be requested again. Changing where steps
run (the sandbox provider, the GPU engine or provider) or the review model changes
nothing that was checked; the statement keeps what was recorded.

It sits in the model folder, so the model signature covers it. It is not a separate DSSE
envelope.

### Object stores

`storage.provider` picks where the trusted bucket lives. Each provider has its own module
in `src/lazaret_ml/providers/`.

- `aws` (default): Amazon S3, as above. Credentials are `AWS_ACCESS_KEY_ID` and
  `AWS_SECRET_ACCESS_KEY`, else the machine's own; `promote_role_arn` is assumed first.
- `digitalocean`: DigitalOcean Spaces. Set `region` to a Spaces region such as `nyc3`,
  and put a Spaces access key for the trusted bucket in `SPACES_ACCESS_KEY_ID` and
  `SPACES_SECRET_ACCESS_KEY`. Turn versioning on with the API; Lazaret refuses the bucket
  without it. Spaces has no object lock and no conditional writes, so
  `require_object_lock` must be false and write-once is checked by Lazaret, not enforced
  by the store: before each upload the key must not exist, and afterwards the ETag
  Spaces returns must match the file's MD5. Someone else with write access could still
  replace a file (versioning keeps the old one), so consumers should run `lazaret verify`,
  which hashes every file against the signed manifest.

## Verify

Before using a promoted model, check it:

```bash
lazaret verify s3://your-bucket/models/org/model/<commit>/ --public-key signing.pub.pem --to ./model
```

It downloads the folder with read-only access and checks the following. The object store
is `storage.provider` and `storage.region` from `lazaret.yaml`, or `--provider` and
`--region`; on AWS it uses the default credentials, on Spaces the `SPACES_*` keys.

- `promoted.json` is there and names this commit. Without it the promotion never finished.
- The folder holds exactly the objects the marker lists, with those hashes.
- The signature verifies against the public key, or against `--identity` and
  `--oidc-issuer` for Sigstore, and covers every file in `model/`, `.gitattributes`
  included. Without these options the signer comes from `signing.public_key_file` or
  `signing.identity` in `lazaret.yaml`; with neither, the check fails as a setup problem.
- The signed manifest names this model and commit, was written by a normal-mode run in
  which every step passed or warned (a step missing from the manifest fails), and lists
  exactly the files in `model/` with their hashes.
- The signed provenance names this repo and commit as its source, was written by a
  normal-mode run, and lists exactly the promoted files with their hashes, plus the
  manifest's hash. Models promoted before 0.26.0 have no provenance and fail this check.

It exits 1 unless every check passes. With `--to`, the verified copy is kept there, and
removed if anything fails.

### Your own policy

The gate decides what it promotes; a consumer can ask for more. Keep a policy file of
your own and pass it with `--policy`; verify then checks the signed manifest against it,
after the signature, as a `policy` check:

```yaml
warnings: routine          # any (default), routine (only checks that could not apply), or none
forbid_warnings: [resolve/remote-code]
min_approvers: 2           # distinct approvers recorded for each warning
signed_approvals: true     # count only approvals whose signature checks against approver_keys
approver_keys:             # your own copy of the approvers' public keys
  ana@example.com: "ed25519:..."
passed_steps: [gpu-test]   # these steps passed, not merely warned
allowed_kinds: [safetensors, data, docs]
status_keys: ["ed25519:..."]   # whose status records (revocation, rescans) count
max_status_age_days: 30        # the newest trusted record must be this recent
require_rescan: [modelscan]    # a trusted rescan of these exact files by these scanners
max_rescan_age_days: 30
```

The policy lives with the consumer, not in the bucket, so nothing promoted can loosen
it. A manifest from before a rule's data was recorded fails that rule.

`signed_approvals` checks each approval itself. The manifest carries every signed
approval's statement and signature; verify checks the signature with the key your policy
holds for that approver, and that the statement names this repo, commit and run, the
approver it is recorded under, the warning it is counted for, and every finding identity
the manifest lists for that warning (a signature over some of them, or others, does not
count). The gate's own `signed: true` is not taken on trust, so `signed_approvals` needs
`approver_keys`.

With `signed_approvals`, every warning needs at least one verified signature even when
`min_approvers` is left at 0; `min_approvers` can raise that. A signature that does not
check, a missing statement or signature, and an approver you hold no key for never
count, and each person counts once per warning. A model with no warnings needs no
approval. A policy whose `min_approvers` is more than the people in `approver_keys` is
refused when it is read, since it could never be met.

### Revocation and status records

A promoted folder is write-once, so it cannot say later that a model was revoked or
scanned again. Status records do. They sit beside the folder, in
`<org>/<model>/<commit>.status/`, each a small JSON file with a detached Ed25519 signature,
numbered `000001.json`, `000002.json`, ... Each names the manifest digest of the promotion
it is about, so it cannot be moved to another model. Records are written once too: a new
one takes the next free number, the signature goes up before the record, and a number
already taken is never overwritten, so two publishers cannot clobber each other.

```bash
lazaret approver-key --out status.key        # an Ed25519 key pair; give consumers the public key
export LAZARET_STATUS_KEY="$(cat status.key)"
lazaret revoke s3://your-bucket/models/org/model/<commit>/ --reason "leaks a key"
lazaret rescan s3://your-bucket/models/org/model/<commit>/ --record
```

`revoke` and `rescan --record` need write access to the trusted bucket. A revocation is
carried into every later record and cannot be taken back.

`rescan --record` writes the record from the copy it verified and scanned: the manifest
digest and file hashes in it are those of the bytes it checked, and the model is not
downloaded a second time. A folder that does not verify gets no rescan record. Each check
is recorded by its reason code: a finding, or a rule today's gate would refuse the model
by, is `finding`; a check that did not finish, could not run or was not run is `error`.
`revoke` has no verified copy to go by, since it must also work on a model that no longer
verifies, so it hashes the folder as it is. A status folder that does not exist yet holds
no records; one that cannot be listed or read is an error, and nothing is written.

With `status_keys` in your policy, verify adds a `status` check:

| Evidence | Strict (default) | `--report-only` |
| --- | --- | --- |
| A trusted record revokes the model (any record, not just the newest) | fails | fails |
| A trusted rescan of these files found something, required or not, and no later complete clean rescan by that scanner (or that check) cleared it | fails | fails |
| No record, or the status folder cannot be read | fails | warns |
| A record not signed by a trusted key, changed, or about another promotion | fails | warns |
| A record or rescan dated more than five minutes ahead of the verifying clock, or a rescan more than five minutes after its record | fails | warns |
| The newest trusted record, or a required rescan, is older than the policy allows | fails | warns |
| No trusted rescan of these exact files by a required scanner | fails | warns |
| A required scanner's latest rescan did not finish, read files outside this promotion, missed a file it must read, or predates records of what it read | fails | warns |
| A required scanner has no file here that Lazaret has it read | fails | warns |

A rescan counts only if it lists the same promoted files, with the same hashes, as the
folder being verified. A record notes, for each scanner, the verified files it read; a
scanner with nothing to read is left out, and Lazaret's own checks (file roles, headers,
coverage) are marked as such, so none of them can stand in for a required scanner. A
check that had nothing to apply to is left out too. A clean scanner entry counts only if
it lists verified files, each once, and every file the gate has that scanner read: the
scan step's coverage rule, by file role (ModelAudit reads safetensors, GGUF, ONNX and
pickle weights; ModelScan and Fickling pickles; gguf-radar GGUF files). A scanner with no
such file here cannot meet `require_rescan`.
Records signed before Lazaret noted what each scanner read still verify, but their clean
rescans no longer meet `require_rescan`: run `lazaret rescan --record` again.

Each finding stays until a later clean rescan by the same scanner, of the same files,
that counts as above and also read every file the finding's scan read (a finding that
does not say what it read needs a complete scan). One of Lazaret's own checks clears its
own earlier finding with a later clean run of that check that finished; it never clears a
scanner's finding, and a scanner never clears a check's. An error, a partial scan, a
scanner or check with nothing to apply to, an older-style clean entry, a rescan of other
files, or one with the same time as the finding clears nothing, and a later finding
never replaces an earlier one. A revocation is never cleared.

Times must carry a time zone and are compared in UTC. A record and each rescan in it
may be up to five minutes ahead of the verifying clock, each on its own (exactly five
minutes is allowed), and a rescan up to five minutes after its record; past that the
record is wrongly dated and cannot show freshness or clear a finding, though its
revocations and findings still count.
`rescan --record` refuses to write a rescan dated after its record. Whoever controls the bucket can hide newer records, a revocation
included, but only until the newest record left visible is older than
`max_status_age_days`; without a maximum age a hidden revocation goes unnoticed, so set
one and publish a record (a rescan, say) more often than that.

Rotating the status key: a new key carries forward only what it signed itself, not the
old key's revocations. Add the new public key to consumers' `status_keys` beside the old
one, run `lazaret revoke` again with the new key for every model the old key revoked, and
only then drop the old key. A consumer that drops it early still fails in strict mode (on
a record it cannot check), but in `--report-only` mode that is only a warning.

### What verify proves, and what it does not

`verify` proves that the files are exactly what a Lazaret promote step signed with your
key (or Sigstore identity), and that the manifest and provenance signed with them say
every step passed or warned. It does not prove more than that:

- The manifest and provenance are written and signed by the same promote step, with the
  same key or identity as the model. They are Lazaret's own account of its run, not
  evidence from anyone else. Whoever can sign as that key or identity can produce a
  folder that verifies, whatever happened to the model. In SLSA terms this is about
  Build Level 1: provenance exists, but nothing outside Lazaret vouches for it.
- It does not run any check again. It trusts what the run recorded.
- A promoted model had no failed check and every warning signed off. That is not the
  same as safe: each check has limits, described in its own section above, and the
  evaluation below shows what they were tested against.
- Approvals in the manifest are names unless the gate ran in team mode. In team mode
  each approval's signed statement is in the manifest, and a policy with
  `signed_approvals` and your own `approver_keys` checks it independently of the gate.
  See [Approving and rejecting](#approving-and-rejecting).
- Without a status policy it says nothing about what happened after promotion: a
  revocation or a newer rescan is only seen through status records.

So keep the signing key or identity with the promote step only, and treat `verify` as
proof that the model is the one your gate passed, not as an independent audit.

### Rescan

Scanners learn about new attacks, so a model promoted last month was only checked
against what the scanners knew then. To scan it again with today's scanners:

```bash
lazaret rescan s3://your-bucket/models/org/model/<commit>/ --public-key signing.pub.pem
```

It runs `verify` first and stops there if that fails. Then it puts the promoted files in a
new quarantine and runs the scan step on them in the configured sandbox: header checks,
every scanner, coverage and sandbox activity. Lazaret's own manifest and provenance are
not scanned. The bucket is never changed.

Each file is scanned in the role the signed manifest gives it (an ONNX model, ONNX
external data, a data file, ...), read with the same classifier the intake uses. A file
whose signed role and name disagree, or that the manifest does not list, fails the
`roles` check.

It exits 1 if the folder does not verify, a check fails, or a check raises a finding that
no approval covered when the model was promoted. Every warning is made of findings, and
each finding has an identity: the file in the pinned commit it is about and that file's
hash (a rebuilt weight counts as the original it came from), the evidence, the tool and
its version, and a digest of the scan and policy config. The signed manifest lists each
warning's identities and the ones each approval covered. A finding that differs in any
of these, including the same text on another file or from a newer scanner, goes back for
review. A model promoted before identities were recorded has none, so any warning on it
goes back for review. Taking a failed model out of use is up to you; promoted files are
never replaced. Run it from a schedule, for example after updating Lazaret or the
worker image.

### Offline verification summaries

An independent verifier can supply a signed
[SLSA verification summary](https://slsa.dev/spec/v1.2/verification_summary)
for a local file. Obtain the public key, verifier ID, expected resource URI,
minimum build level and policy from a trusted channel outside the envelope.
Keep the verifier key separate from the promotion key.

```bash
lazaret verify-vsa lazaret.cdx.json --envelope summary.dsse.json \
  --public-key verifier.pub.pem --policy verification-policy.json \
  --verifier-id https://verifier.example/review \
  --resource-uri https://models.example/revision/lazaret.cdx.json \
  --minimum-build-level 2
```

This command accepts a single Ed25519 signature in a
[DSSE envelope](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md)
with payload type `application/vnd.in-toto+json`. It requires an in-toto v1
statement with one subject named by the local basename, SHA-256 digests of
the file and the exact policy bytes, a passing v1 summary and one build
level from 1 to 3. The envelope and PEM key are limited to 1 MiB each.

Success means the supplied key signed that claim. The command does not
contact a service, establish signer independence, check revocation or
freshness, or verify other files. Run `lazaret verify` separately for the
promoted folder. No signer is configured and promotion issues no summary.

## Evaluation

The [benchmark guide](docs/benchmark.md) covers local fixtures, model runs,
quantization probes and how to interpret coverage.

`lazaret bench` runs a synthetic attack corpus and a set of clean models through the
pipeline. In the latest run, rescored under results schema 3 (nothing run again),
Lazaret's defence held for 17 of 19 attack samples; the other 2 were refused too, but by
a scanner error and a coverage gap, not by a finding, which is not counted as a catch. It flagged 0 of 3 clean controls; 2 of 6 real clean models passed with
nothing to sign off.
The corpus is small and synthetic, and was written by the same author as the defences,
alongside them, so it shows that each defence works on a clear case, not coverage
against real attacks or a fair comparison with other tools. See
[docs/evaluation.md](docs/evaluation.md) for the method, the tables and the limits; the
numbers come from [docs/results/](docs/results/).

## Running the sandbox

This needs Linux. On Windows, use WSL2 with Ubuntu and run Lazaret inside it:

```bash
bash scripts/setup-wsl-sandbox.sh   # Docker Engine, gVisor and monitoring; asks for sudo
lazaret sandbox pull                # the worker image for this release, from ghcr.io
lazaret sandbox check               # start a sandbox and run its self-test
```

Each release builds the worker image from the tagged code, pushes it to
`ghcr.io/sartajbhuvaji/lazaret-worker`, and signs it with Sigstore as the release
workflow. The package records the image's digest, so `lazaret sandbox pull` gets exactly
that image and Docker checks the bytes against the digest. To check the signature too:

```bash
cosign verify ghcr.io/sartajbhuvaji/lazaret-worker@sha256:<digest> \
  --certificate-identity-regexp '^https://github.com/SartajBhuvaji/lazaret/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

From a source checkout there is no published image: run `lazaret sandbox build` instead,
and leave `sandbox.image` unset to use it. A `sandbox.image` you set must be pinned by
digest (`name@sha256:...`). Either way, each task checks the image and starts its
containers from that image id, so a tag moved in between changes nothing, and the full
id is recorded in every step's sandbox check and in the provenance.

The release workflow pins every GitHub Action to a commit, and builds the worker image
and the PyPI files from `.github/build-requirements.txt`, which pins the build backend,
the build tools and Lazaret's own dependencies by hash.

### On a remote machine

With `sandbox.provider` set to `digitalocean` or `aws`, the sandbox runs on a fresh
cloud machine instead of this one, so untrusted files never reach this machine's kernel.
The first sandboxed task of a command creates the machine; it is destroyed when the
command ends, whatever happens. If it cannot be destroyed, the command says so and names
it.

- The machine's boot script installs Docker, gVisor and the monitored runtime, the same
  sandbox as `scripts/setup-wsl-sandbox.sh` with DirectFS off. gVisor is one pinned
  release, downloaded from gVisor's package pool and checked by SHA-256 before it is
  installed, never whatever the release channel has that day. It schedules a shutdown after
  `sandbox.max_minutes` (240 by default).
- It runs the published worker image, pinned by digest, which it pulls from ghcr.io. A
  source checkout must set `sandbox.image` to an image pinned by digest.
- It gets no secrets. Lazaret copies its own code to it and drives its sandbox over SSH,
  checking the host key it handed out at boot.
- The quarantine is kept on both sides: new or changed files go up before each task, and
  come back after a writable one, each checked against the SHA-256 the machine reported.
  Promotion still runs on this machine, so the model's bytes come back here.
- `digitalocean` needs `DIGITALOCEAN_TOKEN` and `pip install lazaret-ml[digitalocean]`
  (default size `s-4vcpu-8gb`, Ubuntu 24.04). `aws` uses this machine's AWS
  credentials and `pip install lazaret-ml[aws]`, and needs `sandbox.aws.security_group_id`
  (default `m7i.xlarge`, Ubuntu 24.04, 100 GB disk).

These are ordinary VMs, each with its own kernel under the provider's hypervisor; size
them for the model, since the weight diff downloads its base model too. The provider,
size and minutes go to `runs/gpu_sessions.jsonl`, not to run state.

## Usage

Copy `lazaret.example.yaml` to `lazaret.yaml` and `.env.example` to `.env`, then
(upgrading? see [docs/migration.md](docs/migration.md)):

```bash
lazaret config                                    # loaded settings, and which secrets are set
lazaret request https://huggingface.co/org/model  # start a run
lazaret request org/model --testing --skip gpu-test,weight-diff   # testing mode, never promotable
lazaret status <run-id>
lazaret checks <run-id> [--step scan]             # every check, in full, or one step's
lazaret approve <run-id> --check scan/fickling --reason "..." --by you@example.com
lazaret approve <run-id> --routine --reason "..." --by you@example.com  # checks that could not apply
lazaret reject <run-id> --reason "..." --by you@example.com    # never promote this run
lazaret promote <run-id>                          # once nothing blocks it
lazaret status <run-id> --strict                  # exit 0 only if promotable or promoted
lazaret approver-key --out ~/.lazaret-approver    # team mode: your own approver key
```

Every command takes `--json`.

Step 2 checks the size first: it refuses a run whose files to fetch add up to more than
`download.max_total_gb` (200 by default), or that has less free disk than
`download.disk_factor` (2.2) times that total, before anything is fetched. The
`download` check says how much it fetched. Quarantine is a folder in each run's folder;
`storage.quarantine_bucket` is not used.

### Interrupted downloads

The sandbox worker retries an interrupted transfer once. If it received part
of a file, it asks for the remaining bytes from the same pinned URL. When the
server sends the full file instead, the worker starts the file and both hashes
over. A partial response must match the requested offset and pinned size.
The host still verifies the entire file against the pinned digest.

This happens automatically during a running download, including base weights.
By default a new job starts from scratch.

#### Keep completed ranges across restarts

For large public files, choose a range size in MiB and pin the revision.
After an interruption, repeat the same command on the same persistent disk.

```bash
lazaret request Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --checkpoint-mib 256
```

This starts a fresh intake. It repeats resolution, policy and sandbox checks
and carries no approvals forward. Only public files larger than the range
size with a pinned SHA-256 use checkpoints. Private and gated repositories,
separate base comparisons and smaller files keep their normal download path.
The server must support HTTP ranges. If it ignores a range, retry without
`--checkpoint-mib`. Use a worker built with checkpoint support.

Each range runs as a separate sandbox task. The host checks the task's
activity, network destinations and files before saving the range under
`runs_dir/.checkpoints`. Remote workers copy each completed range back to
the host. Losing a worker can cost the current range. Losing the host disk
loses all progress. Smaller ranges save progress more often and start more
containers. The default disk factor of 2.2 covers assembly. The minimum for
checkpoint downloads is 2. Keep enough space for the full preflight estimate
in addition to any existing cache and earlier run folders.

Reuse requires the same repository, revision, path, length, digest and range
size. Lazaret rehashes saved ranges and verifies the assembled file against
the pinned digest. The download check reports bytes reused. Successful
downloads clear their ranges. Treat abandoned ranges as untrusted bytes.
You can delete the checkpoint directory when no downloads are running.

### Preview an intake

```bash
lazaret inspect Qwen/Qwen2.5-0.5B-Instruct
lazaret plan Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --json
```

Both commands query Hub metadata without fetching repository files, writing a run,
starting a sandbox or contacting a code reviewer. Use the returned commit with
`request --revision` to keep the same revision if a branch moves.

`inspect` checks the revision, access metadata, author, license and formats.
Architecture, parameter counts by dtype and declared bases come from the Hub.
A token's presence does not confirm permission to download gated files.
Counting Python files cannot rule out remote code.

`plan` adds the download budget, a local free space check and a file list.
Each listed file is marked `intake`, `scan-only` or `skip`. Estimates use
the same selection and disk factor as the download step. Separate base
downloads, retries and remote disk capacity are outside this estimate.

Both support `--json` with sizes in bytes. Exit 1 means a preflight check
failed. Exit 2 indicates an input or configuration error. Exit 0 can include
warnings. Full intake still needs to verify the files and check the code,
dependencies and runtime behavior.

### Approving and rejecting

`approve` signs off warnings as they are at that moment, and `reject` stops a run from
ever being promoted; a rejection cannot be undone. Both need a reason, and the person
deciding (`--by`, or `LAZARET_APPROVER`) must be listed in `approvals.approvers`. Each
warning needs `approvals.required` sign-offs from different people, not necessarily the
same people for every warning.

There are two modes:

- Single operator (no `approvals.keys`, the default): `--by` is a name you give, not a
  login, and nothing checks it. So `approvals.required` must be 1; a config asking for
  more without keys is refused.
- Team: `approvals.keys` lists each approver's Ed25519 public key. Each person makes a
  key pair with `lazaret approver-key --out FILE`, keeps the private key to themselves,
  and gives it in `LAZARET_APPROVER_KEY` when they approve. Each approval is signed over
  the run, its commit, the warnings it covers, the reason and the time, and counts only
  if the signature checks against that person's listed key. The gate holds public keys
  only, so the run state key alone cannot make another person's approval count.
  Rejections are not signed: a rejection can only stop a run.

- Warnings are of two kinds. A routine one is a check that could not apply to this model
  (no base to diff, a GGUF model the GPU test cannot load, left-out files
  too large to scan). `--routine` signs off all
  of those at once. Anything else is a finding, and each one is named with
  `--check step/check` (repeat it for several).
- `lazaret checks` shows every line of a detail that `status` shortens, whether each
  warning is routine, and who has signed it off. Every line also goes into the manifest.
- An approval covers warnings only. It never clears a failure, a skipped check or
  testing mode.
- If a warning changes later, for example because a check is run again, earlier
  approvals of it stop counting and `status` says so.
- Both commands read the run back with its MAC checked, so `LAZARET_STATE_KEY` must be
  set.
- Decisions are kept apart from the pipeline's state, in `decisions.jsonl` in the run
  folder: an append-only log where each entry names the hash of the one before and carries
  its own MAC, with the last one recorded in `decisions.head`. A pipeline process saving
  an older copy of the run cannot remove a decision, two people deciding at the same time
  are both kept, and an entry that is changed or dropped makes the next read fail. A
  running `request` stops at the next step once the run is rejected.
- In single-operator mode anyone who can write the run folder and holds the state key
  can approve under any listed name. Team mode closes that for approvals, as long as the
  private keys stay off the gate machine.
- Approvals and their reasons go into the manifest when the model is promoted, as
  recorded. In team mode the signatures are in the run state with them.

`request` and `status` exit 1 when the run failed, stopped or was rejected, and 0
otherwise, with the run printed either way; errors in the command itself exit 2. With
`--strict` they exit 0 only when the run is promotable or promoted: 3 when it needs
sign-off, 4 when a step is still to run (the GPU test with no provider). The JSON output
says the same in `decision`: `promoted`, `promotable`, `needs-review`, `waiting`,
`failed`, `stopped` or `rejected`, and `review` gives the sign-off progress by the
gate's own rule.

### Web UI

`lazaret ui --by you@example.com` serves a page at http://127.0.0.1:8321/ to follow runs,
start new ones from a Hugging Face URL, read each step's checks, see a changed chat
template side by side with the base model's, and approve the warnings you tick or reject
the run. It uses the same code as `approve` and `reject`, so the same rules apply, and
it shows sign-off progress as the server works it out. Without `--by` the page is read
only: it cannot start runs, approve or reject. Nobody signs in to the page; it says who
it decides as, and in team mode it signs approvals with `LAZARET_APPROVER_KEY` from the
environment it was started in.

- It listens on a loopback address only and checks the Host header. Anyone who can open
  the page acts as the `--by` person, so do not forward the port.
- Each change needs a token the server makes at start, so other sites cannot act through
  your browser.
- Model names, file names and templates come from the Hub and are shown as text only.
- It needs nothing beyond the base install. Runs started from the page are
  `lazaret request` processes; their errors are kept in `runs/ui-requests/`.

## Layout

| Path | Contents |
| --- | --- |
| `src/lazaret_ml/` | `cli.py` (commands), `config.py`, `runs.py` (run state), `decisions.py` (approve, reject) |
| `src/lazaret_ml/hub/` | Hugging Face Hub client, model references |
| `src/lazaret_ml/steps/` | the pipeline steps: `resolve`, `download`, `scan` (with `scanners`), `template_check`, `weight_diff`, `rebuild`, `promote` |
| `src/lazaret_ml/formats/` | strict readers and writers: safetensors `headers`, `tensors` (and PyTorch checkpoints), `gguf_file`, `gguf_meta`, `onnx_file`, `data_files` |
| `src/lazaret_ml/sandbox/` | `docker.py` (containers under gVisor), `monitor.py`, `proxy.py` (egress proxy) |
| `src/lazaret_ml/worker/` | code that runs inside the sandbox: `main.py` (jobs), `rebuild`, `templates`, `weightdiff` |
| `src/lazaret_ml/trust/` | `bucket.py` (trusted bucket), `manifest.py` (CycloneDX ML-BOM), `provenance.py` (SLSA), `verify.py` |
| `src/lazaret_ml/ui/` | `server.py` (`lazaret ui`) and the page in `static/` |
| `src/lazaret_ml/bench/` | `corpus.py` (synthetic attack corpus), `harness.py` (benchmark) |
| `src/lazaret_ml/data/` | `known_templates.json`, `worker-requirements.txt` (image packages, hash-locked) |
| `scripts/` | `setup-wsl-sandbox.sh`, `gvisor-trace.json` (what gVisor reports), `known-templates.py` |
| `tests/` | pytest suite; `tox -e sandbox` runs the tests that start real containers |
| `docs/` | `evaluation.md` (benchmark write-up), `results/` (the results files it is built from), `migration.md` (upgrade notes) |

## Development

```bash
make install    # editable install and pre-commit hooks
make check      # lint, types, tests
make build      # wheel and sdist into dist/
```

`tox -e sandbox` runs the tests that start real containers under gVisor, as CI does. They
include an end-to-end test (`tests/test_e2e_real.py`) that takes a tiny public GGUF model
through every step with the CLI: request, sign-off, promote to a `file://` bucket with a
key made for the test, and `verify`, which must then fail once a promoted byte changes.

See [CONTRIBUTING.md](CONTRIBUTING.md) for branches, PR labels and releases, and
[SECURITY.md](SECURITY.md) to report a bypass.

## License

MIT
