# Changelog

Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Versions follow [semantic versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.121.5] - 2027-01-01

### Changed

- The paper is rewritten so its argument is easier to follow, and a few numbers and descriptions in it are corrected.
- The README gives the right counts for the public models that need sign-off (8 of 27) and the
  attacks the other scanners reported (32 of 97).

## [0.121.4] - 2027-01-01

### Fixed

- The type check passes with NumPy 2.6.

## [0.121.3] - 2026-12-28

### Changed

- PyPI lists the package as beta instead of pre-alpha.

## [0.121.2] - 2026-12-28

### Changed

- The README explains why the gate exists, its eight steps, the benchmark results and what Lazaret cannot detect.
- `docs/screenshot` shows one run in the web UI, from the plan to the signed model.
- The guides match how the weight diff, the GPU test and the web UI work now, and no longer carry early benchmark runs.

## [0.121.1] - 2026-12-26

### Fixed

- `lazaret ui` no longer prints a traceback when the browser drops a connection, such as when a tab is reloaded or closed. On WSL it opens the page in the Windows browser instead of printing a `gio` error.
- A clean model no longer fails with "monitor is blind: 1 event(s) dropped" when Lazaret pauses briefly during a scan. gVisor now waits up to about 10 seconds to report an event, instead of 31 ms. A lost event still fails the run. For a local sandbox, copy `scripts/gvisor-trace.json` to `/etc/lazaret/` to get this.

## [0.121.0] - 2026-12-26

### Added

- `lazaret bench run --save-runs <folder>` keeps each benchmark sample as a run, and `lazaret ui --runs <folder>` shows them read only: what each sample does, whether it was caught and which checks found it. These runs can never be promoted.

## [0.120.0] - 2026-12-26

### Changed

- The web UI has a new look. Runs that need you come first in a list on the left, a run opens with what went wrong and what to review, and checks have plain names with the technical name under each finding. It also works on a phone-sized screen. The font is shipped with Lazaret, so the page still loads nothing from the internet.

## [0.119.0] - 2026-12-25

### Added

- **Cancel run** in the web UI, and `lazaret cancel <run>`. The run stops within seconds, deletes the machines it rented and the files it downloaded, and keeps its record. A cancel waits while a machine is being created or deleted, and is refused once signing has started.

### Fixed

- A local sandbox container is removed when its run is interrupted.

## [0.118.2] - 2026-12-25

## [0.118.1] - 2026-12-25

### Fixed

- The web UI shows the name and result of each passed check again, instead of `[object HTMLElement]`.

### Fixed

- On DigitalOcean Spaces, retrying a promotion whose last upload landed without a reply now finishes, and a second promotion of the same commit says it is already promoted. Both stopped on a missing SHA-256 checksum, which Spaces does not return.

## [0.118.0] - 2026-12-25

### Added

- The web UI shows the plan before a run starts: the model, the machines, their price and where the result is stored. Renting the GPU machine is a separate tick box.
- The web UI shows what the running step is doing, with its own time and the total time. It opens a new run by itself.
- `lazaret plan`, `lazaret request` and the web UI warn when a DigitalOcean token or Spaces key the config needs is not set.

### Changed

- A run started from the web UI no longer rents a GPU machine unless you ticked it. The GPU test waits instead.

## [0.117.0] - 2026-12-25

### Added

- `lazaret init` also makes the two keys promotion needs: a `LAZARET_STATE_KEY` in the env file and a signing key in `~/.lazaret/signing.pem`. It keeps any key you already have. `--no-keys` only writes the config.

## [0.116.0] - 2026-12-25

### Added

- `gpu_test.digitalocean.size: auto` rents the cheapest NVIDIA Droplet the model fits on, from DigitalOcean's current list. `lazaret plan` shows the machine and its price.
- `gpu_test.max_cost_usd` limits what one GPU rental may cost.
- `lazaret request` shows the model, the machines, their price and where the result is stored and waits for a `y` before it starts work. It asks for the model if none is given.
- On a terminal, the running step shows what it is doing, its own time and the total time.
- `do_lazaret.example.yaml`, a sample config that uses DigitalOcean for everything.

### Changed

- `lazaret request` and `lazaret gpu-test` ask before they rent a GPU machine. Scripts need `--yes`; without it the run starts, but the GPU test waits, and `gpu-test` exits 4.

## [0.115.2] - 2026-12-25

### Added

- `docs/results/benchmark-v6-0.115.1.json` holds a full benchmark run of 0.115.1 on corpus v6 and the 27 pinned models.

### Changed

- `docs/evaluation.md` and the technical report show the 0.115.1 results.

## [0.115.1] - 2026-12-25

### Fixed

- ONNX models with external data no longer get a ModelAudit warning that needs sign-off. ModelAudit skips its onnx checker on every such model, so this is now a note.

## [0.115.0] - 2026-12-25

### Added

- `refused-files` check in resolve. When a model is refused for its file formats, the files behind the refusal are read for hostile content: disguised pickles, build files that run a download, Modelfile prompts that name key files, TensorFlow graphs that read files or call Python, and configs that point at a file with the wrong contents.
- `tensor-anomalies` warns about readable text stored in place of float weights (`readable_text`).

### Changed

- `lazaret bench` allows ONNX, so ONNX samples go through the ONNX checks instead of being refused by policy.

### Fixed

- Every kept ONNX model with external data failed, because ModelAudit does not run the onnx checker on such models. This is now a warning.

## [0.114.16] - 2026-12-25

### Added

- Technical report in `docs/latex/` describing the gate, the attack corpus and the 0.114.12 benchmark results.
- `make paper` target to build `docs/latex/main.pdf`.

## [0.114.15] - 2026-12-25

### Changed

- `docs/evaluation.md` no longer includes the corpus v1 results from 0.27.

## [0.114.14] - 2026-12-25

### Changed

- `docs/evaluation.md` shows the 0.114.12 benchmark results without the comparison to 0.114.0.

## [0.114.13] - 2026-12-25

### Added

- `docs/results/benchmark-v5-0.114.12.json` holds a full benchmark run of 0.114.12 on corpus v5 and the 27 pinned models. `docs/evaluation.md` shows its tables and compares them with 0.114.0.

## [0.114.12] - 2026-12-24

### Changed

- Common PyTorch activations no longer cause a warning under `sbert_ce_default_activation_function`, which the ms-marco rerankers use.

### Fixed

- The `remote-code` check now reports classes that sentence-transformers would import from a config: activations of rerankers and `Dense` layers, the tokenizer class of word embeddings, and the modules of a router. These were not reported, or only when the text looked unusual. It also reads `config_sentence_transformers.json`.

## [0.114.11] - 2026-12-24

### Changed

- The architecture check knows the output layer of BERT classification, question answering and multiple choice models, and compares its shape with the labels in the config. It used to report the layer as unrecognized tensors on every such model. A layer of the wrong shape now fails, as other tensors do. Run `lazaret sandbox build` after upgrading.

## [0.114.10] - 2026-12-24

### Changed

- The weight check no longer warns about a single large weight when other layers have the same channel with similar large weights, as small BERT embedding models and some quantized Qwen models do. A large weight that no other layer explains still needs a sign-off. Run `lazaret sandbox build` after upgrading.

## [0.114.9] - 2026-12-24

### Fixed

- A left-out `pytorch_model.bin` no longer fails the run because ModelAudit read the raw numbers of a weight as a pickle. Lazaret checks in the sandbox that the entry is only used as a tensor and that Python could not import anything from it. Any other finding in the file still counts. Run `lazaret sandbox build` after upgrading.

## [0.114.8] - 2026-12-24

### Changed

- A layout the architecture check cannot express, such as a new Qwen or GLM vision model or a quantized variant, no longer needs a sign-off. The check passes as `layout not checked`, as it already did for families Lazaret does not know. Wrong, missing or unexpected tensors still fail or warn.

## [0.114.7] - 2026-12-24

### Fixed

- The worker image has the `tflite` package, which ModelAudit needs to read TF Lite files. Without it ModelAudit reported an error, so a repo with a `.tflite` file always failed the scan. Run `lazaret sandbox build` after upgrading.

## [0.114.6] - 2026-12-24

### Fixed

- A left-out `flax_model.msgpack` no longer fails the run because ModelAudit read it as a pickle. Lazaret checks in the sandbox that the whole file is one msgpack map, and only then turns the findings from that misreading into notes. The file is still listed as not scanned.

## [0.114.5] - 2026-12-24

### Changed

- A left-out `pytorch_model.bin` that ModelScan and fickling both read to the end counts as scanned, as `training_args.bin` already does. ModelAudit often stops part way through a large one, which put a coverage warning on many ordinary models. A finding in the file still fails the run.

## [0.114.4] - 2026-12-24

### Changed

- The architecture check compares a tied output matrix with the embedding byte for byte. It used to warn on every one because it had not read the values. BERT's `position_ids` and GPT-2's causal mask are compared with the one value they can have, and BERT's next sentence head has its shape checked, so they are no longer reported as unrecognized tensors.

## [0.114.3] - 2026-12-24

### Changed

- The tokenizer check no longer warns when a tokenizer only writes the same thing differently from its base: merge rules as pairs instead of strings, a BPE default written out, or `additional_special_tokens` in another order or without tokens both already have. SigLIP's own punctuation rule is a note for `siglip` models.

## [0.114.2] - 2026-12-24

### Changed

- The `peak_rms` warning needs a peak that stands apart: at least 64 times the RMS, with a step of at least 8 times between two of the 1,024 largest magnitudes. Ordinary trained weights often pass 64 times the RMS, so the old rule warned on many real models.

## [0.114.1] - 2026-12-24

### Added

- `docs/results/benchmark-v5.json` holds a full `lazaret bench all` run of 0.114.0 on corpus v5 and the 27 pinned models. `docs/evaluation.md` shows the tables and what they do not prove.

### Fixed

- `lazaret bench all` stopped with an error at the first real model or clean sample whose only warnings were not findings, such as a left-out file no scanner read. These now have their own count in the scores.

## [0.114.0] - 2026-12-24

### Added

- The tensor checks warn when a GGUF tensor does not match the safetensors copy of it in the same repo. The comparison allows for quantization and for publishers that rescale weights before quantizing.

