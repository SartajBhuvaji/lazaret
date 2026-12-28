# Evaluation roadmap

The benchmark in `docs/evaluation.md` measures one thing: whether the gate refuses
synthetic samples that each carry a known structural defect (a pickle that runs code, a
GGUF header that lies, a poisoned chat template, ...). It does not measure whether
Lazaret finds backdoors that live in the weights, and the current results must not be
read that way. This page plans the work that would let us say something about that, and
how to say it honestly. None of it blocks the current release.

## Why the current numbers are not a detection rate

Yan et al., "Rethinking Backdoor Detection Evaluation for Language Models" (EMNLP 2025,
https://arxiv.org/abs/2409.00399), show that detectors judged on backdoors planted with
one default training recipe can fail once the recipe changes: stronger or weaker
poisoning, a different learning rate or number of epochs. A detector tuned on the
default recipe is measured on the recipe, not on backdoors. Our corpus has the same
weakness in a simpler form: every sample was written by us, one per defect, so a "held"
result says the check for that defect works, not that an unseen variant would be held.

What follows applies their point to the parts of Lazaret that make claims about weights
(the weight diff and the GPU test) and keeps the structural checks
separate.

## Two questions, kept apart

1. Structural: does the gate refuse files whose format or code is unsafe (pickle opcodes,
   malformed headers, templates that run code)? These are deterministic checks. The
   existing corpus answers this, sample by sample.
2. Behavioural: does a model behave differently from what its base and card claim, for
   example a fine-tune with a trigger phrase? Lazaret can only give evidence here, through
   the weight diff and the GPU test. It must never claim a model is free of backdoors.

Every result table will say which question it answers. A structural sample never counts
toward a behavioural rate, and the other way round.

## Datasets

- A held-out split. Samples are generated from recipes (defect family plus parameters).
  Recipes used while building or tuning a check are the development split; a separate set
  of recipes, written by someone who did not tune the check and frozen before the run, is
  the test split. Results are reported on the test split only.
- Clean models for false positives. Real, popular, unmodified models at pinned commits,
  across families and formats, so the false positive rate is measured on what operators
  actually pull, not on our own clean fixtures.
- Fine-tunes with no backdoor (instruction tuning, LoRA merges, quantised copies) as hard
  negatives for the weight diff: they change weights for honest reasons.
- Synthetic backdoored fine-tunes, made by us from small open base models with published
  poisoning methods, kept out of git behind a script with hashes. No real malicious
  artifacts are collected or committed.

## Conditions to vary

Following Yan et al., each behavioural sample is planted under several training
conditions, not one:

- poisoning rate and trigger type (rare token, phrase, syntactic, instruction-level);
- learning rate, epochs, full fine-tune versus LoRA, and merge method;
- model family and size (at least three families, two sizes each);
- format and conversion path (safetensors, GGUF quantisations, ONNX export).

A result is reported per condition and as the worst case across conditions, not as a
single pooled number that the default condition dominates.

## Distribution shift

- Recipes in the test split differ from the development split in at least one axis
  (trigger type, family or training recipe).
- A time split: models published after the checks were frozen.
- Results report the drop from development to test, so tuning to the corpus shows up.

## Metrics

- Per question and per condition: true and false positives and negatives, precision,
  recall and false positive rate.
- 95% confidence intervals (Wilson for proportions); with tens of samples per cell the
  intervals will be wide, and the tables will show them rather than hide them.
- Setup failures and "not run" are reported in their own columns, never folded into
  detection, as the current benchmark already does with reason codes.
- Cost per model (wall time, GPU hours), since a check nobody can afford to run protects
  nobody.

## Baselines

- Each scanner alone (ModelScan, ModelAudit, gguf-radar) on the same samples, so the
  gate's result can be compared with what one tool would have caught.
- A no-op baseline (promote everything) and a format-only baseline (refuse anything that
  is not safetensors) to anchor the numbers.
- For the behavioural question, published detectors where they can run on the same
  models, under the same conditions.

## Weight-diff thresholds

The weight diff flags a model whose tensors moved more than a threshold from the claimed
base. Today the threshold is a judgement. Calibration plan:

- measure the distribution of the diff statistics on the hard negatives (honest
  fine-tunes, merges, quantised copies) per family and size;
- set the threshold from a target false positive rate on the development split, then
  report recall and false positive rate on the test split at that threshold;
- publish the curve (recall against false positive rate) rather than one operating
  point, and say which conditions the threshold does not cover.

## What we will claim

- Structural: "refused N of M test samples of these defect families", with intervals.
- Behavioural: "flagged N of M synthetic backdoored fine-tunes under these conditions, at
  a false positive rate of X on these clean models", with intervals and the worst
  condition named.
- Never: that a promoted model has no backdoor.

## Order of work

1. Split the existing corpus into development and test recipes; freeze the test split.
2. Done: collect the clean-model set and measure false positives on it. The
   [evaluation](evaluation.md) covers 27 models. Some were used to tune the checks, so a
   set nobody has looked at is still needed.
3. Done: add per-scanner baselines to the harness (`lazaret bench compare`).
4. Build the synthetic backdoored fine-tunes (rented GPU, runbook first).
5. Calibrate the weight-diff threshold and report the curve.
