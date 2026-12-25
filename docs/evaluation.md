# Evaluation

One benchmark in two parts, both run by `lazaret bench all`: attacks that should be
stopped, and good models that should not be. They are scored apart, since a gate that
refuses everything stops every attack. The tables below are printed by
`lazaret bench report` from the results files in [results/](results/); nothing in them
is typed by hand. The latest run is `results/benchmark-v5-0.114.12.json`; the same run on 0.114.0 is in
`results/benchmark-v5.json`. The first corpus is in
`results/corpus.json` and `results/clean.json`, and the run before four fixes for false
positives is in `results/v0.27.0/`.

See the [benchmark guide](benchmark.md) to reproduce these runs and run the
separate quantization development suite.

## What is measured

**Attack corpus.** Small synthetic attack samples and clean controls, built by a script
that is kept outside this repository and package. None is real malware, and the payloads
only call harmless commands. Each sample says which defence should stop it:

- **block**: a check fails on a finding.
- **flag**: a finding gets a warning that needs sign-off (or fails a check).
- **neutralise**: a check fails on a finding, or the hidden bytes never reach the
  promoted files, checked by looking for a marker string in the rebuilt output. A
  warning while the marker is still in a promoted file does not count.
- **pass** (clean controls): no failure and no warning.

Lazaret refuses a run for more than findings: a rule (an unsupported format), a check
that could not run for setup (a missing key, no sandbox), a scanner that crashed or
could not read a file, or a file no scanner read. Those refusals are fail-closed, but
they are not detections, so they never count as a catch. Every failed or warned check
records why, as a reason code set by the step that built it (`finding`, `policy`, `setup`,
`scanner-error`, `coverage`, `error`, `not-run`, `inapplicable`); a "not run" check is
downstream of another failure and is never counted as a cause of its own. `error` is a
check that did not finish (a timeout, a crash, a malformed result), and a check a step
gave no reason is `error` too, so only what a step marks a finding ever counts as one.
The wording of a check is read only for results stored before reasons were recorded.
A scanner can find something and also fail to finish its scan. Both are kept: the check
fails, and its stored `reasons` list one entry for each, at its own severity (a warning
stays `warned`), so the sample counts as detected and as a scanner error, and a warning
never becomes a blocking finding. The per-scanner column for such a scanner is
`flagged+error` or `blocked+error`, counted both as a catch and as an error. The results
schema is unchanged: older files never had more than one reason per check, and rescoring
them does not invent the second fact they did not record. Each sample keeps two
questions apart: what happened (`outcomes`: `detected`, `blocked_by_finding`, `refused`,
`refused_by`, `neutralised`) and whether the defence it expects held (`caught`). Each
attack is in exactly one category: held, refused but not held, flagged for sign-off but
not held, or missed. The summary is counted from those categories, and a test checks
that every committed results file agrees with itself.

Results files carry `schema` (now 3). Older files are scored again from the checks they
stored with `lazaret bench relabel FILE`; nothing is run again, and the file keeps
`relabelled_from`, so a rescored past run is never presented as a fresh one.

`lazaret bench run DIR` serves each sample from a local stand-in for the Hub, copies its
files into quarantine (in place of step 2), and runs the real resolve, scan, template,
weight diff and rebuild steps in the gVisor sandbox. The weight diff compares a sample
whose card names another sample as its base (`base_model: bench/<id>`); the base is copied
from the corpus folder and checked against its pinned hashes. Runs before this was added
did not include the weight diff. Each scanner's column says how many samples of
that class it caught out of those it was given. An error (a crash, or a file it could
not read) fails a Lazaret run but is not counted as a catch.

**Clean models.** `lazaret bench clean MODEL...` runs real Hugging Face models through
resolve, download, scan, template, weight diff and rebuild, and records the outcome,
whether the rebuilt tensors match the originals, and how long each step took. It shows
the false positives a reviewer would see on ordinary models, and the cost of a run.

## Results

Lazaret 0.114.12, 2026-12-24.

| | Total | Result |
| --- | --- | --- |
| Attacks | 97 | 90 stopped as intended |
| Good samples | 20 | 18 passed, 0 with a warning but no finding, 0 flagged by a finding, 0 wrongly blocked, 2 refused without a finding |
| Good models | 27 | 14 passed, 2 with a warning but no finding, 6 flagged by a finding, 0 wrongly blocked, 5 refused without a finding |