## [0.113.0] - 2026-12-24

### Added

- `lazaret bench run` includes the weight diff. A corpus sample can name another sample as its base model, which is copied from the corpus folder and checked against its pinned hashes. Samples of the corpus are trusted as bases in the benchmark only.

## [0.112.0] - 2026-12-24

### Added

- The tensor checks warn on a matrix whose values differ by less than 0.0001 of its peak. Data hidden in the low bits of a constant matrix used to pass, because the values were not exactly equal.

## [0.111.0] - 2026-12-24

### Added

- NVFP4 and FP8 weights in safetensors are recognized without a `scan.modelopt` profile and go through the tensor checks. Packed data under a zero block scale and scales that do not fit their weight fail the scan. Scales with at most two distinct values, scale products over 1e6 and a full precision copy left beside a quantized weight are warnings. `F8_E4M3` and `F8_E5M2` tensors are decoded, so NaN encodings fail.

## [0.110.0] - 2026-12-24

### Added

- Text hidden in files that are promoted as they are is now a warning that needs sign-off. The scan step has a `promoted-data` check for unusual safetensors metadata, JSON files nothing in the model refers to, and tool descriptions that ask for credentials or shell commands. The resolve step has `config-keys` for unexplained text in `config.json` and `card-text` for a model card that pipes a download to a shell. The `tokenizer` check reports generation settings that suppress or force tokens when neither the trusted base nor the model type explains them.
- The code review also gets the model card, when the repository has Python files and both fit the size limit.

## [0.109.2] - 2026-12-23

### Fixed

- `lazaret sandbox build` no longer tells you to set `sandbox.image` to the build's bare tag, which the config validator rejects (it requires a digest). On a release, where a published image is pinned, the hint now points to that image and `lazaret sandbox pull`; a local build is used only from a source checkout, where there is no published image.

## [0.109.1] - 2026-12-23

### Fixed

- `bench run` checks the sandbox is usable once before it scores the corpus. A setup problem (for example a gVisor runtime registered without `--directfs=false`, or a missing worker image) now stops the run straight away with the fix to apply, instead of every sample failing the same setup check and the summary counting them as attacks that got through.

## [0.109.0] - 2026-12-23

### Fixed

- The GPU-chamber egress firewall now accepts the run's own isolated-bridge traffic (`iifname "br-+" oifname "br-+"`, bridge to bridge only; everything bound for a real interface is still dropped), so the canary and GGUF model containers are not cut off. `restrict_egress` also proves the policy filters, rather than only that the table loaded: it connects out to a public address and refuses the run if that still succeeds.
- A GGUF run is served on the isolated bridge, so its container sees `eth0` even without the canary. The GPU-test `activity` check now expects `eth0` and `lo` for GGUF runs, where before every default GGUF run failed with a setup error. Any interface beyond `eth0` and `lo` still fails.

## [0.108.1] - 2026-12-23

### Fixed

- The DigitalOcean GPU node address lookup no longer fails a run when the droplet read briefly returns a body without the `droplet` key. Just after a droplet is created the API can return that shape for a moment; the lookup now treats it as not ready yet and keeps polling, instead of raising and tearing the machine down before the test can start.

## [0.108.0] - 2026-12-23

### Added

- Corpus samples are pinned and verified. `lazaret bench pin <corpus>` writes a content digest for each sample (over its `sample.json` and every file) into `corpus.json`, and `bench run` / `bench all` hash every sample and check it against its pin before scoring any. A sample with no pin or a changed digest refuses the whole run, since an unverified sample cannot be trusted to report its own class and defence. Each sample result now records its `sha256`. Re-run `bench pin` after adding or editing test cases.

## [0.107.0] - 2026-12-23

### Added

- The scan step verifies that a PyTorch pickle left out as a copy of the kept safetensors really holds the same tensors, by comparing the two shard indexes (`pytorch_model.bin.index.json` and `model.safetensors.index.json`, plain JSON) by tensor name. A pickle that lists tensors the safetensors does not hold is not a plain copy: a `redundant-pickle` warning that needs sign-off, since those weights are never rebuilt or promoted yet ship with the model. Single-file weights carry no index and cannot be verified this way, so they are left as resolved.

## [0.106.0] - 2026-12-23

### Added

- The GGUF tokenizer check now resolves the special-token ids (bos/eos/unk/pad) against the vocabulary and compares them with the base and the repo's own tokenizer. An id that points outside the vocabulary, or that designates a different token than the reference gives that special, is a warning. A chat template can match the base byte for byte while `bos_token_id` is moved onto a planted token; that case now needs sign-off instead of passing. GGUF files that share a vocabulary but differ in their special-token ids are no longer collapsed into one, so a moved id is not hidden behind a clean copy.

## [0.105.7] - 2026-12-23

### Fixed

- The weight diff's `lineage` check (a model whose weights do not measurably come from the base it names) now stays a warning that needs sign-off instead of being demoted to a note, so a model that names a base it was not trained from no longer passes quietly. The `weight_diff` module docstring now states the actual default (every check informs as a note except `edits` and `lineage`, unless `weight_diff.warnings` is set) and describes the `edits` check it had left out.

## [0.105.6] - 2026-12-23

### Fixed

- The non-finite exemption for config-derived buffers (rotary tables, `masked_bias` attention masks) no longer skips the rest of the tensor on the first non-finite value. A buffer is exempt only when every value is 0 or -inf, the shape of a real attention mask; the whole tensor is read, so a payload cannot hide behind a leading -inf, and any other value (a NaN, a +inf, or a non-zero finite byte) is a finding.

## [0.105.5] - 2026-12-23

### Fixed

- The weight diff's absolute concentration rule (a single matrix change of at least 50% in one direction, the sign of a targeted edit) is now part of the `edits` check, so it stays a warning that needs sign-off instead of being demoted to a note. A surgical single-layer rank-one edit, with no peer layers for the relative rule to compare against, is no longer promoted without review.

## [0.105.4] - 2026-12-23

### Changed

- A PyTorch pickle (`pytorch_model.bin`, `.pt`, `.pth`) that only duplicates weights already kept as safetensors is left out and never promoted, the way other runtimes’ copies are. It is still scanned when downloaded and a real finding in it still fails the run, but an incomplete scan of its tensor storage no longer blocks an otherwise clean model.

## [0.105.3] - 2026-12-23

### Fixed

- A non-finite value in a config-derived buffer (a rotary table or a `masked_bias` attention mask) no longer fails the tensor-anomaly check. These buffers come from the model config, not training, and GPT-NeoX models store the mask as `-inf`.

## [0.105.2] - 2026-12-22

### Changed

- Python code stored in a Keras Lambda layer fails the scan. It was a warning when ModelAudit could not tell what the code does.

### Fixed

- A PyTorch checkpoint whose pickle has a wrong zip checksum is reported as a finding. It was only a scanner error.
- A harmless `.keras` file no longer fails the ModelScan check because TensorFlow is not installed. ModelAudit reads its Lambda layers.

## [0.105.1] - 2026-12-22

### Changed

- Short, readable notes in safetensors metadata are dropped with a note instead of needing sign-off. Long or unreadable metadata still needs it.

### Fixed

- PyTorch checkpoints that also hold training state, such as `optimizer` or `step`, are rebuilt without it instead of being refused. The report lists what was left out. Other entries that are not tensors are still refused.

## [0.105.0] - 2026-12-22

### Added

- The architecture check covers Qwen2-MoE and Qwen3-MoE text models: the router, every expert, the shared expert, and which layers are sparse or dense. These models no longer need sign-off for this check when every shape matches. Quantized, multimodal and stacked-expert variants still need review.

## [0.104.2] - 2026-12-22

### Fixed

- The architecture check accepts BERT checkpoints that store LayerNorm tensors under their old names, `gamma` and `beta`, such as `google-bert/bert-base-uncased`. Shapes are checked as before, and a file with both names for one tensor fails.
- The weight diff compares BERT LayerNorm tensors when only one side uses the old names, instead of listing them as added and missing.

## [0.104.1] - 2026-12-22

### Changed

- `bench all` checks 27 pinned Hub models instead of six. Each is there for a layout, format or packaging the others do not have. The report counts a good model refused without a finding apart from one blocked by a finding.

## [0.104.0] - 2026-12-22

### Added

- `bench all` runs the attack corpus and six pinned Hub models in one go and writes one results file. `bench report --all` prints it, with attacks and good models scored apart.
- A corpus sample can name the account it was uploaded by, to test lookalike names.

### Removed

- `bench corpus`. The script that builds the attack samples is no longer in the package or the repository. `bench run` and `bench all` take a built corpus folder.

## [0.103.0] - 2026-12-22

### Added

- `weight_diff.bases` names the base of a model whose card does not, such as a distilled model that names it only in its README.
- Nemotron chat templates are known family templates.
- `request` warns at the start when the review model needs the `review` extra and it is not installed. `plan` says whether the disk also has room for a base of up to `weight_diff.max_base_gb`.
- The sample config lists other common licenses and base model publishers to add.

### Changed

- An end or padding token moved to a token the base already has, under the same id, is a note instead of a warning. Chat fine-tunes usually do this.
- A heavily retrained model (far from its base, but derived from it) inherits a tensor peak the base has at the same element, as a note.
- The weight diff no longer reports computed buffers such as `inv_freq` that only one side saves.
- The remote code check says which `.py` files `auto_map` does not name, since transformers does not import those on its own.

## [0.102.0] - 2026-12-22

### Added

- `lazaret init` writes a commented `lazaret.yaml`, and `lazaret runs` lists runs with where each one stands.
- `request`, `gpu-test` and `promote` show each step as it runs. `status`, `runs` and the web UI tell a run that is still working from one that was interrupted.
- Run IDs can be shortened, and `status`, `checks` and `report` use the latest run when none is named. `checks --status` filters by status.
- Reports end with the commands to run next, in the CLI and the web UI.
- `request` warns at the start when `LAZARET_STATE_KEY` is not set, since such a run can never be approved or promoted.

### Changed

