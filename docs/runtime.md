# Rebuild and GPU testing

[All guides](README.md)

The rebuild runs before the GPU test. See the [GPU runbook](gpu-runbook.md) for a live monitor check.

## Rebuild

Every weight file is written again by Lazaret, in a sandbox, under `quarantine/rebuilt/`:

- PyTorch pickle checkpoints become safetensors. They are read with an unpickler that only
  knows the functions PyTorch uses to rebuild tensors, so any other code in the pickle is an
  error rather than something that runs. Both the zip format and the older format from
  before torch 1.6 are read; storage views and bytes after the last storage are refused.
  Training state under a well-known name, such as `optimizer`, `lr_scheduler` or `step`, is
  left out and listed as a note, or needs sign-off if it holds more than 4,096 characters of
  text. Anything else that is not a tensor is refused, including weights nested under
  another name.
  `pytorch_model.bin` becomes `model.safetensors`
  (shards keep their numbering, with a new `model.safetensors.index.json`). Where a folder
  also has safetensors weights, its pickle files are dropped and the safetensors copy is
  used.
- Safetensors files are written again, sorted and packed. Only the `format` metadata key is
  kept. Up to 4,096 characters of other readable metadata is dropped with a note. Longer or
  unreadable metadata, or an unknown `format`, is dropped and needs sign-off.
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

## GPU test

The GPU test loads the model with vLLM or SGLang on a GPU, or llama.cpp for a GGUF model, from exactly the files promotion would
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

### Choosing the machine

With `gpu_test.digitalocean.size: auto`, Lazaret works out how much GPU memory the model
needs and rents the cheapest NVIDIA Droplet from DigitalOcean's current list that has it, in
any region, or only in `region` if you set one. The estimate is the weights plus 10%, the
attention cache for one request at the model's full context (vLLM requires it), and 2 GB for
each GPU, with 90% of a card counted as usable. A model can still fail to load on the machine
picked. If so, set `size` yourself. AMD and spot Droplets are never picked. The other providers
rent the machine named in the config.

`request` and `gpu-test` show the machine and its price and ask before renting it. The yes
given at the start of `request` covers any machine that costs no more by the time the GPU
test runs. Use `--yes` where there is no terminal, as in a script or with `--json`. The web UI
shows the machine in the plan and rents it only if you tick the box.

`gpu_test.max_cost_usd` is a limit on the hourly price times `max_minutes`. A machine above
it is never rented, with or without `--yes`, and neither is one whose price is not known:
only DigitalOcean's prices are looked up. The price is for the time limit. If Lazaret is
killed before it deletes the machine, the provider goes on billing until you delete it.

If you say no, nothing fits, or the limit is too low, nothing is rented and the step waits.
Run `lazaret gpu-test <run-id>` to try again.

A rented machine is created for the run and destroyed afterwards, whatever happens. It gets
no credentials: provider tokens stay on this machine. Lazaret makes two SSH keys for the
session, a login key and the machine's own host key, which it hands over in the boot
config, so the first connection checks a known key. The boot config also schedules a
shutdown after `gpu_test.max_minutes` (90 by default; on AWS the instance then
terminates). The files are hashed on the machine and must match the promoted set exactly,
except for GGUF files beside safetensors weights, which the test does not load.
The default serving images are pinned by digest. A GGUF model is served in two containers, see
[GGUF models](gpu-runbook.md#gguf-models).
The container runs with the GPU, no network, a read-only root
filesystem and the model mounted read-only, with remote code off.

- `machine`: a working GPU. A model with nothing the test can load (no `config.json` and no
  complete GGUF file, or GGUF only with `gpu_test.serve_gguf: false`) is "not applicable", a
  warning that needs sign-off.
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
