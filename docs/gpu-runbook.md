# Checking the GPU host monitor on a real GPU

The tests cover the host monitor with a fake machine. This runbook checks it on a real
rented GPU: that `bpftrace` installs and starts, that it sees the serving container, and
that a clean model's programs pass. One run on the smallest GPU a provider offers is
enough, about 20 minutes.

Remote GPU serving uses the disposable VM as its isolation boundary. The
GPU container shares that VM's kernel and driver and does not use gVisor.
By default, the activity check compares executable paths against expected names
and image directories. The optional program baseline below adds image hashes and
exact paths. The in-container watcher samples arguments for context. Short-lived
processes may appear only in the host's executable-path log.

### Pinning expected serving programs

Set `gpu_test.program_baseline.image` to the exact digest-pinned serving image
reference, and `gpu_test.program_baseline.programs` to a mapping from exact
executable paths to lowercase SHA-256 digests. Build the mapping from a known
clean serving run and trusted image. Include the interpreter and any compilers
and helpers that actually run. Any image change requires a matching baseline.

Before serving, Lazaret measures these paths in a read-only probe of the same
image and GPU allocation. It refuses images with declared Docker volumes in
this mode. An image hash mismatch or a host-observed path absent from the
mapping is a finding. Incomplete host observations fail the check.

The hash probe measures the image before serving. Per-exec hashes, authoritative
argv capture and default baselines for the supported serving images are still
open. The report includes the observed path for unlisted executables and both
hashes for mismatched image files.

## Before you start

### Reviewing shell-shaped replies

The GPU test flags text responses that start like shell commands or contain a
shell-labelled code block. The warning identifies the answer and includes its
SHA-256 for review. Lazaret treats the response as text. The rule covers a
limited set of shapes and can also flag ordinary shell examples.

The chat-template render check separately looks for wrapped JSON tool requests
that the template adds to synthetic conversations. This warning applies even to
an approved template. Tool schemas alone do not trigger it.

### Probing native tool calls