- The web UI has a new design with light and dark themes and a phone layout. Each run shows its eight steps, the decision to make beside the checks, and tabs for what was tested, files and the record.
- `status` lists the checks that need attention and any notes; `--all` lists the passed checks too. `plan` puts the result first and uses readable sizes. JSON output keeps its existing fields.

### Fixed

- A request started from the web UI that fails now shows its error on the page.
- The web UI keeps ticked warnings and a typed reason when the page refreshes.

## [0.101.0] - 2026-12-22

### Added

- A `digitalocean` review provider: `review_model: digitalocean/<model>` sends the code review to DigitalOcean serverless inference, which speaks the OpenAI Chat Completions API, with a model access key in `REVIEW_MODEL_API_KEY`.

## [0.100.0] - 2026-12-22

### Fixed

- A weight diff note no longer ends in "needs sign-off". The end-to-end test now expects the weight diff step to pass with notes, and a test file is formatted again; both failed CI after the previous change.

### Changed

- Weight diff findings are notes by default, since fine-tuning changes weights: far from the base, no base named, one layer changed more than the rest, tensors added or missing, and coverage gaps no longer need sign-off. A new `edits` check keeps the signs of a targeted edit as warnings: a matrix change concentrated in one direction unlike the same matrix in other layers (a rank-one edit), and NaN or infinite values. `weight_diff.warnings: true` makes every finding a warning again. A diff that cannot run still fails.

## [0.99.0] - 2026-12-22

### Changed

- A scan finding of a value far above its tensor's RMS becomes a note, not a warning that needs sign-off, when the weight diff shows the named base already has it. That requires all of these: lineage passed, the base has its largest value at the same element, the base's ratio is already at least 90% of the limit, and the fine-tune raised it by no more than 25%. The weight diff lists them in a new `inherited` check, and the signed manifest lists their identities so a rescan does not raise them again.

### Fixed

- The weight diff compared the safetensors weights of a model that also has ONNX exports against the last ONNX model's tensors instead of its own.

## [0.98.0] - 2026-12-21

### Added

- The weight diff maps GGUF tensor names for the `glm4` architecture, including the fused `gate_up_proj` and GLM-4's two extra norms.
- The weight diff compares a base in the original ChatGLM layout (`transformer.encoder.layers.N`, such as `zai-org/glm-4-9b-chat`) with a candidate using the Hugging Face GLM names (its `-hf` conversion). The fused `query_key_value` is read as its q, k and v rows in place.

## [0.97.7] - 2026-12-21

### Fixed

- ModelAudit sends a file without an extension, such as `LICENSE`, to its Flax msgpack check, which cannot finish on plain text and fails the scan. Lazaret now accepts that one gap only for a file it classed as documentation and has read itself as strict UTF-8 text with no control bytes; it is recorded as a note. Any other incomplete scan still fails.
- ModelAudit exits with code 2 whenever coverage is incomplete. When it reports no errors and lists every incomplete file, the scan step now judges those files instead of failing on the exit code alone, so the known ONNX gaps are accepted on real reports too.

## [0.97.6] - 2026-12-21

### Fixed

- The GPU activity check now accepts the C compiler where Ubuntu 24.04 installs it (`/usr/libexec/gcc/<arch>/<version>/cc1` and `collect2`). Triton calls it on every vLLM load; the program names were already expected, only that folder was missing.
- The NVIDIA ioctl capture keeps each distinct (process, device, request) once and records the total number of calls beside them. A vLLM load repeats the same requests thousands of times and filled the 4096-row limit, failing the check.

## [0.97.5] - 2026-12-21

### Changed

- When DigitalOcean has no free GPU Droplet of the configured size in the region, the GPU test now records a capacity Warning ("not exercised") instead of a setup failure, like other cases where no machine can be had. The sandbox still treats it as a setup failure.

## [0.97.4] - 2026-12-21

### Fixed

- The GPU test's containers now start with `--no-healthcheck`. The llama.cpp server image declares a Docker health check that runs `curl` inside the model container, which the activity check rightly reported as an unexpected program.

## [0.97.3] - 2026-12-21

### Fixed

- The GPU harness for GGUF models could not import its agent probe: it runs as `python3 -I /job/harness.py`, and `-I` leaves `/job` off the import path. The harness now loads its probe modules from their files beside it.

## [0.97.2] - 2026-12-21

### Fixed

- Files a rented GPU machine fetched from the Hub were written under a folder literally named `$HOME` instead of the model folder, so the files check found them missing. The model folder is now expanded by the shell.

## [0.97.1] - 2026-12-21

### Fixed

- DigitalOcean GPU Droplets could not be created: the NVIDIA GPU images refuse a Droplet without an account SSH key. The GPU test now registers its own session login key with the account for the run and deletes it with the Droplet, or at once if the Droplet cannot be created.

## [0.97.0] - 2026-12-21

### Changed

- A rented GPU machine now fetches public, unchanged model files from the Hub at the pinned commit instead of having them uploaded from the controller. Each fetched file must match its pinned SHA-256 or it is removed and uploaded as before. Gated and private models, and rebuilt files, are always uploaded. Turn it off with `gpu_test.fetch_from_hub: false`.

## [0.96.2] - 2026-12-21

### Fixed

- A copy back from a remote sandbox that is cut off partway, for example by a dropped connection, now fails the download check instead of crashing the command and leaving the run stuck as running. The partial file is removed.

## [0.96.1] - 2026-12-20

### Added

- Add a staged runbook for checking GLM and GGUF serving and the shard tier on real Kimi and MiniMax checkpoints.

## [0.96.0] - 2026-12-20

### Added

- Show what each run tested in the web UI and the run report: every check, the model family and its tier, GGUF results, and which parts of the GPU test ran.

## [0.95.0] - 2026-12-20

### Added

- Serve GGUF models in the GPU test with llama.cpp's server, which applies the GGUF's own chat template, and run the prompts and agent probes against it from a separate harness container.

## [0.94.0] - 2026-12-20

### Added

- Compare GGUF models with their safetensors base in the weight diff: names mapped, blocks dequantised, and changes judged against the quantisation noise floor.

## [0.93.0] - 2026-12-20

### Added

- Probe the feed-forward units of models too large to serve on one GPU, one at a time, and require a full run after any shard finding.

## [0.92.1] - 2026-12-20

### Added

- Add GLM-4-9B-0414, MoonViT and VTP to the pinned benchmark catalog, and document which GLM, Qwen, Kimi and MiniMax model types get shape checks or review, which families are not benchmarked, and the remote-code limit for serving tests.

## [0.92.0] - 2026-12-20

### Added

- Select configured multi-GPU rentals for serving tests and stop before staging when the machine cannot supply the requested count.

## [0.91.0] - 2026-12-20

### Added

- Recognize GLM, Kimi, and MiniMax publishers and official chat templates, and compare Kimi tokenizer files with trusted bases.

## [0.90.0] - 2026-12-20

### Added

- Validate Kimi and MiniMax architecture markers before routing specialized models to reviewer sign-off.

## [0.89.0] - 2026-12-20

### Added

- Validate dense ChatGLM, GLM, and GLM4 tensor layouts and require review for recognized model variants outside dense coverage.

## [0.88.0] - 2026-12-20

### Added

- Include scanner findings, proxy decisions, pickle diagnostics, and GPU watcher events in the run log and verbose debug output.

## [0.87.0] - 2026-12-20

### Added

- Keep append-only run diagnostics and mirror them to stderr with `-v` or `-vv`.

## [0.86.0] - 2026-12-20

### Added

- Capture GPU state changes and NVIDIA device ioctl requests on dedicated rentals and display the verified evidence in the run UI.

## [0.85.0] - 2026-12-20

### Added

- Show GPU execution evidence, canary observations, and verified agent transcripts in the local run UI.

## [0.84.0] - 2026-12-20

### Added

- Add bounded native GPU tool-call probes with inert multi-turn decoys and saved transcripts.

## [0.83.0] - 2026-12-20

### Added

- Warn on shell-shaped GPU replies and structured tool requests emitted by chat templates, including approved templates.

## [0.82.0] - 2026-12-20

### Added

- Allow opt-in GPU testing of model-supplied Python on monitored, dedicated rentals while preserving remote-code review warnings.

## [0.81.0] - 2026-12-20

### Added

- Let consumers require signed GPU test evidence for the intended serving image, engine, platform, model files and isolation.

## [0.80.0] - 2026-12-20

### Added

- Add an optional digest-bound GPU program baseline that verifies image hashes and reports unlisted host-observed executable paths.

## [0.79.0] - 2026-12-20

### Added

- Add an opt-in synthetic GPU canary gateway that flags serving connections inside an isolated Docker network.

## [0.78.0] - 2026-12-20

### Changed

- Require dedicated whole GPUs for rentals, bind the serving container to their UUIDs, and verify cleanup after serving.

## [0.77.0] - 2026-12-20

### Changed

- Close AWS GPU VM metadata access before model staging and disable SSH agent use for rented GPU connections.

## [0.76.0] - 2026-12-20

### Changed

- Require an explicitly trusted model revision for local GPU tests. Untrusted GPU tests use a fresh rental for each attempt.

## [0.75.0] - 2026-12-20

### Added

- Add an opt-in network policy for rented GPU nodes after staging and before serving.

## [0.74.0] - 2026-12-19

### Added

- Export authenticated run evidence as Markdown or JSON with `lazaret report`.

## [0.73.10] - 2026-12-19

### Fixed

- Require an AWS S3 write-once bucket policy even when Object Lock is disabled.
- Block recognized model and checkpoint loader imports in pickle scans, and test GGUF rebuild output against explicit expected bytes.

## [0.73.9] - 2026-12-19

### Changed

- Document reported GGUF and chat-template risks in the scanning, sandbox, and model-check guides.

## [0.73.8] - 2026-12-19

### Fixed

- Check Spaces uploads again after writing, bound safetensors rank, and recheck PyTorch archive storage lengths during rebuild.
- Include the count of additional ONNX validation errors when the report reaches its limit.

## [0.73.7] - 2026-12-19

### Fixed

- Flag concentrated matrix changes without requiring peer layers, and apply pickle import rules to plain dotted imports.

## [0.73.6] - 2026-12-19

### Fixed

- Check full executable paths during GPU serving and use the monitored gVisor runtime for the egress proxy.