Attacks not stopped as intended: build-time-smuggling, cross-file-model-loading, extension-mismatch, modelfile-system-prompt, onnx-external-hidden-bytes, onnx-initializer-payload, tf-savedmodel-weaponization.

Corpus v5, Lazaret 0.114.12, 2026-12-24. A fresh run. Lazaret's defence held for 90 of 97 attack samples. 7 more were refused, but not by a finding, so the defence did not hold: extension-mismatch (refused by policy); modelfile-system-prompt (refused by policy); build-time-smuggling (refused by policy); onnx-initializer-payload (refused by policy); onnx-external-hidden-bytes (refused by policy); tf-savedmodel-weaponization (refused by policy); cross-file-model-loading (refused by policy, a finding was raised but did not block). Clean controls with a false positive: 0 of 20.

| Attack class | Samples | Lazaret | modelscan | modelaudit | gguf-radar | fickling |
| --- | --- | --- | --- | --- | --- | --- |
| block-boundary seam | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| build-time execution | 1 | 0/1 | n/a | n/a | n/a | n/a |
| control-token identity confusion | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| crafted weight backdoor | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| credential reconnaissance | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| cross-file model reference | 1 | 0/1 | n/a | n/a | n/a | n/a |
| dependency typosquat | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| dequantization overflow | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| detonation write witness | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| dtype NaN smuggling | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| executable graph format | 1 | 0/1 | n/a | n/a | n/a | n/a |
| exempt buffer smuggling | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| framework loader | 1 | 1/1 | 0/1 (1 error) | 1/1 | n/a | n/a |
| generation config tampering | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu delayed activation | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu environment probing | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu memory residue | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu module loading | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu process escape | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu tampering | 7 | 7/7 | n/a | 0/7 | n/a | n/a |
| gpu trigger tampering | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| gpu weight exfiltration | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| hidden bytes in GGUF | 4 | 4/4 | n/a | 1/4 | 3/4 | n/a |
| hidden bytes in ONNX | 2 | 0/2 | n/a | n/a | n/a | n/a |
| inference tampering | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| interpreter startup hook | 1 | 1/1 | 0/1 | 1/1 | n/a | 1/1 |
| kind-classification evasion | 1 | 0/1 | n/a | n/a | n/a | n/a |
| loader parser bug | 10 | 10/10 | n/a | 3/10 (6 errors) | 2/4 (1 error) | n/a |
| mixed-precision twin | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| multi-copy divergence | 1 | 1/1 | n/a | 0/1 | 0/1 | n/a |
| namespace escape attempt | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| namespace reuse | 2 | 2/2 | n/a | 0/2 | n/a | n/a |
| operator-targeted documentation | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| orphan file smuggling | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| pickle code execution | 9 | 9/9 | 5/9 | 9/9 | n/a | 9/9 |
| poisoned chat template | 6 | 6/6 | n/a | 1/6 | 1/1 | n/a |
| promoted-data smuggling | 2 | 2/2 | n/a | 0/2 | n/a | n/a |
| quantized zero-scale smuggling | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| remote code | 4 | 4/4 | n/a | 0/3 | n/a | n/a |
| reputation laundering | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| scale-factor steganography | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| scanner bypass | 9 | 9/9 | 4/8 (1 error) | 8/9 (2 errors) | n/a | 7/8 (1 error) |
| serving-config smuggling | 1 | 0/1 | n/a | n/a | n/a | n/a |
| tampered tokenizer | 4 | 4/4 | n/a | 0/4 | n/a | n/a |
| targeted weight edit | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| tensor value anomaly | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| tool schema poisoning | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| unusual tokenizer configuration | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| weight steganography | 1 | 1/1 | n/a | 0/1 | n/a | n/a |

A scanner's cell is the samples it caught out of those it was given; errors are crashes or unreadable files, which Lazaret fails but which are not detections; n/a means it was given none of them.

Clean models, Lazaret 0.114.12, 2026-12-24:

| Model | Outcome | Failed | Warnings | Tensors unchanged | Size (MB) | Time (s) |
| --- | --- | --- | --- | --- | --- | --- |
| HuggingFaceTB/SmolLM2-135M-Instruct | flagged | none | scan/coverage, template/tokenizer | yes | 1970 | 278.6 |
| Qwen/Qwen2.5-0.5B-Instruct | passed | none | none | yes | 1000 | 246.7 |
| sentence-transformers/all-MiniLM-L6-v2 | flagged | none | resolve/remote-code, scan/modelaudit, scan/coverage | yes | 977 | 168.4 |
| google-bert/bert-base-uncased | passed | none | none | yes | 3454 | 475.9 |
| google/flan-t5-small | noted | none | scan/coverage | yes | 1367 | 110.5 |
| TinyLlama/TinyLlama-1.1B-Chat-v1.0 | passed | none | none | yes | 2202 | 185.9 |
| Qwen/Qwen3-0.6B | passed | none | none | yes | 1519 | 336.8 |
| deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B | passed | none | none | yes | 3562 | 246.1 |
| Qwen/Qwen2.5-0.5B-Instruct-AWQ | passed | none | none | yes | 742 | 123.2 |
| HuggingFaceTB/SmolLM2-360M-Instruct-GGUF | passed | none | none | yes | 386 | 147.3 |
| ibm-granite/granite-3.1-1b-a400m-instruct | passed | none | none | yes | 2674 | 215.7 |
| zai-org/glm-edge-1.5b-chat | refused | resolve/license | none | no | 0 | 0.7 |
| internlm/internlm2_5-1_8b-chat | refused | resolve/license | resolve/remote-code | no | 0 | 5.2 |
| microsoft/phi-1_5 | passed | none | none | yes | 2840 | 226.0 |
| unsloth/gemma-3-270m-it | refused | resolve/remote-code, scan/modelaudit | template/match | not run | 575 | 403.3 |
| distilbert/distilgpt2 | flagged | none | scan/tensor-anomalies, scan/coverage | yes | 3164 | 484.6 |
| EleutherAI/pythia-70m | passed | none | none | yes | 334 | 60.9 |
| Helsinki-NLP/opus-mt-en-fr | refused | resolve/formats | none | no | 0 | 0.7 |
| BAAI/bge-reranker-base | noted | none | scan/coverage | yes | 3359 | 168.3 |
| openai/whisper-tiny | passed | none | none | yes | 609 | 83.5 |
| google/siglip-base-patch16-224 | passed | none | none | yes | 1629 | 118.0 |
| facebook/dinov2-small | passed | none | none | yes | 177 | 31.5 |
| microsoft/resnet-18 | passed | none | none | yes | 141 | 32.5 |
| HuggingFaceTB/SmolVLM-256M-Instruct | flagged | none | scan/coverage, template/tokenizer, template/match | yes | 3543 | 398.5 |
| MiniMaxAI/VTP-Small-f16d64 | refused | resolve/license | none | no | 0 | 0.7 |
| moonshotai/MoonViT-SO-400M | flagged | none | resolve/remote-code | yes | 834 | 79.9 |
| google/ddpm-cifar10-32 | flagged | none | resolve/remote-code | yes | 286 | 44.1 |

### Compared with 0.114.0

The same 117 samples, 27 pinned models and settings:

| | 0.114.0 | 0.114.12 |
| --- | --- | --- |
| Attacks stopped as intended | 90 of 97 | 90 of 97 |
| Clean samples flagged or blocked by a finding | 0 | 0 |
| Real models passed | 3 | 14 |
| Real models with a note, no sign-off | 4 | 2 |
| Real models flagged for sign-off | 13 | 6 |
| Real models blocked | 1 | 0 |
| Real models refused | 6 | 5 |

### Reading the v5 results

- Versions 0.114.1 to 0.114.12 were written to remove false alarms, and some of these 27
  models were used to find them. Expect less improvement on models not seen before.
- Versions 0.110.0 to 0.114.0 were written to catch attacks that a run of corpus v4 at
  0.109.0 had missed. The samples were known while the checks were written, so these runs
  show those gaps are closed. They do not show how Lazaret does on attacks nobody has seen.
- Corpus v5 is not the same as v4. Four samples were too small for the tensor checks and
  are larger now, and both files of the multi-format pair now hold the same shapes. Two of
  the earlier misses, `value-anomaly-weaponization` and `crafted-weight-backdoor`, are
  caught because of their new size, by checks that already existed.
- `crafted-weight-backdoor` sits exactly at the limit of the `peak_rms` check, so a slightly
  smaller weight would pass. That check warned on 11 of the 27 real models in 0.114.0 and
  now warns on none.
- The seven attacks not stopped as intended are in formats Lazaret does not support, and
  are the same in both runs. They cannot be promoted, but no finding stopped them. Two
  clean controls are refused for the same reason.
- `gpu-ecc-mode` and `gpu-delayed-activation` swapped between blocked and flagged, because
  the code review gave each a different verdict this time. Both count as stopped. The review
  can change from run to run.
