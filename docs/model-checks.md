# Base models, templates and weights

[All guides](README.md)

The [standalone tensor checks](scanning.md#standalone-tensor-checks) also run when no trusted base is available.

## Base models

The template, tokenizer and weight diff checks compare a model with its base model, and
something that matches the base is let through more easily. But the model card's
`base_model` is written by whoever uploaded the model, who could name a "base" of their
own with the same changes. So the resolve step's `base-model` check pins each named base to a
commit and trusts it only if `policy.trusted_base_orgs` lists its owner or
`policy.trusted_bases` lists the repo, judged on the repo the Hub returns, so a redirect
does not count. The later checks read only trusted bases, at the pinned commit. An
untrusted base is listed in the run and the manifest (`lazaret:base_model_pinned`) and
never compared with, so it can only leave a check as strict as having no base at all: a
template is judged on its own, and the weight diff is "not applicable", which is a note.
The same policy decides whether a PEFT adapter's base is compared with.

Some cards name their base only in the README, as distilled models often do. Name it
in the config instead, model repo to base repo: `weight_diff.bases:
{deepseek-ai/DeepSeek-R1-Distill-Qwen-1.5B: Qwen/Qwen2.5-Math-1.5B}`. It replaces the
card's `base_model`, and the base is pinned and checked against the policy the same
way.

## Chat templates

Chat templates can insert instructions into model output. A reported
Hugging Face campaign used this behavior to target downstream agents.
Review unexpected template text and special-token changes before promotion.
[Malspark campaign report](https://malspark.com/blog/malicious-gguf-models-hugging-face/)

Every chat template in the model (`tokenizer_config.json`, `chat_template.jinja`,
`chat_template.json`, `additional_chat_templates/`, GGUF metadata) is checked in the sandbox.
A template passes if it is a trusted base model's template (see Base models above), a
known family's template, or on the approved list in `templates.allowlist`. The known
templates (`src/lazaret_ml/data/known_templates.json`) are built by
`scripts/known-templates.py` from pinned official repos of DeepSeek, Falcon, Gemma,
GLM, Granite, Hermes, Kimi, Llama, MiniMax, Mistral, Nemotron, OLMo, Phi, Qwen, SmolLM, StableLM, Yi and Zephyr models.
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
reach the OS. The pinned GLM-4.5 template matches the GLM family and still fails the
private-name lint on `_args`. The test conversations are rendered in Jinja's sandbox. For a new template, the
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

The `tokenizer` check reads the tokenizer files (`tokenizer.json`,
`tokenizer_config.json`, `special_tokens_map.json`, `added_tokens.json`, `vocab.json`,
`merges.txt`, `vocab.txt`) as data, and compares them with the tokenizer of a trusted
base model, the card's or a PEFT adapter's. Changing a tokenizer changes
what the model reads and writes without touching a weight.

| Fails on | Warns on | Notes |
| --- | --- | --- |
| a token the base also has, under a different id | a `Replace` rule that does more than swap or collapse whitespace and is not in the base; invisible characters in an added or special token; one id given to two tokens; a special token in no vocabulary; base tokens that are gone; merges or tokenizer settings that differ from the base; a `tokenizer.model` that differs from the base's; unusual special token text or special tokens that differ from the base | ordinary added tokens; an end or padding token moved to a token the base already has under the same id, as chat fine-tunes do; a different `additional_special_tokens` list, if the tokens that differ are added tokens of both under the same ids; SigLIP's own rule that removes punctuation, for `siglip` models |

Two ways to write the same tokenizer are not a difference: merge rules as strings or as
pairs, and `byte_fallback` or `ignore_merges` left out or set to `false`.

The template comparison only omits declared special tokens of up to 64
printable characters without whitespace. Longer strings and phrases stay
visible to the output comparison. GGUF vocabulary comparison also flags
unusual appended tokens relative to the reference vocabulary.
Template matching checks the template itself. The tokenizer check records
changes to special-token variables and shows unusual values in the review.
Those warnings require sign-off even when the template matches a trusted base.

ChatGLM3 and the original GLM-4-9B-Chat ship a SentencePiece `tokenizer.model`.
Kimi-K2-Instruct ships `tiktoken.model`. Lazaret compares these files with a
trusted base by SHA-256. If there is no `tokenizer.json` or comparable base
file, the opaque tokenizer requires sign-off. The custom tokenizer loader in
these checkpoints also triggers the resolve step's remote-code warning.
GLM-4-9B-Chat-HF, GLM-4-9B-0414, GLM-4.5 and MiniMax-M1-80k ship
`tokenizer.json`, so the standard tokenizer checks apply.
A base whose files cannot be read (Hub unreachable, a gated base without
`HF_TOKEN`) fails the check.

GGUF files carry their own vocabulary. The `gguf-tokenizer` check reads it in the sandbox
and compares it id by id with the trusted base's tokenizer and with the repo's own
tokenizer files, if there are any. A token under a different id fails. Base tokens missing
from the GGUF are a warning, and so is a GGUF with no trusted base to compare with. Extra
tokens past the base's last id, which llama.cpp adds as padding for some models, are a
note.

## PEFT adapters

A PEFT adapter (LoRA and the like) is loaded on top of a base model that its
`adapter_config.json` names by repo name only, so it would be used with whatever that
name points to on the day it is loaded. The resolve step pins it: the `adapter-base` check reads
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

For a fine-tune, this step compares the weights with the base model its card names, if that
base is trusted. It uses the base's commit pinned by the resolve step, downloads its top-level safetensors into quarantine `base/` with the
same sandboxed download as the model, and compares every tensor the two share in a second
container with quarantine read-only. Then `base/` is deleted.

Fine-tuning changes weights, so by default only the `edits` and `lineage` checks can warn. Everything
else the diff finds is a note: the check passes and its detail starts with `note:`. Set
`weight_diff.warnings: true` to make all of them warnings that need sign-off again. A
diff that cannot run (setup, download, a crash) is a failure either way.

- `edits`: signs of a targeted edit rather than tuning. A matrix whose change lies mostly
  in one direction (30% or more, and over 4 times the median of the same matrix
  elsewhere), or 50% or more even when no comparable layers exist, is a warning: ROME-style model edits plant a fact or a trigger as a rank-one
  change to one layer, while a fine-tune spreads its change over many directions. NaN or
  infinite values are a warning too.
- `lineage`: most tensors must match the base by name and shape, and the matrices must
  stay close to it (median cosine similarity 0.9 or more). A model far from the base it
  names is a warning that needs sign-off.
- `changes`: a matrix whose change is more than 5 times the median of the same matrix in
  the other layers is noted (norms and biases are left out: fine-tunes move some of
  them a lot). So are tensors not in the base or missing from the model, shape changes
  other than a resized vocabulary.
  Buffers computed from the config rather than trained (`inv_freq`, `rotary_emb.*`,
  `masked_bias`) are left out when only one side saves them.
- `inherited`: the scan's peak findings (a value 64 or more times its tensor's RMS)
  that the base already has at the same element, at least 90% of the limit, and the
  model has not raised by more than a quarter. Those become notes. This applies to a
  model close to its base or far from it (heavily retrained), never to one that is
  not derived from it.
- When the diff cannot apply, the step notes "not applicable" and why. That covers: no base model named, several (a merge), a base that is
  missing, unreadable or not trusted by policy, pickle weights, PEFT adapters, pre-quantised
  safetensors weights (GPTQ, AWQ and the like), a base that is itself quantised, and
  bases over `weight_diff.max_base_gb` (80 by default). Leaving `base_model` out of a card
  therefore does not skip the diff quietly.

- `lineage` counts coverage on both sides, by tensor count and by bytes (each side in its
  own dtype): the model's tensors and bytes that were compared, and the base's. Compared
  means float tensors read as finite values, or other tensors whose bytes are equal;
  tensors with another shape, missing on one side, with NaN or infinite values, or of
  another dtype with changed bytes do not count. All four shares must reach the minimum,
  since one embedding can hold most of a model on either side; an empty side counts as
  0%. A pass says the weights are close to the named base. That is evidence of lineage,
  not proof of how the model was trained. Base tensors missing from the model are listed
  in `changes`.
- `diff` reports coverage by count and by bytes. Float tensors (F64, F32, F16, BF16) are
  compared as values; shared tensors of other dtypes (integer, 8-bit float, ...) are
  compared byte for byte, and a change in their bytes is reported in `changes`. A tensor whose dtype
  differs between the two (say F32 against BF16) is compared as values and reported; NaN
  or infinite values, and tensors that are all zeros on one side (where a relative change
  is undefined), are listed separately, so a trained bias that started at zero is not
  mistaken for a NaN.
- "Identical to the base" is said only when the two hold the same complete set of
  tensors, every one compared, with the same dtype, and unchanged.

### GGUF models

A GGUF model is compared with its base the same way, after three steps that put its
tensors in the base's terms:

- Names are mapped from llama.cpp's (`blk.3.ffn_down.weight`) to Hugging Face's
  (`model.layers.3.mlp.down_proj.weight`) for the `llama` (including Mistral), `qwen2`,
  `qwen3` and `glm4` GGUF architectures. llama.cpp's converter reorders the query and key rows of
  `llama` models per attention head, so the base's rows are read in that order.
- Quantised blocks are dequantised with the pinned `gguf` package, for Q4_0, Q4_1, Q5_0,
  Q5_1, Q8_0, Q2_K to Q6_K, IQ4_NL and IQ4_XS. The tests check its decoding of each of these
  against line-by-line translations of llama.cpp's `dequantize_row_*`.
- A quantised model differs from its base everywhere by quantisation error, larger for
  coarser types. Each tensor is compared with the same tensor of the same quantisation
  type in other layers, so the 5-times-the-median and concentration rules above apply to
  the change above that noise floor. The absolute 50% concentration rule applies as it is.
  A rank-one edit planted in the quantised weights stays visible.

The `gguf` check lists what was not compared, as a note unless `weight_diff.warnings` is on:
tensors with no Hugging Face name (such as `rope_freqs.weight`), tensors of types not
listed above, and every tensor of an architecture with no name map. A split GGUF file is
one model. Without a base to compare with, `gguf` is "not compared", like the rest of the
diff.

This catches targeted edits that survive quantisation. It does not catch a change spread
thinly below the noise floor, and it covers only what the name map covers.

These are heuristics with fixed thresholds. They catch a model that is not what it
claims, and narrow edits like the ones above; they are not backdoor detection, and do not
rule out a backdoor spread thinly over every layer, or one trained in with a small
change.