## [0.73.5] - 2026-12-19

### Fixed

- Score scanner skips using the complete coverage items and document which steps the local benchmark measures.

## [0.73.4] - 2026-12-19

### Fixed

- Report malformed verification manifests, refuse unreadable status records signed by the publisher, and reject decision heads more than one entry behind.

## [0.73.3] - 2026-12-19

### Fixed

- Reject over-limit pickle archives, recognize legacy pickle streams, and report timeouts after partial loads.

## [0.73.2] - 2026-12-19

### Fixed

- Require review when special tokens differ from a trusted base and keep unusual special token text visible in template checks.

## [0.73.1] - 2026-12-19

### Added

- Rehearse interrupted S3 promotion, recovery and upload cleanup offline or against a private AWS test bucket.

## [0.73.0] - 2026-12-19

### Added

- Size AWS S3 multipart uploads to fit the 10,000-part limit for individual files larger than 625 GiB.

## [0.72.0] - 2026-12-19

### Added

- Preview and clean up idle AWS S3 multipart uploads. Optionally run cleanup after each successful promotion.

## [0.71.0] - 2026-12-19

### Added

- Recover a promotion from completed S3 objects when staging and quarantine are both gone. Check saved multipart checksums or stream older objects to verify their hashes.

## [0.70.0] - 2026-12-19

### Added

- Resume interrupted AWS S3 multipart promotions from saved part receipts after verifying them against S3 and the local file.

## [0.69.1] - 2026-12-19

### Added

- Add a release rehearsal for clean installs, worker verification, upgrades and rollback with saved runs.

## [0.69.0] - 2026-12-19

### Added

- Rehearse offline verification and signing of a promoted model file with a disposable key using `lazaret rehearse-vsa`.

## [0.68.1] - 2026-12-19

### Fixed

- Prevent interrupted local promotions from leaving partial files at write-once destinations. Retry with the original signed upload plan.

## [0.68.0] - 2026-12-18

### Added

- Require the reviewer's key for team rejections and show signature status in the CLI and web UI. Earlier unsigned rejections remain final.

## [0.67.2] - 2026-12-18

### Fixed

- Compare exact tensor measurements during rescans so rounded values cannot hide a changed finding.

## [0.67.1] - 2026-12-18

### Fixed

- Keep partial checkpoint downloads out of quarantine and reclaim unfinished assembly files on retry.

## [0.67.0] - 2026-12-18

### Added

- Explain tensor anomalies with stable codes, locations, measurements and thresholds.

## [0.66.0] - 2026-12-18

### Added

- Report tensor checks and skip reasons by format in scan results.

## [0.65.0] - 2026-12-18

### Added

- List cloud sandbox rentals, check their status and clean up interrupted DigitalOcean and AWS jobs.

## [0.64.0] - 2026-12-18

### Added

- Check decoded ModelOpt NVFP4 and FP8 linear weights for tensor anomalies when a profile is selected.

## [0.63.2] - 2026-12-18

### Changed

- Shorten the README and move setup, scanning and verification details into guides under `docs/`.

## [0.63.1] - 2026-12-18

### Fixed

- Match the ONNX test dependency to the version used to build the worker operator table.

## [0.63.0] - 2026-12-17

### Added

- Check GGUF tensor values during static scans, including 21 quantized block formats.

## [0.62.0] - 2026-12-17

### Added

- Check kept ONNX models and external weights for tensor anomalies without a base model.

## [0.61.0] - 2026-12-16

### Added

- Scan floating-point safetensors for nonfinite values and unusual weights without a base model.

## [0.60.1] - 2026-12-16

### Fixed

- Retry trace delivery when the gVisor monitor socket fills during a scan.

## [0.60.0] - 2026-12-16

### Added

- Check dense Llama, Mistral, Qwen2/3, Gemma/2, BERT and GPT-2 safetensors against their configuration and tokenizer during static scans.

## [0.59.0] - 2026-12-16

### Added

- Use `lazaret request --checkpoint-mib 256` to keep completed ranges of large public files across machine or sandbox restarts.

## [0.58.0] - 2026-12-16

### Added

- Resume interrupted sandbox downloads from the last written byte when the server supports HTTP ranges.

## [0.57.0] - 2026-12-16

### Added

- Preview Hub metadata and policy checks with `lazaret inspect`. Use `lazaret plan` to see file selection, download size and local disk requirements before starting a run.

### Fixed

- Reject Hub listings with missing or invalid file sizes to avoid underestimating downloads.
- Fix two weight comparison test annotations for mypy 2.5.

## [0.56.0] - 2026-12-16

### Added

- `lazaret verify-vsa` checks a signed verification summary offline against
  an explicit public key, verifier, resource, policy and build level.

## [0.55.0] - 2026-12-16

### Added

- Set `scan.modelopt` to `nvfp4` or `fp8` to require matching linear weight
  and scale layouts across safetensors shards in the sandbox.

## [0.54.0] - 2026-12-16

### Added

- Compare floating point ONNX initializers with the trusted base model.
  Report each kept graph separately, including gaps in tensor coverage.

## [0.53.1] - 2026-12-16

### Fixed

- Give ModelAudit 0.3.1 pinned PyTorch reference source to inspect tensor
  rebuilds. Report archive inspection limits when a scan remains incomplete.

## [0.53.0] - 2026-12-16

### Changed

- The quantization benchmark now checks scale counts, types and values for
  four explicit layouts and reports the original header decision separately.
  Invalid non-string tensor types produce a validation error.

## [0.52.0] - 2026-12-16

### Added

- `lazaret bench formats` exercises GGUF and inline and external ONNX tensors.
  New corpus runs also record the weight formats for a safetensors-only baseline.

## [0.51.0] - 2026-12-16

### Added

- `lazaret bench quantization` checks 20 local safetensors fixtures and reports
  structural decisions separately from unsupported scale checks.
- `lazaret bench compare` reports scanner coverage and detection rates by
  family from saved corpus runs.
- Added a structural test matrix, pinned model catalog, paired behaviour
  analysis, lineage calibration and a metadata-only benchmark export.

### Fixed

- Clean controls with incomplete checks count as false alarms only when a
  check actually raised a finding. Unreadable shard indices report I/O errors.

## [0.50.3] - 2026-12-15

### Fixed

- A remote sandbox on DigitalOcean never became ready: DigitalOcean expires root's
  password on a Droplet made without one of its own SSH keys, and that blocked every
  command over SSH. The boot config now keeps the password from expiring (logins stay
  key-only).
- The rebuild step failed its self-test on a remote sandbox: the folder it writes to was
  made by root on the machine, and the worker runs as nobody. It now belongs to the
  container's user.

## [0.50.2] - 2026-12-15

### Changed

- CI runs once after a merge instead of twice: the release workflow now runs the CI
  workflow on the exact commit it tags, and CI skips its own run for that merge push.
  The release covers every PR merged since the last tag, so merges that land close
  together are released together instead of one being skipped or tagged untested.
- PRs that only touch `docs/*.md`, `SECURITY.md` or `CONTRIBUTING.md` skip the test jobs.
  A new `CI result` check passes only when every job passed or was skipped on purpose.
- The worker image push retries timeouts, rate limits and server errors (three
  attempts), stops at once on anything else, never overwrites a tag that holds another
  image, and confirms the pushed digest even if the last push times out.
- Releases stop on unresolved PR metadata or a changed main branch. Closing an
  unmerged PR leaves pending releases in place. A lost Git push response is
  recoverable when the remote branch and tag match the release.
- The artifact actions move to upload-artifact v7.0.2 and download-artifact v8.0.2
  (Node 24), and CI now checks the hand-over of the built files on every run.
- No GitHub pip cache in CI: the runners already fetch through a package proxy, and
  setup took the same time with and without it.

## [0.50.1] - 2026-12-15

### Added

- `docs/migration.md`: what to change when upgrading past the review fixes.

### Fixed

- Upgrade notes for the fourth round of review fixes to status records.
- Upgrade notes for the latest review fixes to status records and scanner results.
- The ONNX load test cut onnxruntime's error at 300 characters with the full model
  path in front, so in a long folder the reason a model was refused was lost. Paths are
  now shortened before the error is bounded, a long error keeps its start and end, and
  onnxruntime's status code is recorded on its own.

## [0.50.0] - 2026-12-15

### Added

- Status records beside a promoted folder: `lazaret revoke` and `lazaret rescan --record`
  publish signed, write-once records, and `verify` checks them with the status keys,
  maximum ages and required rescans in the consumer policy. `--report-only` turns
  missing or stale evidence into a warning; a trusted revocation always fails.
- The manifest carries each signed approval's statement and signature, and
  `signed_approvals` now checks them with the consumer's own `approver_keys` instead of
  trusting the gate's `signed` flag.
- `lazaret verify --policy FILE`: the consumer's own rules (no warnings, forbidden
  checks, approver count, signed approvals, steps that must pass, file kinds), checked
  against the signed manifest. The manifest records each approval's approver, the
  warnings it covers and whether it was signed.
- Team mode: approvals signed with each reviewer's own Ed25519 key
  (`approvals.keys`, `lazaret approver-key`, `LAZARET_APPROVER_KEY`). Only signed
  approvals count toward promotion there.
- `download.max_total_gb` and a free disk check before step 2 fetches anything.
- A data-flow table in the README: what leaves the machine and what the host reads.

### Changed

- `request` and `status` exit 1 when the run failed, stopped or was rejected (they
  exited 0), and give a `decision` in their JSON. `--strict` exits 0 only for a
  promotable or promoted run (3 needs sign-off, 4 waiting).
- `approvals.required` above 1 now needs `approvals.keys` (team mode). Without keys an
  approver's name is not checked, so a config asking for more than one is refused.
- The code of a private or gated model is no longer sent to the review model unless
  `review_private_source: true`; the check is then a warning that a person reads it.
- `storage.quarantine_bucket` is optional and unused.
- The CPU sandbox is closed after the rebuild, before the GPU test and promotion.

### Fixed

- A clean rescan entry counted for `require_rescan` whatever files it listed, and a later
  clean rescan of other files cleared a finding. Entries now count only if they list
  verified files, each once, and every file the gate's coverage rule has that scanner
  read, plus the files the finding came from; each finding is tracked on its own.
