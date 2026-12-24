# Evaluation

One benchmark in two parts, both run by `lazaret bench all`: attacks that should be
stopped, and good models that should not be. They are scored apart, since a gate that
refuses everything stops every attack. The tables below are printed by
`lazaret bench report` from the results files in [results/](results/); nothing in them
is typed by hand. The latest run is in `results/`; the first run, before four fixes for
false positives, is in `results/v0.27.0/`.

A larger fourth-version attack corpus (96 attack samples and 20 clean controls) was run
separately at 0.109.0; its raw results are in
[results/attack-corpus-v4.json](results/attack-corpus-v4.json). Lazaret held 72 of the 96
with no false positives on the controls. That run is kept as a record and is not rescored
into the tables below, which still cover the smaller reference corpus above.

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
files into quarantine (in place of step 2), and runs the real resolve, scan, template
and rebuild steps in the gVisor sandbox. Each scanner's column says how many samples of
that class it caught out of those it was given. An error (a crash, or a file it could
not read) fails a Lazaret run but is not counted as a catch.

**Clean models.** `lazaret bench clean MODEL...` runs real Hugging Face models through
resolve, download, scan, template, weight diff and rebuild, and records the outcome,
whether the rebuilt tensors match the originals, and how long each step took. It shows
the false positives a reviewer would see on ordinary models, and the cost of a run.

## Results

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

## Reading the results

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

- The corpus is synthetic and small (1 to 5 samples per class), and it was written by
  the same people who wrote the defences. It shows that each defence works on a clear
  case of its attack class, not how well Lazaret does against real or adaptive attacks.
  Real published samples are not included.
- Step 2 is replaced by a local copy in the corpus run, so the download sandbox is
  only exercised by the clean models.
- The GPU test (step 6) and promotion are not part of either benchmark.
- Timings are from one laptop run (WSL2, gVisor) and include the time to pull models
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
