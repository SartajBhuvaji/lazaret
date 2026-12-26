# Sandbox setup and data flow

[All guides](README.md)

Run the setup commands from a checkout of the [repository](https://github.com/SartajBhuvaji/lazaret). See [Getting started](getting-started.md) for installation and configuration.

## Running the sandbox

This needs Linux. On Windows, use WSL2 with Ubuntu and run Lazaret inside it:

```bash
bash scripts/setup-wsl-sandbox.sh   # Docker Engine, gVisor and monitoring; asks for sudo
lazaret sandbox pull                # the worker image for this release, from ghcr.io
lazaret sandbox check               # start a sandbox and run its self-test
```

Each release builds the worker image from the tagged code, pushes it to
`ghcr.io/sartajbhuvaji/lazaret-worker`, and signs it with Sigstore as the release
workflow. The package records the image's digest, so `lazaret sandbox pull` gets exactly
that image and Docker checks the bytes against the digest. To check the signature too:

```bash
cosign verify ghcr.io/sartajbhuvaji/lazaret-worker@sha256:<digest> \
  --certificate-identity-regexp '^https://github.com/SartajBhuvaji/lazaret/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

From a source checkout there is no published image: run `lazaret sandbox build` instead,
and leave `sandbox.image` unset to use it. A `sandbox.image` you set must be pinned by
digest (`name@sha256:...`). Either way, each task checks the image and starts its
containers from that image id, so a tag moved in between changes nothing, and the full
id is recorded in every step's sandbox check and in the provenance.

The release workflow pins every GitHub Action to a commit, and builds the worker image
and the PyPI files from `.github/build-requirements.txt`, which pins the build backend,
the build tools and Lazaret's own dependencies by hash.

### On a remote machine

With `sandbox.provider` set to `digitalocean` or `aws`, the sandbox runs on a fresh
cloud machine instead of this one, so untrusted files never reach this machine's kernel.
The first sandboxed task of a command creates the machine; the command requests deletion when
it exits, including on handled errors. If deletion fails, the command reports the machine ID.

- The machine's boot script installs Docker, gVisor and the monitored runtime, the same
  sandbox as `scripts/setup-wsl-sandbox.sh` with DirectFS off. gVisor is one pinned
  release, downloaded from gVisor's package pool and checked by SHA-256 before it is
  installed, never whatever the release channel has that day. It schedules a shutdown after
  `sandbox.max_minutes` (240 by default).
- It runs the published worker image, pinned by digest, which it pulls from ghcr.io. A
  source checkout must set `sandbox.image` to an image pinned by digest.
- It gets no secrets. Lazaret copies its own code to it and drives its sandbox over SSH,
  checking the host key it handed out at boot.
- The quarantine is kept on both sides: new or changed files go up before each task, and
  come back after a writable one, each checked against the SHA-256 the machine reported.
  Promotion still runs on this machine, so the model's bytes come back here.
- `digitalocean` needs `DIGITALOCEAN_TOKEN` and `pip install lazaret-ml[digitalocean]`
  (default size `s-4vcpu-8gb`, Ubuntu 24.04). `aws` uses this machine's AWS
  credentials and `pip install lazaret-ml[aws]`, and needs `sandbox.aws.security_group_id`
  (default `m7i.xlarge`, Ubuntu 24.04, 100 GB disk).

These are ordinary VMs, each with its own kernel under the provider's hypervisor; size
them for the model, since the weight diff downloads its base model too. The provider,
size and minutes go to `runs/gpu_sessions.jsonl`, not to run state.

## Recover an interrupted cloud sandbox

If the controlling process is killed or its host loses power, the machine can
outlive the command. The guest shutdown timer alone does not delete a Droplet.
Use the original host, runs directory, cloud account and region. Copy the full
name from the first command.

```sh
lazaret sandbox list
lazaret sandbox status NAME
lazaret sandbox cleanup NAME
lazaret sandbox cleanup NAME --execute
```

All three commands accept `--json`. The list reads local records without cloud
credentials. It only covers CPU cloud sandboxes created by this CLI since the
recovery feature was installed. It excludes GPU tests, local Docker jobs and
machines created elsewhere. Elapsed time and estimated expiry use the local
start time and `sandbox.max_minutes`. Expiry never authorizes deletion.

- **active** means the rental is locked. Leave the job running. Cleanup refuses
  a locked record even after expiry.
- **interrupted** means the lock is free. Check the provider, region, machine ID
  and cloud state with `status`. Cleanup previews the same lookup. With
  `--execute` it checks again under lock and requests deletion of that one machine.
  Check the provider console to confirm deletion. The command removes the record
  when the provider accepts the request. It leaves local run files intact.
- **not-found** means no match is visible. Verify credentials and region, then
  retry after the provider has updated. **invalid** means a damaged record or
  missing lock. Inspect the provider console before removing stale records manually.

Keep `runs/.sandbox-rentals/` private and on a local filesystem that supports
file locking. Do not edit or copy live records. Lazaret saves a random name
before provisioning and adds the machine ID when the provider responds. If the
response is lost it can still locate a unique machine by exact name, region
and provider tags. A mismatched ID, ambiguous lookup or failed delete leaves
the record in place. Recovery needs permission to list Droplets or describe
EC2 instances, and to delete or terminate them for `--execute`.

## Isolation and monitoring

Malicious GGUF uploads have used embedded content and chat-template changes
together. Use a disposable remote sandbox for models you have yet to review.
[Malspark campaign report](https://malspark.com/blog/malicious-gguf-models-hugging-face/)

The CPU worker runs in a Docker container under
[gVisor](https://gvisor.dev): non-root, read-only root filesystem, no capabilities, no
secrets, and write access to the run's quarantine folder only. Downloads go through a proxy
that only reaches Hugging Face and uses the monitored gVisor runtime. Every other step
has no network. Each sandboxed step starts with a self-test, and if Docker
or gVisor is missing the check fails. Nothing falls back to
running on the host.

By default (`sandbox.provider: local`) the sandbox runs on this machine. gVisor keeps the
model's system calls away from this machine's kernel, but it still runs on that kernel, so
a gVisor escape would land here. For models you do not trust yet, run the sandbox on a
throwaway cloud machine instead (see [On a remote machine](#on-a-remote-machine)): an
escape then lands on a machine with no secrets that is destroyed when the command ends.
`lazaret request` prints a note when it checked a model on this machine.

gVisor must be release-20261130.0 or later, and both runtimes must be registered with
`--directfs=false`; otherwise the sandbox check fails. A chain of four gVisor bugs that
escapes to host root in the default configuration was published in December 2026,
affecting release-20261019.0 to release-20261109.0. With DirectFS off, files are opened
through gVisor's separate gofer process rather than by the sandbox itself, which removes
one link of that chain at some cost to file reads. To update an existing install, re-run
the two `runsc install` lines in `scripts/setup-wsl-sandbox.sh` and restart Docker.

gVisor also reports what happens inside each container to Lazaret: programs started,
processes created, network connections, file opens, and attempts to change user, chroot or
ptrace. Starting any program, connecting anywhere but the proxy, writing outside quarantine,
reading secrets or any of those attempts fails the run. The one program a scanner may start
is the image's own `/usr/bin/uname -p`, checked by path, SHA-256 and command line. Paths are
folded (`..`, `.`, repeated slashes) before they are checked. The self-test's own probes must
show up in that report, so a monitor that sees nothing fails too, and the installed
`gvisor-trace.json` must trace everything this version expects.

When the monitor socket fills, gVisor waits up to about 10 seconds for room, which slows
the sandbox instead of losing events. Any reported loss still fails the scan. For an
existing local sandbox, update `/etc/lazaret/gvisor-trace.json` from
`scripts/gvisor-trace.json` before starting the next scan. Preserve any
custom socket path.

gVisor does not apply `noexec` to a bind mount, so before each container starts, Lazaret
clears the exec bits on every file in quarantine. `/tmp` is a `noexec` tmpfs.

## Data flow

What leaves this machine, and what this machine reads from the model repo itself:

| Where | What | When |
| --- | --- | --- |
| Hugging Face API, from this machine | the model's file listing, card data and config summary; with `HF_TOKEN` for gated and private models | resolve |
| Hugging Face, from this machine | small text files, read as text or JSON and never run: `.py` files (searched for kernel loading), config JSON (`*config.json`, `modules.json`, `adapter_config.json`), and the base model's chat templates | resolve, template |
| Hugging Face, from the sandbox | the files to check, through the egress proxy; gated files through signed links, so the token never enters the sandbox | download |
| Review model provider | the `.py` files at the pinned commit; for private or gated models only with `review_private_source` | resolve |
| GPU machine (rented or local) | the promoted file set, and nothing else; no credentials | GPU test |
| Remote sandbox machine | quarantine, for the CPU steps; no credentials. Destroyed after the rebuild | download to rebuild |
| Trusted bucket | the promoted files, manifest, provenance and signature | promote |

Everything else is parsed only inside the sandbox. The host never loads a model file;
the JSON and text it reads in resolve are size-capped and parsed as data.