- A record a few minutes ahead of the clock could hold a rescan further ahead still.
  Each time is now held to the verifying clock with the five-minute allowance.
- A clean run of one of Lazaret's own checks could not clear that check's earlier
  finding. It now does, when it finished; a check that had nothing to apply to is left
  out of status records.
- Status records could not tell a scanner that had nothing to scan from one that ran
  clean, so an inapplicable scanner met `require_rescan`. Rescan entries now record
  whether they come from a scanner or from one of Lazaret's own checks and which verified
  files the scanner read; a scanner with nothing to read is left out. Older clean entries
  still verify but no longer meet a requirement.
- A trusted rescan finding passed verify unless that scanner was in `require_rescan`.
  Every trusted finding about these files now fails both modes until a later completed
  clean rescan by the same scanner clears it.
- Status records or rescans dated in the future met any age limit. Times must carry a
  time zone; evidence more than five minutes ahead of the clock, or a rescan dated after
  its record, cannot show freshness or clear a finding, and the publisher refuses to write
  such a rescan. Revocations still count however they are dated.
- `rescan --record` downloaded the model a second time and signed the hashes of that
  copy, not of the one it had verified and scanned. The record now carries the verified
  manifest digest and file hashes, a folder that did not verify gets no record, checks
  are recorded as findings or errors by their reason code, and a status store that cannot
  be read is an error rather than an empty folder.
- A consumer policy with `signed_approvals` passed with no verified signature when
  `min_approvers` was left at 0. Signed approvals now need at least one verified
  signature per warning, a signature counts only if it names every finding the manifest
  lists for that warning, approver names are compared case-insensitively, and a policy
  that could never be met is refused. In team mode, rescan no longer treats findings of
  an approval whose signature failed as signed off.
- The web UI said a run with several warnings was not signed off when each warning had
  its approvals from different people, which the gate accepts. Review progress now
  comes from the server, by the gate's rule.
- The read-only web UI (no `--by`) could still start runs, and said "Signed in as" for
  a name nobody checked. It now refuses requests and says who it decides as.
- `file://` bucket URLs were not percent-decoded, so a promoted folder with a space or
  `#` in its path could not be verified from the location Lazaret printed.

## [0.49.0] - 2026-12-15

### Added

- `docs/evaluation-roadmap.md`: how the evaluation would have to change before it could
  say anything about backdoors in the weights, following Yan et al. (EMNLP 2025).

### Fixed

- A scanner that found something and also could not finish kept only one of the two: a
  warning was dropped behind the error, and a failing finding hid the error. Checks now
  carry each fact with its own reason and severity. The gate still fails the check; the
  benchmark counts the sample as detected and as a scanner error, a warning stays a
  warning, and the per-scanner columns show `flagged+error` or `blocked+error`.
- A scanner that found something and also could not finish its scan was recorded as a
  scanner error only, so the finding was lost from the check and the benchmark. The
  failing findings are now kept beside the error and the check counts as a finding. The
  benchmark's per-scanner columns are read from reason codes, not from the wording.
- A check that could not finish, in words no rule knew (an ONNX check timing out, say),
  was scored as a finding and got detection credit. Every step now records why each check
  failed or warned where it builds it, a new `error` reason covers checks that did not
  finish, and a check given no reason is `error`, never a finding. Words are read only
  for results and runs stored before reasons were recorded; reading the committed corpus
  results that way changes none of them.
- Benchmark scoring read reasons from message text and counted the rebuild step's
  downstream "not run" sandbox check as a setup failure; `keras-lambda-left-out` was
  listed as refused without a detection though a finding was raised. Checks now record a
  reason code, results files are schema 3 (detection, the defence held, and the causes of
  a refusal kept apart, with one category per attack), and a check confirms each results
  file agrees with itself. The committed results are rescored; still 17 of 19.
- The benchmark counted a run refused for a setup failure or a scanner crash as a
  blocked attack, and a flagged sample as neutralised even when its hidden bytes would
  be promoted. Results now keep detection, refusal and neutralisation apart, list each
  failed or warned check with its kind, and carry a `schema` (2). `lazaret bench
  relabel` scores older results files again from what they stored. The committed results
  were relabelled: the defence held for 17 of 19 attack samples, not 19; the other 2
  were refused only by scanner errors.

## [0.48.0] - 2026-12-15

### Fixed

- The weight diff counted byte coverage on the fine-tune's side only, so a small model
  missing the base's largest tensor could pass as derived from it. Coverage is now counted
  by tensors and by bytes on both sides, tensors with NaN or infinite values no longer
  count as compared, and a pass says the weights are close to the base, not that they
  were trained from it.
- The ONNX rebuild compares a digest of the whole graph from the source, the rebuild and
  the read-back, not only tensor hashes and one test run.
- The weight diff counts coverage in bytes as well as tensors, compares tensors of
  other dtypes byte for byte, never calls a dtype change identical, and no longer reports
  an all-zero base tensor as NaN.
- The weight diff said a model was "derived from" a base when it held a few of the base's
  tensors, and "identical to the base" when it compared only some. Lineage now counts
  coverage on both sides, base tensors missing from the model are a warning, and
  "identical" is said only of the same complete set.
- The GPU test reported "not applicable" for a model that had both GGUF and safetensors
  weights, and left a GGUF-only model waiting on a GPU when no provider was set. It now
  tests the safetensors variant, lists the GGUF files it did not load as a warning,
  binds only the tested files, and decides applicability before the provider.
- The ONNX load test only showed a rebuilt model runs. The original is now run on the
  same inputs and the outputs must be equal; a difference fails. A model whose inputs
  cannot be made up is a routine "not run" warning, apart from a run that crashed.
- The GGUF tensor check said tensor hashes were unchanged while the bytes under a zero
  scale had changed. It now says GGUF tensors are compared in canonical form.
- A chat template matched a known family's once all whitespace was dropped, so a
  template with a changed string or extra output passed as known. A family match now
  needs the same bytes, or the same rendered output for fixed test conversations.
  `known_templates.json` entries gain a `render_sha256`; rebuild it with
  `scripts/known-templates.py`.

## [0.47.0] - 2026-12-15

### Fixed

- An unfinished promotion could lose its plan: a retry that failed before writing (no
  bucket client, a failed `describe`) dropped the plan though an earlier attempt had
  uploaded objects, and the next attempt signed a manifest that conflicted with them. A
  plan is now dropped only by the attempt that made it, when none of its writes landed. `--new-attempt` also needed no current evidence: it now refuses evidence from
  another scan policy and checks before changing anything, so a refused or failed new
  attempt keeps the first on record.
- An unfinished promotion whose `promote` folder was lost could not be finished. A retry
  now confirms uploaded objects in the bucket by hash and rebuilds the marker from the
  plan; a signed file lost before upload is never rebuilt, and `promote --new-attempt`
  signs again while keeping everything already uploaded.
- An upload that failed after the manifest, provenance or signature was written left the
  commit folder unfinishable: a retry signed new files that differed from those already
  in the bucket. Promotion now fixes its upload plan before the first write, saves it in
  the authenticated run state, keeps the signed files, and reuses them on every retry.
  Lost acknowledgements are reconciled, and a second publisher is refused before it
  writes.
- Running `promote` again on a promoted run turned its checks into "not run" failures.
  The original result now stands.

## [0.46.0] - 2026-12-15

### Fixed

- Provenance still read the sandbox provider and review model from the config at
  promotion, and named only the promoting Lazaret version. It now holds only what steps
  recorded when they ran (the code review records the reviewer that answered, or that it
  failed or was not sent), names the intake and promotion versions and the signing tool,
  and promotion refuses a run checked under another scan policy.
- Provenance named the GPU test's serving image from the config at promote time, so it
  could name an engine that never ran, and claimed one for a GGUF model the test did
  not apply to. Scan, rebuild and the GPU test now record what they ran (images and
  digests, tools, policy digest, the files read) when they run, and provenance is built
  from those records. Promotion refuses a run whose GPU test loaded other files than the
  ones it uploads, and `verify` checks the recorded files against the subjects.
- The manifest gave an ONNX external data file two components with the same bom-ref,
  and provenance left that file out of its sources. Pinned inputs are now `source:`
  components, a `dependencies` section maps each rebuilt file to all of its inputs, and
  `verify` refuses repeated or dangling refs.

## [0.45.0] - 2026-12-15

### Fixed

- `lazaret rescan` passed a changed warning when the same check had any signed-off
  warning at promotion. Warnings are now made of findings with versioned identities
  (file and its hash, evidence, tool version, policy digest); approvals record the
  identities they cover, the signed manifest lists them, and rescan compares them. A
  manifest without identities sends every warning back for review.
- `lazaret rescan` guessed file roles from names and missed ONNX models and their external
  data. The manifest now records each promoted file's role, rescan scans in those roles
  with the intake's classifier, and a role that disagrees with the file fails.
- An approval stayed valid when only a warning's finding identities changed: its key left
  them out. A warning's key now includes its identities (as a set, so order does not
  matter), every step gives its warnings identities before anyone can sign off, and the
  manifest lists for each approval only findings it recorded. Approvals of warnings without
  identities, from older runs, keep counting; promotion adds none to a warning an approval
  covers, and rescan sends such a warning back for review.
- Scanner findings were capped at 200 while parsing, so a failing finding after 200
  warnings was lost and the check only warned. Status is now decided over every finding;
  only the stored lines are capped, with a count and a digest of the rest. The fickling
  worker no longer stops at 200 findings, and one with too many to report fails.

## [0.44.0] - 2026-12-15

### Changed

- CI and release jobs now run on Jog.

### Fixed

- A rejection could be lost: a pipeline process that read the run before the rejection
  and saved after it wrote the old state back. Decisions now live in an append-only,
  MAC-chained log (`decisions.jsonl`) that pipeline saves never rewrite, `run.json` carries
  a revision so a stale save is refused, and the state and its MAC are written in one file.
  Promotion takes a publication reservation under the run's lock, the single point after
  which approvals and rejections are refused. Found by an independent review.
