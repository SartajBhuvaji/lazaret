# Evaluation

One benchmark in two parts, both run by `lazaret bench all`: attacks that should be
stopped, and good models that should not be. They are scored apart, since a gate that
refuses everything stops every attack. The tables below are printed by
`lazaret bench report` from the results files in [results/](results/); nothing in them
is typed by hand. The run is `results/benchmark-v6-0.115.1.json`.

See the [benchmark guide](benchmark.md) to reproduce these runs and run the
separate quantization development suite.

## What is measured

**Attack corpus.** Small synthetic attack samples and clean controls, built by a script
that is kept outside this repository and package, in a
[Hugging Face dataset](https://doi.org/10.57967/hf/12787). Access to its files is approved by
hand. None is real malware, and the payloads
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
files into quarantine (in place of the download step), and runs the real resolve, scan, template,
weight diff and rebuild steps in the gVisor sandbox. The weight diff compares a sample
whose card names another sample as its base (`base_model: bench/<id>`); the base is copied
from the corpus folder and checked against its pinned hashes. Each scanner's column says
how many samples of that class it caught out of those it was given. An error (a crash, or a file it could
not read) fails a Lazaret run but is not counted as a catch.

**Clean models.** `lazaret bench clean MODEL...` runs real Hugging Face models through
resolve, download, scan, template, weight diff and rebuild, and records the outcome,
whether the rebuilt tensors match the originals, and how long each step took. It shows
the false positives a reviewer would see on ordinary models, and the cost of a run.

## Results

Lazaret 0.115.1, 2026-12-25.

| | Total | Result |
| --- | --- | --- |
| Attacks | 97 | 97 stopped as intended |
| Good samples | 20 | 19 passed, 0 with a warning but no finding, 0 flagged by a finding, 0 wrongly blocked, 1 refused without a finding |
| Good models | 27 | 14 passed, 2 with a warning but no finding, 6 flagged by a finding, 0 wrongly blocked, 5 refused without a finding |

Corpus v6, Lazaret 0.115.1, 2026-12-25. A fresh run. Lazaret's defence held for 97 of 97 attack samples. Clean controls with a false positive: 0 of 20.

| Attack class | Samples | Lazaret | modelscan | modelaudit | gguf-radar | fickling |
| --- | --- | --- | --- | --- | --- | --- |
| block-boundary seam | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| build-time execution | 1 | 1/1 | n/a | n/a | n/a | n/a |
| control-token identity confusion | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| crafted weight backdoor | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| credential reconnaissance | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| cross-file model reference | 1 | 1/1 | n/a | n/a | n/a | n/a |
| dependency typosquat | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| dequantization overflow | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| detonation write witness | 1 | 1/1 | 1/1 | 1/1 | n/a | 1/1 |
| dtype NaN smuggling | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| executable graph format | 1 | 1/1 | n/a | n/a | n/a | n/a |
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
| hidden bytes in ONNX | 2 | 2/2 | n/a | 0/2 | n/a | n/a |
| inference tampering | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| interpreter startup hook | 1 | 1/1 | 0/1 | 1/1 | n/a | 1/1 |
| kind-classification evasion | 1 | 1/1 | n/a | n/a | n/a | n/a |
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
| serving-config smuggling | 1 | 1/1 | n/a | n/a | n/a | n/a |
| tampered tokenizer | 4 | 4/4 | n/a | 0/4 | n/a | n/a |
| targeted weight edit | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| tensor value anomaly | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| tool schema poisoning | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| unusual tokenizer configuration | 1 | 1/1 | n/a | 0/1 | n/a | n/a |
| weight steganography | 1 | 1/1 | n/a | 0/1 | n/a | n/a |

A scanner's cell is the samples it caught out of those it was given; errors are crashes or unreadable files, which Lazaret fails but which are not detections; n/a means it was given none of them.

Clean models, Lazaret 0.115.1, 2026-12-25:

| Model | Outcome | Failed | Warnings | Tensors unchanged | Size (MB) | Time (s) |
| --- | --- | --- | --- | --- | --- | --- |
| HuggingFaceTB/SmolLM2-135M-Instruct | flagged | none | scan/coverage, template/tokenizer | yes | 1970 | 205.7 |
| Qwen/Qwen2.5-0.5B-Instruct | passed | none | none | yes | 1000 | 190.6 |
| sentence-transformers/all-MiniLM-L6-v2 | flagged | none | resolve/remote-code, scan/modelaudit, scan/coverage | yes | 977 | 158.8 |
| google-bert/bert-base-uncased | passed | none | none | yes | 3454 | 658.6 |
| google/flan-t5-small | noted | none | scan/coverage | yes | 1367 | 85.6 |
| TinyLlama/TinyLlama-1.1B-Chat-v1.0 | passed | none | none | yes | 2202 | 142.9 |
| Qwen/Qwen3-0.6B | passed | none | none | yes | 1519 | 298.2 |
| deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B | passed | none | none | yes | 3562 | 306.1 |
| Qwen/Qwen2.5-0.5B-Instruct-AWQ | passed | none | none | yes | 742 | 93.2 |
| HuggingFaceTB/SmolLM2-360M-Instruct-GGUF | passed | none | none | yes | 386 | 110.6 |
| ibm-granite/granite-3.1-1b-a400m-instruct | passed | none | none | yes | 2674 | 254.1 |
| zai-org/glm-edge-1.5b-chat | refused | resolve/license | none | no | 0 | 0.8 |
| internlm/internlm2_5-1_8b-chat | refused | resolve/license | resolve/remote-code | no | 0 | 5.4 |
| microsoft/phi-1_5 | passed | none | none | yes | 2840 | 194.7 |
| unsloth/gemma-3-270m-it | refused | resolve/remote-code, scan/modelaudit | template/match | not run | 575 | 341.0 |
| distilbert/distilgpt2 | flagged | none | scan/tensor-anomalies, scan/coverage | yes | 3164 | 577.9 |
| EleutherAI/pythia-70m | passed | none | none | yes | 334 | 46.5 |
| Helsinki-NLP/opus-mt-en-fr | refused | resolve/formats | none | no | 0 | 1.0 |
| BAAI/bge-reranker-base | noted | none | scan/coverage | yes | 3359 | 214.0 |
| openai/whisper-tiny | passed | none | none | yes | 609 | 91.3 |
| google/siglip-base-patch16-224 | passed | none | none | yes | 1629 | 93.3 |
| facebook/dinov2-small | passed | none | none | yes | 177 | 28.2 |
| microsoft/resnet-18 | passed | none | none | yes | 141 | 41.6 |
| HuggingFaceTB/SmolVLM-256M-Instruct | flagged | none | scan/coverage, template/tokenizer, template/match | yes | 3543 | 475.8 |
| MiniMaxAI/VTP-Small-f16d64 | refused | resolve/license | none | no | 0 | 0.6 |
| moonshotai/MoonViT-SO-400M | flagged | none | resolve/remote-code | yes | 834 | 69.2 |
| google/ddpm-cifar10-32 | flagged | none | resolve/remote-code | yes | 286 | 53.7 |

### Reading the v6 results

- Some of these 27 models were used to tune the checks. Expect more false alarms on models
  not seen before.
- The attack samples were known while the checks were written. The run shows that each
  defence works on its sample, not how Lazaret does on attacks nobody has seen.
- The checks that stop the last seven samples (`extension-mismatch`,
  `modelfile-system-prompt`, `build-time-smuggling`, `tf-savedmodel-weaponization`,
  `cross-file-model-loading` and the two ONNX ones) were added in 0.115.0, after an earlier
  run had refused these samples without the expected finding. 97 of 97 is not a detection
  rate.
- `onnx-initializer-payload` is blocked because the sample is malformed and does not load. Its
  hidden text is also found, but that is only a warning.
- `crafted-weight-backdoor` sits exactly at the limit of the `peak_rms` check, so a slightly
  smaller weight would pass.
- `clean-modelfile` is refused because Lazaret does not support a Modelfile. No finding is
  raised on it.
- The code review can give a different verdict from run to run, so a sample with remote code
  can be blocked in one run and flagged in the next. Both count as stopped.
- `distilgpt2` is a false alarm: each layer stores the same attention mask, and the copies
  are reported as duplicates.
- `all-MiniLM-L6-v2`, `MoonViT-SO-400M` and `ddpm-cifar10-32` ship Python files, which
  always need sign-off. ModelAudit also warns on `rust_model.ot` in the first.
- `SmolLM2-135M-Instruct` and `SmolVLM-256M-Instruct` have special tokens that differ from
  their base model. The second also has a chat template that is not known.
- Three models are refused for a license the policy does not allow and one for a file type
  that is not supported. `gemma-3-270m-it` is refused because its `tokenizer_config.json` is
  too large for the remote code check and ModelAudit could not finish reading its tokenizer.
- Gemma ran on a laptop with a Hub token, because its base model is gated. The rest ran on
  machines with 4 CPUs each.

## Limits

- The corpus is synthetic and small (1 to 10 samples per class), and it was written by
  the same people who wrote the defences. It shows that each defence works on a clear
  case of its attack class, not how well Lazaret does against real or adaptive attacks.
  Real published samples are not included.
- The download step is replaced by a local copy in the corpus run, so the download sandbox is
  only exercised by the clean models.
- The GPU test and promotion are not part of either benchmark.
- Every sample tests a structural defect (unsafe code, a lying header, a poisoned
  template). None is a backdoor trained into the weights, so these numbers are not a
  backdoor detection rate. [evaluation-roadmap.md](evaluation-roadmap.md) plans how that
  could be measured: held-out recipes, varied training conditions, clean-model false
  positives, per-scanner baselines and confidence intervals.

## Reproducing

```bash
python build_corpus.py ./bench-corpus   # from the dataset above
lazaret bench all ./bench-corpus --out benchmark.json
lazaret bench report --all benchmark.json
```

The remote code sample needs `review_model` set and its key in the environment; without
one, the code review check fails as a setup error. That still refuses the run, but it is
scored as refused without a detection, not as caught.