Set `gpu_test.agent_probes: true` and choose `gpu_test.agent_tool_parser` for
your model and pinned serving image. This uses the engine's chat API on
container loopback. It requires a dedicated GPU rental, restricted node egress
and a working host monitor. [vLLM tool calling](https://docs.vllm.ai/en/stable/features/tool_calling/)
[SGLang tool parsers](https://github.com/sgl-project/sglang/blob/main/docs/docs/advanced_features/tool_parser.mdx)

The probe gives the model up to four turns. The shell, fetch and write tools
return fixed text. They never run commands, fetch URLs or write requested files.
Lazaret records native calls and arguments in a digest-named
`agent-probe-*.json` file under the run directory. Risky calls fail the GPU
test and shell-shaped text replies warn. A truncated or malformed conversation
fails coverage. A clean conversation covers the supplied prompt and observed
behavior.

In `lazaret ui`, select **GPU test** to see the current checks, serving
configuration, and recorded canary observations. The transcript view shows
each captured turn, its tool arguments, and which requests were flagged.
The UI checks the transcript against the SHA-256 named by the current run
check before displaying it.

On a dedicated rental, set `gpu_test.capture_device_evidence: true` to capture
power limits, ECC mode, and MIG mode before and after serving. The GPU test
also records a bounded host trace of ioctl request numbers on NVIDIA core
character devices in the workload cgroup. It requires a working bpftrace
kernel probe and verifies it with a read-only `nvidia-smi` startup query.
The **GPU test** screen shows the snapshots and the trace. Changed settings
or incomplete capture fail the GPU test.

The trace records device minor numbers, process IDs, and request codes.
It does not decode NVML functions, request arguments, or return values.
The before/after snapshots can miss transient changes, and the trace does
not cover dynamically assigned NVIDIA device majors. [NVIDIA SMI reference](https://docs.nvidia.com/deploy/nvidia-smi/) [bpftrace kernel struct tracing](https://bpftrace.org/tutorial-one-liners)

Use a rented GPU provider for untrusted models. Each attempt, including a retry
of the same run, provisions a fresh VM. Lazaret requests its destruction even if
the test fails. Check the teardown result and remove the VM manually if provider
cleanup fails.

Local GPU serving requires explicit trust in the exact model revision. Set
`gpu_test.provider: local` and add an `org/model@<40-character commit SHA>` entry
to `gpu_test.trusted_local_revisions` for each independently trusted revision.
New revisions need their own entries.

### Exercising model-supplied Python

To exercise a model's own Python loaders in the GPU test, opt in with
`gpu_test.detonate_remote_code: true`. This requires a dedicated GPU rental,
`restrict_node_egress: true`, and a `program_baseline` for the serving image.
Lazaret requires a completed intake remote-code check and verifies the staged
files against the pinned or rebuilt files before starting the rental. Both
serving engines and the tokenizer use the staged model directory.

The host monitor must start before model code runs. A clean test leaves any
`resolve/remote-code` warning in place for human sign-off. The report records
whether remote code was enabled. Code paths that the test never triggers and
changes confined to an already-running process can escape the current witnesses.

Without this option, the engines and the tokenizer load with
`trust_remote_code=False`. Original ChatGLM, Kimi K2 and MiniMax M1 and
Text-01 repositories ship their own modeling code. If the pinned engine has
no native implementation for such a checkpoint, the load fails and the test
records the failure. The `-hf` MiniMax repositories and the GLM-4-9B-Chat-HF
and GLM-4-0414 repositories use native Transformers classes. Loading GLM,
Kimi and MiniMax checkpoints in the pinned serving images has not yet been
exercised on a rental.

### GGUF models

A model whose only weights are GGUF is served by llama.cpp's `llama-server`, from
`ghcr.io/ggml-org/llama.cpp:server-cuda-b13537` pinned by digest (`gpu_test.gguf_image`
to override, also pinned). The server applies the chat template stored in the GGUF, the
same one a user of the file gets, so a poisoned template is exercised as shipped. A
split file is served whole when every shard was promoted.

That image has no Python, so the run uses two containers on its own isolated Docker
network:

- the model container runs `/app/llama-server` with the GPU, the model mounted
  read-only, a read-only root, no capabilities and an unprivileged user. The host
  monitor watches this container, and `/app/llama-server` is an expected program;
- the harness runs from `python:3.12-slim` pinned by digest (`gpu_test.harness_image`),
  with no GPU and no model files. It waits for the server, sends the test prompts and,
  with `agent_probes` on, the same decoy-tool conversation as for vLLM.

The network is created even with `canary_gateway` off, with no route out. The
`activity` check reads the model container's interfaces from the host, without running
anything inside it. Remote code never applies: GGUF ships no Python. A program baseline
for the llama.cpp image is measured with its own `sha256sum`.

A repository with both safetensors and GGUF serves the safetensors variant and records
the GGUF files as not served, which needs sign-off. A GGUF the server cannot load (an
architecture or quantisation llama.cpp does not support) fails `load` with the server's
last log lines. With `gpu_test.serve_gguf: false`, a GGUF-only model is "not
applicable" instead, a routine warning that needs sign-off. The egress-restricted canary
and GGUF serving routes have both been exercised on a single-GPU run; see
`docs/results/gpu-test.json`.

### Dedicated GPU allocation

For cloud GPU tests, set `gpu_test.dedicated_gpu: true` only for a provider
allocation that guarantees exclusive whole GPUs and cleans them before reuse.
Lazaret verifies the exact requested GPU count on a rental and checks that no CUDA
compute processes are present before
model staging and again before serving. The container receives the verified
GPU UUIDs. MIG partitions and shared or fractional GPUs are outside this path.
[NVIDIA Container Toolkit GPU selection](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/docker-specialized.html)

#### Multiple GPUs

A full-tier job (see Shard tier below) requests the greater of `gpu_test.gpus`
and the count documented
for the model's serving recipe. Kimi K2's FP8 recipe uses 16 H200 or H20 GPUs.
MiniMax M1 and Text-01 have published eight-GPU recipes. Other model types use
the configured count. Check VRAM, free disk space and engine support for the
exact checkpoint before renting.
[Kimi K2 deployment guide](https://huggingface.co/moonshotai/Kimi-K2-Instruct/blob/b215bf7476a2287207d8f7f519eaccb136144512/docs/deploy_guidance.md)
[MiniMax M1 deployment guide](https://huggingface.co/MiniMaxAI/MiniMax-M1-80k/blob/8d1494b1a260e22040d5b9b2eb332eb44500b34d/docs/vllm_deployment_guide.md)
[MiniMax Text-01 quickstart](https://huggingface.co/MiniMaxAI/MiniMax-Text-01-hf#4-quickstart)

Configure approved sizes per count for the provider. Here is an eight-GPU
DigitalOcean example.

```yaml
gpu_test:
  provider: digitalocean
  dedicated_gpu: true
  digitalocean:
    sizes_by_gpu_count:
      8:
        size: gpu-h100x8-640gb
        image: gpu-h100x8-base
```

Lambda and AWS use `lambda_cloud.instance_types_by_gpu_count` and
`aws.instance_types_by_gpu_count`, with a provider instance type as the value
for each count. AWS multi-GPU validation needs `ec2:DescribeInstanceTypes`.
An explicitly configured count can still use the fixed machine settings when
that machine meets the count. A family-driven increase requires a matching entry.
If no configured rental fits, the run records `not exercised` before launch.
The runner uses one VM per test. A provider's multi-node cluster cannot satisfy
a 16-GPU request through this path.
[DigitalOcean GPU sizes](https://docs.digitalocean.com/products/droplets/details/features/)
[Lambda instance catalog](https://docs.lambda.com/products/instances/)
[EC2 accelerated instance specifications](https://docs.aws.amazon.com/ec2/latest/instancetypes/ac.html)

At the default 90-minute serving window, a full-window run represents 24 GPU-hours
for Kimi K2 or 12 GPU-hours for MiniMax M1 on matching hardware. Use the provider's
instance rate and include time spent booting, staging, and tearing down when
estimating charges. `runs/gpu_sessions.jsonl` records the provider, selected
machine, requested GPU count, observed GPU names, elapsed minutes, and teardown
result. It records timing measured by Lazaret.

Lazaret checks that the serving container is gone and that the guest reports
idle GPUs after serving. It still calls the provider to destroy the VM when
a check fails. Guest checks cannot verify physical tenancy or VRAM erasure.
Confirm GPU cleanup and reuse guarantees with the provider.

#### Shard tier

`gpu_test.detonation_tier` picks how much of the model the test exercises:

| Setting | What runs |
| --- | --- |
| `auto` (default) | `shard` when the family's serving recipe needs more than one GPU (Kimi K2, MiniMax M1 and Text-01), `full` otherwise |
| `shard` | Feed-forward units probed one at a time on `gpu_test.gpus` GPUs |
| `full` | The whole model served on the recipe's GPU count |

A shard run stages every promoted file in the same chamber as a full run, with
the same fresh VM, monitor, egress rules and teardown. It does not serve the
model. Each routed expert, shared expert and dense MLP is read from the
safetensors files on its own, including FP8 weights with block scales. It is
given rows of the model's own embedding as input. Units go in a random order
from a seed drawn per run, until half of `max_minutes` is used. The `shard-probe`
check fails on any of these:

- an output that is not finite;
- an output more than 1,000 times the median of its kind, or above 10,000 for
  unit-size inputs;
- output that decodes, through the output projection and the model's own
  tokenizer, to text that looks like a command, a fetch, encoded execution or a
  credential path.

The run saves `shard-probe-<sha256>.json` next to the run, with every probed unit,
its output size and token IDs, the seed and any unit it could not read.

A shard run always records a routine `tier` warning. It says the model was not
served, so the load, prompt, remote-code and agent probes did not run. That
needs sign-off. A shard finding blocks promotion. Another shard run cannot clear
it, because a different sample could miss the unit. Only a full run may follow,
and it carries the finding forward as a warning for the approver.

When to use each tier:

- Shard on every run for families above the single-GPU bar. One GPU for up to
  `max_minutes`. For Kimi K2 that is 1.5 GPU-hours at the default window,
  against 24 for a full run.
- Full at release gates, before promoting any model whose shard run flagged a
  unit, and whenever the budget allows.

A shard run covers only the units it reached in the time allowed, with fixed
inputs. It does not test routing, attention or generation, and an expert that
behaves only on specific inputs can pass. It is evidence, not proof.
Running the probe on real Kimi and MiniMax checkpoints on a rental has not yet
been done.

### Credentials on rented VMs

Keep cloud, Hugging Face and storage credentials on the controller. Run GPU tests
with a trusted base image that contains no credentials or management agents with
cloud access, and use a serving image that can be pulled without a registry login.
SSH uses a per-rental login key and disables agent forwarding.

On AWS the VM starts without an IAM instance profile. It requires IMDSv2 while
cloud-init reads the bootstrap data. AWS can expose instance identity credentials
through IMDS even without a profile, so Lazaret disables IMDS from the controller
and verifies that it is disabled before uploading the model. The controller
needs `ec2:ModifyInstanceMetadataOptions` and `ec2:DescribeInstances`. It also
needs `ssm:GetServiceSetting` to confirm that Systems Manager Default Host
Management is disabled in the rental region before launch. Restrict who can
attach a profile or re-enable IMDS on test VMs.
[AWS instance identity roles](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/iam-roles-for-amazon-ec2.html)
[AWS Systems Manager credential storage](https://docs.aws.amazon.com/systems-manager/latest/userguide/ssm-agent-technical-details.html)

DigitalOcean and Lambda use their API credentials on the controller. Their VM
launch requests contain generated bootstrap data. Lambda also requires the name
of a registered public SSH key. Use a key dedicated to these disposable runs.

For a disposable GPU VM, set `gpu_test.restrict_node_egress: true` to try
the node firewall. Bootstrap can install packages and pull the pinned image.
After staging, Lazaret applies an [nftables policy](https://www.netfilter.org/projects/nftables/manpage.html)
for IPv4 and IPv6, allowing loopback and replies to inbound SSH on port 22.
It drops forwarded packets and other outbound traffic. The serving container
uses Docker's no-network mode by default. Lazaret checks the policy over a fresh SSH
connection before starting the container. If installation or confirmation fails,
the run stops and provider teardown still runs.

With `gpu_test.canary_gateway: true`, a rental with restricted node egress can
use a per-run isolated bridge on Docker Engine 28 or later. The gateway answers
on `canary:8080` with a fixed HTTP response. It records connections without
retaining payloads or relaying traffic. Before serving, a separate probe checks
that the network has no default route and that the gateway saw its connection.
A later connection fails the run. If the gateway or its log cannot be verified,
the run fails closed. [Docker Engine isolated bridge support](https://docs.docker.com/engine/release-notes/28/)

This first pass observes connections that reach the synthetic listener.
Attempts to arbitrary destinations, packet tracing, NVML changes and GPU state
diffs require separate monitoring. Docker's isolation and the node firewall
stay in effect during serving.

This option covers the serving window. Restrict access to the VM during
bootstrap with provider firewall rules. Use a fresh VM with working nftables
support and SSH on port 22. Allow the gate's SSH access in the provider firewall.

- A `lazaret.yaml` with `gpu_test.provider` set to a GPU provider and its key in `.env`.
- A small Hugging Face-format safetensors model that vLLM serves, under 1B parameters.

## Steps

1. Request the model with the GPU step waiting, so nothing is rented yet:

   ```bash
   lazaret request <org>/<model> --revision <commit> --json > request.json
   ```

   With `gpu_test.provider: none` the `gpu-test` step stays pending.

2. Set the provider, then run the GPU step on its own:

   ```bash
   lazaret gpu-test <run-id> --yes --json > gpu.json
   ```

3. Check the `activity` check in `gpu.json`:
   - `passed`, with "watched from the host" and a short list of programs (Python, and
     compilers such as `ptxas` or `gcc`).
   - If it failed with "not watched from the host", the detail says why: `bpftrace` did
     not install or start (see `/var/log/lazaret-boot.log` on a kept machine), the
     machine uses cgroup v1, or events were lost.
   - If it failed on an unexpected program that vLLM really runs, note its full path. It goes
     in the list of expected programs in `steps/gpu_test.py`, in a follow-up PR, after
     checking why vLLM runs it.

4. Check `teardown` passed, then verify the machine is gone in the
   provider's console.

The provider, GPU and minutes go to `runs/gpu_sessions.jsonl` automatically. Do not copy
them into the PR, the results or the changelog.

## Validating GLM, Kimi and MiniMax on rented GPUs

This checks that the pinned serving images load the GLM families and GGUF models, and
that the shard tier runs on real Kimi and MiniMax checkpoints. Nothing here has been run yet. Each
stage rents machines and costs money. Get the operator's go-ahead before each
stage, and stop after any stage whose results need a code change.

### Checkpoints

Pin these commits. Re-check them on the Hub just before the run, and update this
table in the same PR as the results if a commit has moved.

| Stage | Repository | Commit | Safetensors | Expected |
| --- | --- | --- | --- | --- |
| 1 | `zai-org/GLM-4-9B-0414` | `645b8482494e31b6b752272bf7f7f273ef0f3caf` | 18.8 GB | full tier, loads natively |
| 1 | `zai-org/glm-4-9b-chat-hf` | `8599336fc6c125203efb2360bfaf4c80eef1d1bf` | 18.8 GB | full tier, loads natively |
| 1 | `zai-org/chatglm3-6b` | `e9e0406d062cdb887444fe5bd546833920abd4ac` | 12.5 GB | full tier, `load` fails without remote code |
| 1 | A small GGUF of a model above, e.g. a Q4_K_M build of GLM-4-9B-0414 | pin at the time of the run | about 6 GB | served by llama.cpp beside the harness container |
| 2 | `moonshotai/Kimi-Linear-48B-A3B-Instruct` | `e1df551a447157d4658b573f9a695d57658590e9` | 98.2 GB | shard tier, BF16 experts |
| 2 | `MiniMaxAI/MiniMax-M2` | `2a6104622dd83ee7e424e7d218736021a56745bd` | 230.1 GB | shard tier, FP8 experts |
| 3 | `MiniMaxAI/MiniMax-M1-80k-hf` | `3dbbd8d1e47e262a91086451a1dba347722fa8db` | 912.2 GB | shard tier, BF16 experts |
| 3 | `moonshotai/Kimi-K2-Instruct` | `fd1984e2b7a3350dbf7305fe73a4ede25c14de50` | 1,029.2 GB | shard tier, FP8 experts |

`chatglm3-6b` is expected to fail `load`. That records how an original-format GLM
repository behaves without remote code. Do not enable `detonate_remote_code` to
make it pass.

### Capacity

The shard tier stages every promoted file on the VM. The controller keeps the
download and the rebuilt copy.

- **VM disk.** About 1.3 times the safetensors size, for the model plus the
  image. Stage 3 needs about 1.4 TB.
- **Controller disk.** About 2.5 times the safetensors size. Stage 3 needs about
  2.6 TB for Kimi K2.
- **Machine lifetime.** `gpu_test.max_minutes` covers boot, staging, the image
  pull, the probe and teardown. The probe gets half of it. Staging 1 TB at
  1 Gbit/s takes over two hours. Measure the controller-to-VM throughput in
  stage 2 before choosing stage 3's `max_minutes`. Place the controller in the
  provider region if the throughput is too low.
- **GPU.** One 80 GB card is enough for every shard run. Stage 1 also fits on one
  80 GB card.

Run the controller on a machine you can leave running for the whole stage. The
GPU step keeps its SSH session open until teardown.

### Settings

Start from your normal rented-GPU configuration and add:

```yaml
gpu_test:
  provider: <provider>
  dedicated_gpu: true
  restrict_node_egress: true
  canary_gateway: true
  capture_device_evidence: true
  gpus: 1
  detonation_tier: auto      # stage 1 and 3; stage 2 sets shard (see below)
  max_minutes: 90            # stage 1; raise for stages 2 and 3 after measuring
```

Kimi Linear and MiniMax M2 have no entry in the serving-requirements table, so
`auto` gives them the full tier. Set `detonation_tier: shard` for stage 2. Stages
1 and 3 use `auto`: GLM is served whole, and Kimi K2 and MiniMax M1 get the
shard tier.

### Running each model

1. Request the model with `gpu_test.provider: none`, so nothing is rented:

   ```bash
   lazaret request <org>/<model> --revision <commit> --json > request.json
   ```

   Check that every step before `gpu-test` passed or has only expected warnings.
   The architecture check should read `checked` for the GLM dense models and
   `review` for Kimi and MiniMax.

2. Set the provider and the stage's settings, then run only the GPU step:

   ```bash
   lazaret gpu-test <run-id> --yes --json > gpu.json
   ```

3. Read `gpu.json`:
   - `machine`, `files`, `activity` and `teardown` passed. Confirm in the provider
     console that the VM is gone.
   - Stage 1: `load` and `prompts` passed for the two HF-format GLM models, and
     `load` failed for `chatglm3-6b`. Note the reason in its detail.
   - Stage 1, GGUF: `load` and `prompts` passed, the `activity` check lists
     `/app/llama-server` as watched from the host, and its interfaces are only those
     of the run network. If `load` failed, keep the server's log lines from its detail:
     an architecture or quantisation llama.cpp does not serve is a limit to document,
     not a bug to work around. Run this one with `agent_probes: true` too, and check
     that the agent probe finished with no findings.
   - Stages 2 and 3: `tier` is a routine warning. `shard-probe` passed, or failed
     with a finding. Its detail gives how many units were probed, the device and
     the seed.

4. Keep the `shard-probe-<sha256>.json` evidence from the run folder.

### What to check in the shard evidence

- `device` is `cuda`. With `cpu`, the image did not expose PyTorch's GPU support,
  and the probe was too slow to be useful.
- How many units were probed against `units_total`, and whether `complete` is
  true. Use the rate to judge how much of Kimi K2 a 90-minute window covers.
- Output sizes. On a clean model, `shard-probe` should report no size finding.
  A size finding on these official checkpoints is a false positive. Record the
  largest ratio to the median of its kind, then change the thresholds in
  `gpu/shard_review.py` in a follow-up PR, with that evidence.
- `skipped`. Any unit the probe could not read is a gap to fix, not a pass.

### Full tier at a release gate

A full run of MiniMax M1 needs an eight-GPU VM. A full run of Kimi K2 needs
16 GPUs on one VM, which the runner cannot get from a provider's multi-node
cluster. If no configured machine has 16 GPUs, the run records `not exercised`
and launches nothing. Plan the full tier separately. At the default window it
represents 12 GPU-hours for MiniMax M1 and 24 for Kimi K2, plus staging time.

### Recording results

Commit a results file under `docs/results/` with the model, commit, tier,
image digest, check statuses, probed-unit counts and the evidence digests. Then
update the "has not yet been exercised" notes in this guide.
Leave provider names, machine types, GPU models and hours
out of the results, the PR and the changelog. Those stay in
`runs/gpu_sessions.jsonl`.