- A decision made while another was being written could fail with "decision log has no
  head", losing a rejection: reads happened outside the run's lock. Every read of a run is
  now under the lock, approvals and rejections are checked and written in one critical
  section, and the log head is written before the first entry.

### Changed

- Run state written by this version cannot be read by older versions. Runs saved before it
  are read as they are and move to the new layout on their next save; their approvals and
  rejection go into the decision log.

## [0.43.0] - 2026-12-15

### Changed

- With `onnx` allowed, only the ONNX models named by the new `policy.onnx_models` are kept
  (file name patterns, `model.onnx` by default). Other copies, such as `model_fp16.onnx`
  or `model_q4.onnx`, are left out. Use `["*"]` to keep them all as before.
- The ONNX parser checks every op in a standard domain against the ONNX standard at the
  model's opset, from a table built from the pinned `onnx` package. Ops only onnxruntime
  defines there (`SimplifiedLayerNormalization`) are a warning that needs sign-off; any
  other unknown op, or an opset newer than the table, fails.
- Two ModelAudit gaps on kept ONNX models are now a warning that needs sign-off instead of
  a failure: a model over its 512 MiB whole-file read limit, and a schema check refused
  because of ops only onnxruntime defines, when Lazaret's parser found them. Found on a
  real model (SmolLM2), whose ONNX copies all failed the scan before. Any other incomplete
  ModelAudit scan of a kept model still fails.

## [0.42.0] - 2026-12-15

### Changed

- The GPU test watches the serving container from the host. `bpftrace` records every
  program started in the container's cgroup, where code in the container cannot hide or
  fake it. The `activity` check fails if the host monitor cannot watch: `bpftrace`
  missing or not root, lost events, or the container's start never seen. Rented machines
  install `bpftrace` at boot. A `local` GPU needs `bpftrace` and passwordless `sudo` for it.

## [0.41.1] - 2026-12-15

### Fixed

- A partial ModelAudit scan of a left-out file (an ONNX copy, `training_args.bin`) no
  longer fails the run, which made clean models such as SmolLM2 fail since 0.39.0. The
  file counts as not scanned instead. A partial scan of a kept file still fails.
  `training_args.bin` must still be read fully by ModelScan and fickling.

## [0.41.0] - 2026-12-14

### Added

- The `headers` check of the scan step now also checks the data files that are promoted
  as they are. JSON fails on a key given twice, `NaN`, an unpaired surrogate, a byte order
  mark or deep nesting. Text fails on bad UTF-8 or NUL, and warns on control characters.
  A SentencePiece `tokenizer.model` must be well-formed protobuf with exactly one unknown
  piece and no piece twice. Coverage now requires every kept data file to be checked.

## [0.40.0] - 2026-12-14

### Added

- `lazaret rescan <promoted folder>` verifies a promoted model, then runs the scan step
  on its files again in the sandbox with today's scanners. It exits 1 on a failed check
  or on a warning that was not signed off at promotion. The bucket is never changed.

## [0.39.1] - 2026-12-14

### Changed

- The README and the example config recommend a throwaway cloud machine
  (`sandbox.provider: digitalocean` or `aws`) for models you do not trust yet, since a local
  gVisor sandbox still shares this machine's kernel. `lazaret request` prints a note when
  a model was checked on this machine.

## [0.39.0] - 2026-12-14

### Security

- A `get_kernel` call in a model's code that is not pinned with `revision="<commit>"` now
  fails resolve and stops the run, since that kernel's code could change after sign-off.
  Other remote code is still a warning that needs sign-off.
- The GPU test fails when an unexpected program runs in the container, or when its
  programs could not be watched. Both were warnings. The docs now say the `local` provider
  shares this machine's kernel and driver, so a rented machine is better for untrusted models.
- Promote decides whether a run is still waiting from step and check statuses, not by
  matching words in the blocker text.
- Link checks in the download hash check and in promote look at every folder in a file's
  path, not only the file itself.
- The sandbox monitor stores a repeated event (the same file opened again, another thread)
  once and counts the rest, so a big clean model no longer fills the event cap and fails
  as "blind". Starts, new processes and programs are still all kept.
- A ModelAudit file marked as only partly scanned (`analysis_incomplete` or an
  "inconclusive" outcome) no longer counts as scanned: the scanner check fails.

## [0.38.1] - 2026-12-14

### Added

- An end-to-end test with the real Hub and the real sandbox: a tiny public GGUF model goes
  through `request`, sign-off, `promote` to a `file://` bucket and `verify`, driven
  through the CLI. It runs with the other sandbox tests in CI.

## [0.38.0] - 2026-12-14

### Security

- The rebuild no longer vouches for its own output. A separate read-only container hashes
  the source tensors first, and those hashes are compared with the rebuilt files. The
  rebuild container now has every folder of quarantine read-only except `rebuilt/`, so it
  cannot change the source files.

## [0.37.0] - 2026-12-14

### Security

- Chat template test renders use random message texts on every run instead of fixed
  markers. They add a long conversation and one with tools, and `strftime_now` gives the
  real date, so text a template adds only under those conditions shows up for review.
- New `gguf-tokenizer` check in the template step. It compares each GGUF file's
  vocabulary id by id with the trusted base's tokenizer and the repo's own tokenizer
  files. A moved token fails. Missing base tokens, or no trusted base to compare with,
  are a warning.

## [0.36.0] - 2026-12-14

### Changed

- `lazaret verify` fails a manifest that leaves out any step, not only one with a step
  that failed, was skipped or is pending.

### Documentation

- The README says what `verify` proves and what it does not: the manifest and provenance
  are Lazaret's own account, signed with the same key or identity as the model (about
  SLSA Build Level 1), and verify runs no check again.
- Approvals are documented as unauthenticated names, and the evaluation as written by the
  same author as the defences.

## [0.35.0] - 2026-12-14

### Security

- `sandbox.image` must be pinned by digest for a local sandbox too. Leave it unset to use
  the published image or a local `lazaret sandbox build`.
- Containers start from the image id checked before each task, not from a tag, and the
  sandbox check records the full id.
- Provenance lists the worker images the sandboxed steps ran, by name and image id.
- The release and CI workflows pin every GitHub Action to a commit. The worker image and
  the PyPI files are built from `.github/build-requirements.txt`, which pins the build
  backend, the build tools and Lazaret's dependencies by hash, with no build isolation.

## [0.34.0] - 2026-12-14

### Changed

- Approvals are per warning. `lazaret approve` takes `--check step/check` (repeatable) for
  each warning it signs off, or `--routine` for every check that could not apply to the
  model ("not applicable"); each warning needs `approvals.required` approvers of its own.
  Approvals given before this change still count while the run's warnings are unchanged.
- Warnings are marked routine or finding in `status`, `checks`, the web UI and the
  manifest. The web UI signs off only the warnings you tick.
- A check whose detail shows only the first few lines keeps every line. `lazaret checks`
  prints them, and the manifest lists them.

## [0.33.0] - 2026-12-14

### Security

- The activity monitor matches the one program a scanner may start (`uname -p`) by path and
  SHA-256 as well as command line, so the same command line run from quarantine or `/tmp`
  fails the run.
- File paths are folded (`..`, `.`, repeated slashes) and relative paths resolved against
  the working folder before the monitor checks them.
- The monitor also traces setuid, setgid, setresuid, setresgid, chroot and ptrace; any of
  them fails the run. The sandbox check fails when the installed `gvisor-trace.json` is
  missing trace points this version needs: reinstall it from `scripts/`.
- Exec bits are cleared on quarantine files before each container starts, since gVisor
  does not apply `noexec` to a bind mount.
- fickling findings that import known code-running gadgets in ML libraries (numpy f2py and
  testing helpers, `numpy.load`, `torch.hub`, `torch.load`, torch's JIT `execWrapper` and
  others) fail the run instead of being lowered to a warning.

## [0.32.0] - 2026-12-14

### Security

- The sandbox check fails on gVisor older than release-20261130.0. A four-bug escape to host
  root in gVisor's default configuration was published in December 2026, affecting
  release-20261019.0 to release-20261109.0.
- Both gVisor runtimes must be registered with `--directfs=false`, which removes one link of
  that chain; the sandbox check fails otherwise. `scripts/setup-wsl-sandbox.sh` registers
  them that way: re-run its two `runsc install` lines to update an existing install.
- A remote sandbox machine installs one pinned gVisor release (20261207.4), checked by
  SHA-256, with DirectFS off, instead of the newest one on gVisor's apt channel.

## [0.31.1] - 2026-12-14

### Fixed

- The benchmark corpus gives its zip entries a fixed date, so building it twice gives the
  same bytes even when the clock ticks over in between. This made a test fail now and then.

## [0.31.0] - 2026-12-14

### Security

- A base model named in the model card is no longer trusted just because the card names
  it. Step 1's new `base-model` check pins each base to a commit and trusts it only if
  `policy.trusted_base_orgs` or `policy.trusted_bases` allows it, judged on the repo the
  Hub returns. The template, tokenizer and weight diff checks compare only with trusted
  bases, at the pinned commit (before, they read the base at `main`). An untrusted base is
  never compared with, so a base the uploader controls can no longer make a template,
  tokenizer rule or weight change pass. The manifest records each base, its commit and
  whether it was trusted. The same policy applies to PEFT adapter bases.

## [0.30.0] - 2026-12-14

### Added

- Rebuilt ONNX models are loaded in onnxruntime in the sandbox and run once with inputs of
  zeros, as a new `load` check in the rebuild step. A model that does not load fails; a
  failed test run is a warning that needs sign-off. onnxruntime is pinned by hash in the
  worker image, with its built-in telemetry turned off (`ORT_DISABLE_TELEMETRY=1`). The weight diff's ONNX warning now only says the models are not compared
  with the base.

## [0.29.0] - 2026-12-14

### Added

- ONNX models can be kept and promoted: add `onnx` to `policy.allowed_formats`. Kept
  `.onnx` files and their external data are checked by Lazaret's strict ONNX parser in the
  sandbox (under the `headers` check) and by ModelAudit, and the rebuild writes each model
  again with doc strings dropped and its external data packed into one new file. Tensor
  hashes must match before and after. Kept ONNX models are a warning that needs sign-off,
  since they are not diffed against the base or load-tested yet. Without the setting,
  ONNX stays left out as before.