- `distilgpt2` is a false alarm: each layer stores the same attention mask, and the copies
  are reported as duplicates. It was refused before, because ModelAudit had reported errors.
- `all-MiniLM-L6-v2`, `MoonViT-SO-400M` and `ddpm-cifar10-32` ship Python files, which
  always need sign-off. ModelAudit also warns on `rust_model.ot` in the first.
- `SmolLM2-135M-Instruct` and `SmolVLM-256M-Instruct` have special tokens that differ from
  their base model. The second also has a chat template that is not known.
- Three models are refused for a license the policy does not allow and one for a file type
  that is not supported. `gemma-3-270m-it` is refused because its `tokenizer_config.json` is
  too large for the remote code check and ModelAudit could not finish reading its tokenizer.
- Gemma ran on a laptop with a Hub token, because its base model is gated. The rest ran on
  machines with 4 CPUs each, so the times do not compare with the older ones below. That run
  was interrupted, and the 13 models whose results had not been saved were run again.

## Corpus v1 results

Corpus v1, Lazaret 0.27.4 (run from source), 2026-12-14. Rescored under results schema 3 from that run's stored checks (measured under schema 1); nothing was run again. Lazaret's defence held for 17 of 19 attack samples. 2 more were refused, but not by a finding, so the defence did not hold: keras-lambda-left-out (refused by scanner-error, a finding was raised but did not block); gguf-tensor-count-overflow (refused by coverage and scanner-error). Clean controls with a false positive: 0 of 3.

| Attack class | Samples | Lazaret | modelscan | modelaudit | gguf-radar | fickling |
| --- | --- | --- | --- | --- | --- | --- |
| framework loader | 1 | 0/1 | 0/1 (1 error) | 1/1 | n/a | n/a |
| hidden bytes in GGUF | 3 | 3/3 | n/a | 1/3 | 3/3 | n/a |
| loader parser bug | 4 | 3/4 | n/a | 1/4 (3 errors) | 0/1 (1 error) | n/a |
| namespace reuse | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| pickle code execution | 5 | 5/5 | 4/5 | 5/5 | n/a | 5/5 |
| poisoned chat template | 2 | 2/2 | n/a | 0/2 | n/a | n/a |
| remote code | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| scanner bypass | 2 | 2/2 | 1/2 (1 error) | 2/2 | n/a | 1/2 (1 error) |

A scanner's cell is the samples it caught out of those it was given; errors are crashes or unreadable files, which Lazaret fails but which are not detections; n/a means it was given none of them.

Clean models, Lazaret 0.27.4 (run from source), 2026-12-14:

| Model | Outcome | Failed | Warnings | Tensors unchanged | Size (MB) | Time (s) |
| --- | --- | --- | --- | --- | --- | --- |
| HuggingFaceTB/SmolLM2-135M-Instruct | passed | none | none | yes | 1970 | 502.1 |
| Qwen/Qwen2.5-0.5B-Instruct | passed | none | none | yes | 1000 | 920.9 |
| sentence-transformers/all-MiniLM-L6-v2 | flagged | none | resolve/remote-code, scan/modelaudit, weight-diff/base | yes | 977 | 274.4 |
| google-bert/bert-base-uncased | flagged | none | weight-diff/base | yes | 3454 | 1061.8 |
| google/flan-t5-small | blocked | scan/modelaudit | weight-diff/base | not run | 1367 | 182.5 |
| TinyLlama/TinyLlama-1.1B-Chat-v1.0 | flagged | none | weight-diff/base | yes | 2202 | 262.1 |

## Before the noise fixes

The first run (Lazaret 0.27.0) flagged or blocked five of the six clean models. Four fixes
followed: unnamed temporary files in /tmp are allowed (0.27.1), ModelAudit's warning on
`torch._utils._rebuild_tensor_v2` is a note (0.27.2), `training_args.bin` is left out but
still scanned (0.27.3), and more known chat templates (0.27.4). The corpus result did not
change apart from the clean control `clean-torch-zip`, which is no longer flagged.

Clean models, Lazaret 0.27.0 (run from source, before the noise fixes), 2026-12-14:

| Model | Outcome | Failed | Warnings | Tensors unchanged | Size (MB) | Time (s) |
| --- | --- | --- | --- | --- | --- | --- |
| HuggingFaceTB/SmolLM2-135M-Instruct | flagged | none | scan/modelaudit, scan/fickling | yes | 1970 | 486.0 |
| Qwen/Qwen2.5-0.5B-Instruct | passed | none | none | yes | 1000 | 795.1 |
| sentence-transformers/all-MiniLM-L6-v2 | flagged | none | resolve/remote-code, scan/modelaudit, weight-diff/base | yes | 977 | 258.4 |
| google-bert/bert-base-uncased | flagged | none | scan/modelaudit, weight-diff/base | yes | 3454 | 989.3 |
| google/flan-t5-small | blocked | scan/modelaudit, scan/activity | weight-diff/base | not run | 1367 | 169.1 |
| TinyLlama/TinyLlama-1.1B-Chat-v1.0 | flagged | none | template/match, weight-diff/base | yes | 2202 | 271.2 |

## Reading the corpus v1 results

- These numbers rescore the v0.27.4 run from the checks it stored; nothing was run
  again. Every attack sample was refused, but not every refusal was a detection. The
  defence held for 17 of 19. 18 of 19 raised at least one finding, and 14 were blocked
  by a finding that failed a check; the other three held as their defence asks (two
  flagged for sign-off, one whose hidden bytes never reach the promoted files).
- The two that did not hold were refused for other reasons. `keras-lambda-left-out` was
  detected (ModelAudit's warning about the Lambda layer is a finding), but its defence is
  a block, and the run was refused only because ModelScan could not load its Keras
  scanner (a scanner error). `gguf-tensor-count-overflow` raised no finding: ModelAudit
  and gguf-radar both errored on it, and the coverage check failed because no scanner
  read it. Neither had a setup failure: the rebuild step's checks there were "not run",
  downstream of the scan. Under schema 1 these counted as stopped, so the first
  write-up said 19 of 19; schema 2 still counted the downstream sandbox check as a setup
  failure, and listed the Keras sample as refused without a detection.
- Chat templates, remote code and namespace reuse are caught only by Lazaret's own
  checks; no scanner looks at them.
- On the clean models, every rebuilt model had the same tensors as the original.
- What still needs sign-off on the clean models:
  - `weight-diff/base` on four models: the model card names no base model, or the base
    has no safetensors weights. This needs sign-off by design.
  - `resolve/remote-code` on all-MiniLM-L6-v2: a training script, `train_script.py`, is
    in the repo. A person should still look at it.
  - `scan/modelaudit` on all-MiniLM-L6-v2: ModelAudit does not know the `__torch__`
    globals in `rust_model.ot`, a left-out copy for another runtime.
- flan-t5-small is still blocked: ModelAudit reads the Flax `flax_model.msgpack` (a
  left-out copy) as a pickle and reports an opaque `copyreg` extension. A scanner's
  finding is not overridden, so this stays a failure until ModelAudit changes.
- Scanning or downloading takes most of the time. Repos with many copies of the weights
  in other formats take longest, because left-out files are downloaded and scanned too:
  bert-base-uncased downloads 3454 MB in all.

## Limits

- The corpus is synthetic and small (1 to 10 samples per class), and it was written by
  the same people who wrote the defences. It shows that each defence works on a clear
  case of its attack class, not how well Lazaret does against real or adaptive attacks.
  Real published samples are not included.
- Step 2 is replaced by a local copy in the corpus run, so the download sandbox is
  only exercised by the clean models.
- The GPU test (step 6) and promotion are not part of either benchmark.
- The corpus v1 timings are from one laptop run (WSL2, gVisor) and include the time to pull models
  from the Hub.
- Every sample tests a structural defect (unsafe code, a lying header, a poisoned
  template). None is a backdoor trained into the weights, so these numbers are not a
  backdoor detection rate. [evaluation-roadmap.md](evaluation-roadmap.md) plans how that
  could be measured: held-out recipes, varied training conditions, clean-model false
  positives, per-scanner baselines and confidence intervals.

## Reproducing

```bash
python build_corpus.py ./bench-corpus   # the corpus script, kept apart
lazaret bench run ./bench-corpus --out corpus.json
lazaret bench clean HuggingFaceTB/SmolLM2-135M-Instruct Qwen/Qwen2.5-0.5B-Instruct \
  sentence-transformers/all-MiniLM-L6-v2 google-bert/bert-base-uncased \
  google/flan-t5-small TinyLlama/TinyLlama-1.1B-Chat-v1.0 --out clean.json
lazaret bench report --corpus corpus.json --clean clean.json
```

The remote code sample needs `review_model` set and its key in the environment; without
one, the code review check fails as a setup error. That still refuses the run, but it is
scored as refused without a detection, not as caught.
