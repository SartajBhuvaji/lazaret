# Checking the GPU host monitor on a real GPU

The tests cover the host monitor with a fake machine. This runbook checks it on a real
rented GPU: that `bpftrace` installs and starts, that it sees the serving container, and
that a clean model's programs pass. One run on the smallest GPU a provider offers is
enough, about 20 minutes.

Remote GPU serving uses the disposable VM as its isolation boundary. The
GPU container shares that VM's kernel and driver and does not use gVisor.
The activity check compares full executable paths against expected names
and image directories. It does not verify individual binary hashes. The
in-container watcher samples arguments for context. Short-lived processes
may appear only in the host's executable-path log.

## Before you start

Use a rented GPU provider for untrusted models. Each attempt, including a retry
of the same run, provisions a fresh VM. Lazaret requests its destruction even if
the test fails. Check the teardown result and remove the VM manually if provider
cleanup fails.

Local GPU serving requires explicit trust in the exact model revision. Set
`gpu_test.provider: local` and add an `org/model@<40-character commit SHA>` entry
to `gpu_test.trusted_local_revisions` for each independently trusted revision.
New revisions need their own entries.

For a disposable GPU VM, set `gpu_test.restrict_node_egress: true` to try
the node firewall. Bootstrap can install packages and pull the pinned image.
After staging, Lazaret applies an [nftables policy](https://www.netfilter.org/projects/nftables/manpage.html)
for IPv4 and IPv6, allowing loopback and replies to inbound SSH on port 22.
It drops forwarded packets and other outbound traffic. The serving container
still uses Docker's no-network mode. Lazaret checks the policy over a fresh SSH
connection before starting the container. If installation or confirmation fails,
the run stops and provider teardown still runs.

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
   lazaret gpu-test <run-id> --json > gpu.json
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

4. Check `teardown` passed, so the machine is gone. If not, destroy it by hand in the
   provider's console.

The provider, GPU and minutes go to `runs/gpu_sessions.jsonl` automatically. Do not copy
them into the PR, the results or the changelog.