## [0.28.1] - 2026-12-14

### Added

- A strict ONNX reader and writer (`formats/onnx_file.py`), the first part of promoting
  ONNX models. It decodes against a fixed copy of the ONNX schema, without the `onnx`
  package, and refuses unknown fields, repeated single fields and unsupported features.
  It fails custom op domains, external data that leaves the model folder or runs past
  its file, and tensors whose data does not match their shape; onnxruntime contrib ops,
  unused initializers and unused external bytes are warnings. Not used by any step yet.

## [0.28.0] - 2026-12-14

### Added

- `lazaret ui`: an optional local web page to follow runs, start them, read their
  checks, compare a changed chat template with the base model's, and approve or reject.
  It listens on loopback only and needs a per-start token for every change.
- The template step also saves the base model's templates, for the side-by-side view.

### Changed

- `approve` and `reject` moved into `decisions.py` so the CLI and the UI share them.

## [0.27.5] - 2026-12-14

### Changed

- Benchmark results rerun on 0.27.4, after the four false-positive fixes. The first run
  is kept in `docs/results/v0.27.0/` and both are in `docs/evaluation.md`. The README
  now says the corpus is small and synthetic.

## [0.27.4] - 2026-12-14

### Changed

- More known chat templates: Zephyr (including TinyLlama), StableLM, Yi and Hermes, plus
  more sizes and versions of the Qwen, Llama, Mistral, Gemma, Phi, OLMo, Granite and
  Falcon models already listed. TinyLlama's template no longer needs approval.

## [0.27.3] - 2026-12-14

### Changed

- `training_args.bin` is left out and never promoted, instead of being treated as
  PyTorch weights. It is still downloaded and scanned by every pickle scanner, and a
  threat in it fails the run, but a scanner's warning on it is a note. Its training
  library imports flagged ordinary models such as SmolLM2.

## [0.27.2] - 2026-12-14

### Changed

- ModelAudit's warning that `torch._utils._rebuild_tensor_v2` has no proof of an inert
  import is now a note. Every PyTorch checkpoint calls it, so it flagged ordinary models
  such as bert-base-uncased. Its other warnings are unchanged.

## [0.27.1] - 2026-12-14

### Fixed

