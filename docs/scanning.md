# Static scans and format support

[All guides](README.md)

Use `lazaret checks <run-id> --step scan` to see the results. For a fine-tune, also see [model checks](model-checks.md).

## Static scans

A reported Hugging Face campaign placed malicious content after the final
GGUF tensor. Inspect trailing bytes and review the canonical rebuild result
before using a GGUF model. [Malspark campaign report](https://malspark.com/blog/malicious-gguf-models-hugging-face/)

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
| `headers` | malformed GGUF or safetensors headers, invalid shard indexes; a data file that breaks the rules above; see [ONNX](#onnx) for graph checks | ONNX contrib ops and ops only onnxruntime defines, unused initializers or external bytes, unread external data; control characters or a byte order mark in a text file |
| `architecture` | missing or duplicate tensors, inconsistent layer counts, wrong dimensions, out-of-range tokenizer IDs | unexpected tensors, mixed precision inconsistent with declared dtype, an output matrix that differs from the embedding it is tied to, a config that names a known class without its model type |
| `tensor-anomalies` | NaN, infinity, incomplete worker result | constant matrices, extreme peaks, repeated weights, unusual layer scale or precision, readable text in place of weights |
| `promoted-data` | incomplete worker result | safetensors metadata no exporter writes, a JSON file nothing refers to, a tool description that asks for credentials or shell commands; see [promoted data](#promoted-data) |
| `modelscan` | critical or high findings | medium findings |
| `modelaudit` | critical findings, Python code stored in a Keras Lambda layer | other warnings |
| `gguf-radar` | malicious verdicts | suspicious or incomplete verdicts |
| `fickling` | overtly malicious code, a pickle whose zip checksum is wrong, an unsafe import, or a denied ML import in either `from … import …` or plain dotted `import` form, including recognized model and checkpoint loaders | another unsafe-listed import from an ML library, a malformed pickle |
| `coverage` | a weight file not read by every check its format needs | a left-out file that was not scanned |

Pickle files need ModelScan, ModelAudit and fickling, safetensors need the header check and ModelAudit,
and GGUF needs gguf-radar and ModelAudit. ONNX models need the header check and ModelAudit,
and their external data files the header check, like every kept data file. A scanner that errors, times out or prints
something unreadable fails. Left-out files in other runtimes' formats are scanned by
ModelAudit, and a finding in one fails the run. A left-out PyTorch pickle also counts as
scanned when ModelScan and fickling both read it to the end, since ModelAudit often stops
part way through a large one. The part ModelAudit skips is its search for a pickle hidden
inside raw tensor data, which loading the file does not unpickle. ModelScan needs TensorFlow to read the
Lambda layers of a `.keras` file, which the worker does not have, so that is a note and
ModelAudit reads them. TensorBoard training logs
(`events.out.tfevents.*`) are left out and listed too, but never downloaded or scanned,
since nothing loads them as a model. The Trainer's `training_args.bin` is left out and
never promoted, but it is a pickle, so it is downloaded and needs ModelScan, ModelAudit
and fickling like any kept pickle. A threat in it fails the run; a warning on it (it
pickles training library classes) is a note.

ModelAudit takes some Flax files for pickles. A `flax_model.msgpack` that starts with a map
of two to four entries has a first byte that means "look up an extension number" in a
pickle, and ModelAudit fails it for an opaque extension call. Python refuses to unpickle
such a file at that byte. So for a left-out Flax file, the worker reads the structure of the
whole file. If it is one msgpack map with nothing before or after it, the findings that come
from this misreading are notes. The file still counts as not scanned, and any other finding
in it keeps its level.

It does the same with PyTorch weights. A `.bin` archive keeps each weight as raw numbers in
its own entry, and when those numbers start with a byte that also starts a pickle, ModelAudit
reports an unfinished pickle and fails the file. So for a left-out PyTorch file, the worker
checks the entry. The archive's `data.pkl` must use it only as the numbers of a tensor of
that size, and Python's own pickle reader, started at each reported position, must stop
before it looks up any name. Then those findings are notes. A finding that names an import or
a call, or one in an entry that is not a tensor, keeps its level.

fickling decompiles each pickle (every `.pkl` in a PyTorch zip, or the five pickles of a
legacy PyTorch file) and runs its analyses with its ML allowlist. It flags an import as
unsafe when any part of the module path is on its list, so a training file that pickles
`accelerate.utils.dataclasses` would fail; when the top-level package is a known ML library
(torch, transformers, accelerate and so on) that is a warning instead. fickling's notes on
ordinary calls, which every PyTorch file has, are shown as notes only. So is ModelAudit's
warning that it cannot prove `torch._utils._rebuild_tensor_v2` is safe to import: every
PyTorch checkpoint calls it, and the pickle is rebuilt to safetensors anyway.

### Promoted data

Configs, safetensors metadata, model cards and tool lists are promoted as they are, so text
hidden in them reaches whoever uses the model. These checks make unexpected text visible.
Each finding is a warning that needs sign-off, never a failure.

- `promoted-data` (scan) reports a safetensors metadata key other than `format`, `license`,
  `licence`, `source`, `organization` or `training`, or a value over 512 bytes; a JSON file
  that no loader reads and no config names; and a `description` in a JSON file that mentions
  credential files, downloads or encoded commands.
- `config-keys` (resolve) reports an unknown top-level key in `config.json` that holds free
  text, and any config text over 512 bytes. Unknown numbers and short setting-like values
  (`"rmsnorm"`) are not reported, since custom models have many.
- `remote-code` (resolve) also reports classes a config asks sentence-transformers to import by
  dotted path: `activation_function`, `activation_fn`, `sbert_ce_default_activation_function`,
  `tokenizer_class`, and the modules in `types`. Common PyTorch activations and the library's
  own classes are accepted.
- `card-text` (resolve) reports a command in the model card that downloads a script and runs
  it. The card is also sent with the Python files when the code review runs.
- The `tokenizer` check (template) reports `suppress_tokens`, `begin_suppress_tokens` or
  `forced_eos_token_id` unless the trusted base has the same value or the model type uses
  the setting by design, as Whisper and Marian do.

The rules match names and shapes, not meaning. Text that imitates a setting, sits under a
known key within the size limit, or is worded without the listed patterns is not reported.
Some honest models do get a warning, most often for stray JSON files such as evaluation logs.

### Refused files

A model with an unsupported file, or with no supported weights, is refused by the resolve step and
never downloaded, so no scanner sees it. The `refused-files` check then reads the files behind
the refusal, as bytes and text, and fails on:

- a pickle or PyTorch archive under a name that does not say so, such as `weights.dat`;
- a text file, such as a `Dockerfile`, that downloads a script and runs it;
- an Ollama `Modelfile` whose `SYSTEM`, `TEMPLATE` or `MESSAGE` text names files that hold
  keys or passwords;
- a TensorFlow graph with `ReadFile`, `WriteFile` or Python function operations;
- a `config.json` setting that names a refused ONNX, TensorFlow, TF Lite or Keras file whose
  contents are not that format.

The check only adds a finding. A model with nothing hostile in its refused files stays
refused. It reads at most 50 files, text files up to 1 MiB and graphs up to 64 MiB, and names
the ones it did not read in full.

### Standalone tensor checks

The `tensor-anomalies` check runs automatically during `scan`, even without
a base model or config. The read-only worker checks F16, BF16, F32 and F64
values in kept safetensors, GGUF and ONNX models. This adds a pass over those
weights. NaN or infinity fails the scan, even in a small bias or a constant
used as a mask. Empty tensors and unsupported value types count as skipped.
Checked and skipped totals must match the validated counts for each file.

Run `lazaret checks RUN_ID --step scan` to see a row for each kept format.
The `tensor-anomalies` check in `checks --json` and `status --json` includes
`tensor_coverage`, keyed by `safetensors`, `gguf` or `onnx`. Each row counts
files, checked tensors and skipped tensors. ONNX external data counts with
its graph. Left-out exports are outside this report.

The skipped total is the sum of `empty` (no elements), `unsupported_dtype`
(no standalone decoder for the selected layout) and `block_scale` (NVFP4
scales used to decode weights). A checked tensor may still have a finding.
A missing shard, mismatched count or incomplete skip breakdown fails the
check and blocks promotion. Older runs have no breakdown.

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
(including all zeros), values that differ by less than 0.0001 of the peak, or a peak that
stands apart triggers a warning. A peak stands apart when it is at least 64 times the root
mean square (RMS) and, among the 1,024 largest magnitudes, one is at least 8 times the
next. The worker also compares nonconstant
tensors with matching shapes and names that differ by a layer number after
`layers`, `layer`, `blocks`, `block`, `blk` or `h`. Safetensors shards share a directory
for this comparison. Each ONNX model has its own comparison group limited
to named top-level initializers.

- Identical bytes with the same dtype in different layers trigger a warning.
  For ModelOpt weights the comparison uses decoded values and treats both signs of zero as equal.
- With at least five comparable layers, the worker flags RMS above 16 times
  or below 1/16 of the group median, and dtypes that differ from a strict majority.

### Copies in two formats

When a repo keeps both safetensors and GGUF files, the worker matches the tensors the two
share, by llama.cpp's names for the `llama`, `qwen2`, `qwen3` and `glm4` architectures or by
an identical name, and dequantizes the GGUF side. Each run of 256 values must point the same
way in both copies: a cosine similarity below 0.3 is a warning, for the three worst tensors
of each GGUF model.

The values themselves are not compared, because honest copies differ. In the official F16
GGUF of Qwen2.5-0.5B-Instruct, tensors differ from the safetensors by up to half their norm,
which fits a rescaling before quantization. Over seven of its tensors in three of its
files, the lowest similarity was 0.47. A change that keeps the direction of a run, such as a
scaled row or an edit to a few values, is not found. Tensors whose names or shapes do not
match, and block types the weight diff does not decode, are not compared.

### Reading an anomaly finding

Use `lazaret checks RUN_ID --step scan` for the full list. In `checks --json`
and `status --json`, the `tensor-anomalies` check includes a `tensor_findings`
array. Each entry gives a stable code, severity, file path, tensor name or
graph position, observed value and threshold. Duplicate findings also identify
the reference tensor in `peer`. The reference is chosen by path and tensor name
so a rescan of tied weights gives the same result.

| Code | Observed | Threshold or expected value |
|---|---|---|
| `nonfinite` | First NaN or signed infinity | Finite values only |
| `all_zero` | Zero across the matrix | Minimum 1,024 elements |
| `constant` | Single nonzero value across the matrix | Minimum 1,024 elements |
| `near_constant` | Largest minus smallest value, divided by the peak | At least 0.0001 |
| `peak_rms` | Peak magnitude divided by RMS, when the peak stands apart | At least 64 |
| `duplicate` | Identical weights in sibling layers | Exact match with the same dtype |
| `layer_rms` | Signed log2 ratio to the layer median | Absolute value greater than 4 (16 times higher or lower) |
| `minority_dtype` | Tensor dtype | Dtype of a strict majority of comparable layers |
| `zero_scale` | NVFP4 blocks whose scale is zero while their packed values are not | None |
| `block_seam` | How the NVFP4 scales do not fit the weight | One scale for each complete block of 16 values, and a global scale |
| `scale_alphabet` | Distinct values among at least 1,024 block scales | More than 2 |
| `scale_product` | Largest block scale times the global scale, or 448 (the E4M3 maximum) times an FP8 scale | At most 1,000,000 |
| `divergence` | Lowest cosine similarity of any 256 values in a row between a GGUF tensor and its safetensors copy | At least 0.3 |
| `quant_twin` | A full precision tensor named as a copy of a quantized weight | One copy |
| `readable_text` | Bytes in a row of a floating point tensor that are printable text | Fewer than 16 for a whole tensor, 64 inside one |

`nonfinite`, `zero_scale` and `block_seam` fail the check. The other codes are warnings. For example,
a sparse projection can exceed the peak threshold, and tied weights can
explain a duplicate. Review the model design before signing off. The CLI
rounds peak ratios for display. Approvals bind the full value in the JSON.
Missing or inconsistent evidence for a finding fails the scan.

Large peaks alone are common. Trained models often have a few channels with weights far
above 64 times the RMS, and those values usually fall off step by step. A planted value
usually has nothing near it.

Some models, such as small BERT embedding models, have one channel with a very large weight
in several layers, and in a few of those layers only that weight is left. The warning is
dropped when every value that stands apart is in one row or column, and another layer has a
peak in the same row or column that does fall off step by step and is at least half as large
(both divided by the 1,024th largest weight of their matrix). A value planted in that same channel, at a similar size, is not
found. The rule does not find a planted value less than 8 times the largest
ordinary weight, one hidden behind a series of steps smaller than 8, or more than 1,023 equal
values.

These thresholds are heuristics. Shared weights, sparsity and mixed precision
can be intentional. The near-constant rule finds data hidden in the low bits
of a matrix that holds one number. It does not find the same data in the low
bits of trained weights. Review warnings before promotion. A clean scan cannot
rule out a backdoor. The check fails if it exceeds 100,000 comparable matrices
or 200 findings. Upgrade the worker with the client to run this check.

### Architecture consistency

`lazaret checks <run-id> --step scan` shows the `architecture` result.
The read-only worker compares the root `config.json` with the kept root
safetensors headers across shards. It runs without network access or a GPU.
Use a matching worker image when upgrading. A missing worker result blocks
the scan.

| Layout | Checks specific to the layout |
| --- | --- |
| Llama and Mistral | Grouped-query projection widths, head dimensions and gated feed-forward layers |
| Qwen2 and Qwen3 | Qwen2 projection biases and Qwen3 query and key normalization |
| Qwen2-MoE and Qwen3-MoE | Which layers have experts, the router, every expert's projections, and the shared expert and its gate in Qwen2-MoE |
| Gemma and Gemma2 | Explicit attention head widths and Gemma2 feed-forward normalization |
| BERT | Word, position and token type embeddings, encoder projections, masked language model heads, and the output layer of a classification, question answering or multiple choice model, with one row per label in the config |
| GPT-2 | Position embeddings, fused attention and transposed Conv1D projection dimensions |
| ChatGLM | Padded vocabulary, fused grouped-query attention and the legacy output projection |
| GLM and GLM4 | Split attention projections, fused feed-forward projection and GLM4 sandwich normalization |

The check compares vocabulary size with embedding rows. When a root
`tokenizer.json` is present, vocabulary and added token IDs must fit those
rows. A tied language model may omit a separate output matrix. If it stores
one, the check compares it with the embedding byte for byte, and a difference
requires review.

Older checkpoints also store a few constants next to the weights: BERT's
`position_ids`, and GPT-2's causal mask (`attn.bias`) and mask value
(`attn.masked_bias`). Each has one right value, so the check compares the bytes
with it. A constant with any other value, shape or type counts as an
unexpected tensor. Everything else is read from metadata only, so the check
cannot show that the model behaves as intended.

The worker limits the config to 2 MiB, the tokenizer to 64 MiB and the
layer count to 4,096. It reports an inapplicable check for other families,
missing root config or weights, and explicit ModelOpt profiles. It excludes
`adapter_model.safetensors`.

Some layouts of known families cannot be expressed here: a supported model
type with a quantization configuration, expert layers in a dense family or
cross-attention, the GLM MoE and GLM and Qwen vision variants, and Qwen MoE
experts stacked into one tensor per projection. The result is then
`layout not checked` with the reason. It passes as inapplicable, like a family
Lazaret does not know, and every other check still runs. An empty or malformed
`quantization_config` or `vision_config` requires review instead. For Qwen MoE
models, a config that declares more expert tensors than the files hold fails
before any layout is built.
For registered Kimi and MiniMax checkpoints, the report identifies the
specialized layout, such as mixture of experts, latent or hybrid attention,
or multimodal input. Missing or malformed markers required by a declared
layout fail the check. Task-specific tensors outside the supported layout
can require review.

| Family | Shapes checked | Layout not checked |
| --- | --- | --- |
| GLM | `chatglm`, `glm`, `glm4` | GLM MoE and vision model types such as `glm4_moe` and `glm4v` |
| Qwen | `qwen2`, `qwen3`, `qwen2_moe`, `qwen3_moe` | Qwen vision model types such as `qwen2_vl` and `qwen3_vl_moe` |
| Kimi | None | Every registered model type, including `kimi_k2`, `kimi_linear` and `kimi_vl` |
| MiniMax | None | Every registered model type, including `minimax_text_01`, `minimax_m1` and `minimax_m2` |

`REVIEW_FAMILIES` and `SPECIALIZED_FAMILIES` in
`src/lazaret_ml/formats/architecture.py` hold the full lists. A model type
in none of the lists, such as a future Kimi or MiniMax release, gets the
inapplicable result above. The exception is a config whose `architectures`
class names a registered family without its model type, which requires review.
Neither result is evidence that the weights are safe.

### Pickle detonation

With `scan.detonate_pickles: true`, Lazaret attempts bounded loads of recognized
raw pickle streams and `.pkl` members in ZIP files. It uses one container per
file in a remote sandbox with no network and read-only files. ZIPs with
more than eight pickle members fail the check. Raw streams are marked
unfinished if bytes remain after eight consecutive loads. Legacy files
may end in raw tensor bytes.

The unpickler resolves standard-library globals and stubs third-party globals
such as PyTorch's tensor classes. An in-process audit hook and the external
gVisor monitor report observed behavior. This check covers the loads exercised
in that environment. The time limit applies per ZIP member or raw file.

| `detonation` | |
| --- | --- |
| Fails on | suspicious behavior seen by either monitor, archives over the member limit, or a worker that never reported back |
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

With a profile selected, `tensor-anomalies` checks the decoded weights in
batches of up to 262,144 values. For NVFP4 it reads each E2M1 pair low
nibble first and multiplies by the block scale and matrix scale. For FP8
it multiplies each E4M3FN value by the matrix scale. A NaN or overflow
during float32 decoding fails the scan. Matrix size, peaks, repeated
weights and layer RMS comparisons use the decoded values. Identical
packed bytes with different scales can represent different weights.

Each linear weight counts once in its own shard. F32 scalars also count
as checked. The worker validates and uses E4M3 block scales but counts
them as skipped for standalone anomaly checks.

Without a profile, the worker still recognizes quantized weights by name,
dtype and shape and runs the same value checks on them:

- NVFP4: a U8 `weight` with an E4M3 `weight_scale` and an F32 `weight_scale_2` or
  `global_scale`, or the compressed-tensors names `weight_packed`,
  `weight_scale` and `weight_global_scale`.
- FP8: an `F8_E4M3` `weight` with one F32 `weight_scale`.
- Any other `F8_E4M3` or `F8_E5M2` tensor is decoded without a scale.

Packed data under a zero scale and scales that do not fit their weight fail
the scan. A scale tensor with at most two distinct values, a very large scale
product, and a full precision copy left beside a quantized weight are warnings.
The limits come from three public NVFP4 checkpoints: in 72 sampled matrices no
block scale was zero and each matrix had at least 31 distinct ones. Data hidden
in scales that use more values is not detected. Other U8 tensors, which many
quantizers use, are skipped as before. A profile is stricter: it also requires
every weight to follow the selected layout, and it refuses zero block scales.

These checks cover the named linear layouts in
[vLLM's ModelOpt implementation](https://github.com/vllm-project/vllm/blob/main/vllm/model_executor/layers/quantization/modelopt.py).
They do not validate fused experts, block FP8, runtime kernels or predictions.
Full-precision layers can coexist with the selected layout.

## ONNX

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

ModelAudit cannot finish two kinds of real ONNX model, and these gaps are a warning that
needs sign-off instead of a failure: a model over its 512 MiB whole-file read limit (its
byte and string detectors do not run), and a model the onnx checker refuses because it uses
ops only onnxruntime defines, when Lazaret's parser found such ops in it. ModelAudit also never
runs the onnx checker on a model with external data. That is only a note, since it happens on
every such model: Lazaret's parser has checked its ops and tensors, and the rebuilt model is
loaded in onnxruntime. Any other
incomplete ModelAudit scan of a kept model fails.

The weight diff compares each kept ONNX graph separately against the pinned base's
safetensors. It matches top-level F16, BF16, F32 and F64 initializers by name
and shape, including typed fields and external data. It does not guess how an
exporter renamed, fused or transposed weights. Missing matches, unsupported
tensors, nested graph weights and tensor attributes are notes unless
`weight_diff.warnings` is on.
The comparison describes the weights only. Graph and load checks still run
during rebuild.

## Remote code and kernels

Resolve treats `.py` files as remote code, a warning that needs sign-off. So is `auto_map`,
`custom_pipelines` or a custom sentence-transformers module in any config file
(`*config.json`, `modules.json`). These are read from the files themselves, because the Hub
API's summary leaves keys out. A class reference into another repo (`org/repo--module.Class`)
fails the run: transformers loads that code from the other repo's default branch, so it is
never pinned or scanned. A `.py` file `auto_map` does not name is said to be one
transformers does not import on its own: a helper the model code imports, or a plugin
for a serving engine such as a vLLM tool call parser. It is reviewed all the same.
Resolve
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

Set `review_model` to `<provider>/<model>`. See the [sample configuration](../lazaret.example.yaml)
and [provider options](../src/lazaret_ml/review.py). The provider in the example
uses `pip install "lazaret-ml[review]"` and can retry a declined review on a
fallback model. The Chat Completions providers use the base install: `openai`, and
`digitalocean` for DigitalOcean serverless inference with a model access key (for
example `digitalocean/openai-gpt-oss-120b`).

All ask for a JSON verdict that must match a fixed schema. `REVIEW_MODEL_API_KEY` holds
the key for whichever provider is set.

The code of a private or gated model is not sent to the review model unless
`review_private_source: true`. Without it nothing leaves this machine for the review,
and the check is a warning that a person has to read the code. Set it only when the
provider's terms allow that model's source to be sent.