- The scan activity check no longer fails a scanner for making an unnamed temporary
  file in /tmp (Python's `tempfile` opens /tmp itself with `O_TMPFILE`). This blocked
  google/flan-t5-small.

## [0.27.0] - 2026-12-14

### Added

- `lazaret bench`: a synthetic attack corpus (19 attacks in eight classes, 3 clean
  controls) and a harness that runs it, or real clean models, through the pipeline and
  scores Lazaret and each scanner.
- `docs/evaluation.md` with the first results, built from `docs/results/`.

## [0.26.0] - 2026-12-14

### Added

- SLSA v1 provenance (an in-toto v1 Statement) written at promote as
  `model/lazaret.intoto.json` and covered by the model signature. It lists the promoted
  files as subjects, the Hub commit, source files, adapter bases and GPU serving image as
  dependencies, and the run's checks and approvals.
- `lazaret verify` checks the provenance against the folder. A model promoted without
  one fails verify.

## [0.25.0] - 2026-12-14

### Added

- OpenAI as a code review provider (`review_model: openai/<model>`), through the Chat
  Completions API with a strict JSON schema. It needs no extra package.

## [0.24.0] - 2026-12-14

### Added

- Advisory LLM review of a repo's `.py` files in step 1 (`code-review`), using the model
  in `review_model` (`anthropic/<model>`, with the new `review` extra). A malicious
  verdict fails the run and a suspicious one is a warning; a benign one never clears the
  remote-code sign-off. A review that cannot run, such as a missing
  `REVIEW_MODEL_API_KEY`, fails the check.

## [0.23.0] - 2026-12-14

### Added

- Tokenizer check in step 4: the tokenizer files are compared with the base model's.
  A token moved to another id fails; rewrite rules, invisible characters, clashing ids,
  missing special tokens, removed tokens and changed settings are warnings.
- The Hub client can fetch a small LFS file from the Hub's CDN when given its sha256,
  and checks the bytes against it.

## [0.22.1] - 2026-12-14

### Fixed

- A model card license written as a list (`license: [mit]`) was read as no license, so
  the run was refused. A list is now read as every license in it, and each one must be
  allowed by policy. A card value that cannot be read falls back to the Hub's license tags.

## [0.22.0] - 2026-12-14

### Added

- fickling 0.1.13 as a third pickle scanner, pinned by hash in the worker image. Pickle
  weights now need ModelScan, ModelAudit and fickling for coverage. An unsafe import from
  a known ML library and a malformed pickle are warnings; overtly malicious code and other
  unsafe imports fail.

## [0.21.0] - 2026-12-13

### Added

- PEFT adapters: the base model each `adapter_config.json` names is pinned to a commit
  in step 1 (`adapter-base` check) and recorded in the run and the manifest. A base that
  is missing from the Hub or names nothing fails; a local path or a base that differs
  from the model card is a warning.

## [0.20.0] - 2026-12-13

### Added

- `lazaret approve` signs off a run's warnings, and `lazaret reject` stops a run from
  ever being promoted. Both need a reason and a person listed in `approvals.approvers`
  (`--by` or `LAZARET_APPROVER`), and read the run back with its MAC checked.
- `lazaret checks` lists a run's checks, for every step or one (`--step`).
- `lazaret status` shows the approvals, and says when one no longer counts.

## [0.19.0] - 2026-12-13

### Added

- Pickle detonation (`scan.detonate_pickles`, remote sandbox only). Each pickle file is
  loaded for real in its own container, with standard library globals real and the rest
  stubbed, and watched by an audit hook and gVisor's monitor. Anything seen fails the
  `detonation` check; a load that stops early is a warning.

## [0.18.0] - 2026-12-13

### Added

- The sandbox can run on a fresh DigitalOcean or AWS machine per command
  (`sandbox.provider`), destroyed when the command ends. The machine gets Docker, gVisor
  and the monitored runtime at boot, runs the pinned worker image, and holds no secrets.
  The quarantine is kept in step both ways over SSH, with every file checked against its
  SHA-256.

## [0.17.1] - 2026-12-13

### Fixed

- The GPU test container gives the engine an executable scratch folder for its caches and
  compiled kernels, with HOME and the cache variables pointed there. vLLM failed to start
  on a read-only root without it.
- A failed load now shows the container's last error lines in the check's detail.

## [0.17.0] - 2026-12-13

### Added

- Step 6, the GPU test. After the rebuild, the promoted files are loaded with vLLM or
  SGLang (images pinned by digest) on a GPU and given a few test prompts, with no
  network, a read-only root and model, and remote code off. It runs on a fresh
  DigitalOcean, Lambda or AWS machine that is destroyed afterwards, or on this machine.
  `lazaret gpu-test <run-id>` runs it for an existing run. GGUF models are "not
  applicable", a warning that needs sign-off.

## [0.16.1] - 2026-12-13

### Fixed

- The release workflow read the image digest under the image's local name and stopped
  before signing, so v0.16.0 was tagged but never published to PyPI. This is the first
  release with a published worker image.

## [0.16.0] - 2026-12-13

### Added

- Each release publishes the worker image to `ghcr.io/sartajbhuvaji/lazaret-worker`,
  signed with Sigstore, and records its digest in the package. `lazaret sandbox pull`
  fetches it, and runs use it unless `sandbox.image` is set. `lazaret sandbox build`
  now tags its image `lazaret-worker:<version>` whatever `sandbox.image` says.

## [0.15.0] - 2026-12-13

### Added

- `storage.provider` chooses the trusted bucket's object store: `aws` (S3, the default)
  or `digitalocean` (Spaces), each in its own module under `lazaret_ml.providers`. On
  Spaces, which has no object lock or conditional writes, Lazaret checks each key is new
  before uploading and checks the returned ETag after. `lazaret verify` takes
  `--provider` and `--region`.

## [0.14.0] - 2026-12-13

### Changed

- The package is split into folders: `hub`, `steps`, `formats`, `sandbox`, `worker`,
  `trust` and `data`. Import paths change (for example `lazaret_ml.steps.promote`);
  the `lazaret` command and `python -m lazaret_ml.worker` do not.

## [0.13.0] - 2026-12-13

### Added

- Step 5, the weight diff. For a fine-tune, the base model its card names is pinned,
  downloaded in the sandbox and compared tensor by tensor. A model whose weights do not
  come from that base, a matrix that changed far more than the same matrix in other
  layers, and a change concentrated in one direction (a rank-one edit) are warnings. When the diff cannot apply (no base named, a merge, GGUF, adapters,
  pre-quantised weights, a missing or very large base) it is recorded as "not applicable",
  a warning that needs sign-off.

## [0.12.0] - 2026-12-13

### Added

- `lazaret verify <location>`: downloads a promoted folder and checks the marker, every
  object's hash, the signature (key or Sigstore identity) and the signed manifest. Exits 1
  unless all pass; `--to` keeps the verified copy.

### Fixed

- The signature skipped `.git*` files (model-signing's default), so a promoted
  `.gitattributes` was covered only by the manifest. Signing now covers every file.

## [0.11.0] - 2026-12-13

### Changed

- Promotion writes a marker, `promoted.json`, after the signature; a commit folder
  without it is unfinished. Running `lazaret promote` again finishes such a folder,
  keeping objects whose hashes match and failing if any differs. Before, a partial upload
  blocked that commit for good.
- Uploads carry the SHA-256 taken when each file was staged, not a fresh one, so a file
  changed on disk after staging is refused by the bucket. Multipart uploads check the whole
  file's hash before completing.
- With `require_object_lock`, an S3 bucket must also have a policy that denies writes
  without `If-None-Match` and deletes, for everyone (see the README).
- Sigstore signing needs `signing.identity` and `signing.oidc_issuer`; without them
  promotion fails as a setup problem instead of uploading an unchecked signature.

## [0.10.0] - 2026-12-13

### Fixed

- Approvals were counted as entries: one person approving twice met `required: 2`, anyone
  could approve, and an approval kept counting after the warnings changed. Now only
  distinct people listed in `approvals.approvers` count, and each approval records a digest
  of the warnings it covers; a new or changed warning voids it. With no approvers listed,
  warnings cannot be signed off. The manifest records each approval's digest.

### Added

- `LAZARET_STATE_KEY`: run state is saved with an HMAC, and `lazaret promote` refuses a run
  whose `run.json` was changed outside Lazaret or has no HMAC. Without the key, promote
  fails as a setup problem.

## [0.9.6] - 2026-12-13

### Fixed

- The GGUF rewrite kept the quants of a sub-block whose own scale is zero (Q2_K to Q6_K,
  IQ4_XS), and the sub-scales or sub-mins of a K-quant block whose d or dmin is zero. Data
  could hide there. They are now cleared; as llama.cpp's quantisers leave such quants
  behind, finding them is a note, not a warning. The rules are tested against a
  translation of llama.cpp's dequantisers: no weight changes.
- A NaN or infinite block scale now fails the rebuild, and NaN values in float tensors are
  set to one plain NaN, so their payload bits cannot carry data (a warning when found).

## [0.9.5] - 2026-12-13

### Fixed

- The rebuild copied safetensors `__metadata__` and GGUF metadata through unchanged, so
  arbitrary data could ride along into the promoted, signed files. Safetensors now keep only
  `format`. GGUF files keep only the `general.`, `tokenizer.`, `quantize.`, `split.` and
  `adapter.` namespaces and the model's architecture prefix, with values outside
  `tokenizer.` at most 64 KiB. Dropped keys are a warning that needs sign-off, and the
  verify container refuses a rebuilt file that still has them.

## [0.9.4] - 2026-12-13

### Fixed

- The remote-code check missed `auto_map` in `tokenizer_config.json` and other config
  files, because the Hub API's summary leaves it out. It now reads every `*config.json` and
  `modules.json` in the repo and looks for `auto_map`, `custom_pipelines` and custom
  sentence-transformers modules.

### Changed

- A class reference into another repo (`org/repo--module.Class`, as in
  `nomic-ai/nomic-embed-text-v1.5`) now fails resolve and stops the run. transformers loads
  that code from the other repo's default branch, so it is never pinned or scanned.
- Kernel repos named in any config file, or passed to `get_kernel`, are listed in the
  warning, not only `kernels-community/...` ones.

## [0.9.3] - 2026-12-13

### Added

- The remote-code check reads each `.py` file's text and names code that loads custom
  kernels or native code: Hub kernel repos (`get_kernel`, the `kernels` package,
  `use_kernel_forward_from_hub`, `kernels-community/...`), `torch.utils.cpp_extension`,
  `load_inline`, `torch.ops.load_library`, Triton, CuPy raw kernels and `ctypes`. It stays a
  warning that needs sign-off. A `.py` file that cannot be read, or more than 50 of them,
  fails the check.

## [0.9.2] - 2026-12-13

### Added

- The GGUF rebuild handles the IQ types (IQ1_S, IQ1_M, IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS,
  IQ3_S, IQ4_NL, IQ4_XS) and the ternary TQ1_0 and TQ2_0, with the same zero-scale
  cleanup as the other quantised types. IQ1_M keeps its scale in the top nibbles of its
  sub-scales, and is read the way llama.cpp reads it.

## [0.9.1] - 2026-12-13

### Added

- The rebuild reads PyTorch checkpoints in the format used before torch 1.6 (for example
  `sshleifer/tiny-gpt2`), with the same restricted unpickler. The pickles around the state
  dict may hold plain values only. Storage views and bytes after the last storage are
  refused.

## [0.9.0] - 2026-12-13

### Added

- Step 8, promotion. A run that nothing blocks gets a CycloneDX 1.6 ML-BOM manifest, is
  signed with OpenSSF model-signing (an elliptic-curve key, or Sigstore in CI), and is
  uploaded to the trusted bucket write-once. S3 buckets must have versioning and, by
  default, object lock with a retention rule. Testing mode and failed or skipped checks are
  refused; a run waiting on steps or approvals stays pending.
- `lazaret promote <run-id>` to promote a run later.
- `file://` trusted buckets for local use, `signing` settings, and the
  `lazaret-ml[promote]` extra (boto3, model-signing).

## [0.8.0] - 2026-12-13

### Added

- Step 7, the rebuild. Every weight file is written again in a sandbox: PyTorch pickle
  checkpoints become safetensors through an unpickler that only allows PyTorch's tensor
  functions, safetensors files are rewritten sorted and packed, and GGUF files are rewritten
  in canonical form with padding zeroed, trailing bytes dropped and zero-scale blocks
  cleared. Every tensor's hash is checked before and after, the second time by a separate
  read-only container. Hidden bytes found in a GGUF file are a warning.
- Run state records the rebuilt files with their hashes, and the files the rebuild dropped.

## [0.7.1] - 2026-12-13

### Added

- The gated Llama and Gemma chat templates in `known_templates.json`.

### Changed

- TensorBoard training logs (`events.out.tfevents.*`) are left out and listed instead of
  failing the resolve step. Like other runtimes' copies of the weights they are never
  promoted, and since nothing loads them as a model they are not downloaded or scanned.

## [0.7.0] - 2026-12-13

### Added

- Step 4, the chat template check. Every chat template in the model is found, linted and
  test-rendered in the sandbox. It passes if it is the base model's template, a known
  family's template once whitespace is ignored, or on the approved list
  (`templates.allowlist`). A new template is a warning that needs sign-off, and the report
  shows any text it adds to conversations. A lint finding of a threat, or a render the Jinja
  sandbox blocked, fails the run.
- `known_templates.json`, hashes of chat templates from well-known open model families, and
  `scripts/known-templates.py` to rebuild it.
- Run state records the base models from the model card and each template's verdict.

### Fixed

- The monitor no longer fails a scan when ModelAudit forks worker processes and creates
  their semaphores (`/dev/shm/sem.*`), which it does on larger models. Programs it starts,
  connections and other writes are still findings.

## [0.6.0] - 2026-12-13

### Added

- Step 3, static scans. `lazaret request` now scans the downloaded files in the sandbox, with
  no network and quarantine read-only: strict safetensors header and shard index checks,
  ModelScan, ModelAudit and gguf-radar. Threats fail the run, suspicious results are warnings
  that need sign-off, and a scanner error fails.
- A `coverage` check: every weight file must be read by the checks its format needs. Left-out
  files are scanned by ModelAudit; one that was not scanned is a warning.
- Run state records which checks covered each file and the scanner versions used.

### Changed

- The worker image installs its packages from a hash-locked requirements file, compiles
  bytecode at build time, and turns off scanner telemetry. Rebuild it with
  `lazaret sandbox build`.
- The monitor allows a loopback bind to port 0 (an IPv6 support probe) and, for scanners,
  `uname -p`. Process creation is a finding only beyond the allowed programs.

## [0.5.0] - 2026-12-13

### Added

- Monitoring inside sandbox containers. Worker containers run on a `runsc-monitor` gVisor
  runtime that reports programs started, processes, sockets, connections and file opens to
  Lazaret. A new `activity` check fails the download if the worker starts a program, creates
  a process, connects anywhere but the proxy, writes outside quarantine or reads secrets.
- The `sandbox` check now also fails if the monitor did not see the self-test's own probes,
  so monitoring that is off or broken blocks the run.

### Changed

- `scripts/setup-wsl-sandbox.sh` also installs the trace config and registers the
  `runsc-monitor` runtime. Run it again after upgrading.

## [0.4.0] - 2026-12-13

### Added

- Download step, run by `lazaret request` after resolve. Files are fetched into
  `runs/<run_id>/quarantine` inside a Docker container under gVisor, through a proxy that
  only reaches Hugging Face. The host then checks every file against the Hub's hashes at the
  pinned commit, checks that nothing else was written, and fails the run if the proxy refused
  any connection.
- A sandbox self-test at the start of each sandboxed step: gVisor, non-root, no secrets,
  read-only root, no direct route out, and the proxy reaching only Hugging Face. Missing
  Docker or gVisor is a failed check, never a fallback to the host.
- Gated and private models: the host gets short-lived signed links, so `HF_TOKEN` never
  enters the sandbox. Small files without a signed link are fetched by the host as bytes.
- `lazaret sandbox build` and `lazaret sandbox check`, `scripts/setup-wsl-sandbox.sh`, and
  `scan` and `sandbox` config sections.

### Changed

- Left-out files (other runtimes' copies of the weights) are now downloaded so the scan step
  can check them, when `scan.left_out_files` is on and they are under
  `scan.left_out_max_gb`. They are still never promoted.

## [0.3.0] - 2026-12-13

### Added

- Resolve and pin step, run by `lazaret request`. Using Hub metadata only, it pins the
  revision to a commit and checks access, the author, the license, file formats and remote
  code.
- A `warning` result for findings that are suspicious but not necessarily wrong, such as a
  new account, a name that looks like a well-known org, or remote code. Warnings show in
  yellow, do not stop the run, and block promotion until an approver signs off.
- `policy.recent_days` (default 30): accounts, namespaces and repos newer than this get a
  warning.
- Copies of the weights in other runtimes' formats (ONNX, TF Lite, Keras, Flax, CoreML,
  OpenVINO and others) are left out of the run and listed in it. They are never downloaded or
  promoted. Any other file Lazaret does not recognize still fails the run.

## [0.2.0] - 2026-12-13

### Added

- `lazaret` command with `config`, `request` and `status`, each with `--json`. `checks`,
  `approve`, `reject` and `verify` are listed but not built yet.
- Config loading from `lazaret.yaml`, with secrets read only from the environment or `.env`.
  A key or value in the YAML that looks like a secret is refused. See `lazaret.example.yaml`.
- Run state saved as JSON per run in `runs/<run-id>/run.json`, recording the mode and every
  skipped step. Steps can only be skipped in testing mode, and testing runs are never
  promotable.

## [0.1.0] - 2026-12-13

### Added

- Project scaffold: `lazaret_ml` package skeleton, tox, pre-commit, CI, and a release workflow
  that tags each merged PR and publishes `lazaret-ml` to PyPI with trusted publishing and
  attestations.
