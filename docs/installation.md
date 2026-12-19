# Validate a release and rehearse rollback

[All guides](README.md)

Use this check before moving a deployment between two published releases.
It uses two disposable Python environments, a local bucket and a generated
GGUF file. It does not read your run directory or change your installation.

## Run the check

Use Linux or WSL2 with Python 3.11 through 3.13, uv, OpenSSL, Cosign and a
working [Docker and gVisor sandbox](sandbox.md). Use a Linux filesystem for
temporary storage. Allow enough space for two worker images and their layers.
Run from a checkout with no production credentials in the environment.

```bash
python3 -I scripts/validate_install.py 0.68.1 0.69.0
```

The first argument is the release to roll back to. The second must be newer.
The script installs the published wheels with the `promote` extra, checks
dependencies and the installed command version, and reads the worker pin from
each installation. Before starting each worker, it verifies the image with
Cosign against this repository's release workflow on main and the GitHub
Actions issuer. Docker pulls by digest. A missing pin, failed signature or
failed sandbox self-test stops the run.

The Hub client serves one generated GGUF through the small gated-file path.
The request uses the installed CLI and real sandbox for scanning and rebuilding.
Only two routine warnings are expected. The fixture has no base model, and
the GPU loader cannot run GGUF. Any other warning stops the rehearsal before
approval. The sandbox connectivity probe still contacts the Hub. The script
does not rent a GPU or publish a model to a remote service.

## What to expect

1. A request on the older release stops for review. The script records hashes
   of all saved files, upgrades that environment in place, and checks that the
   run still needs review and its files did not change.
2. The upgraded CLI approves the two routine warnings and promotes the model.
   A separate clean installation verifies the signed result and run ID.
3. The clean installation creates and rejects another run. The script reinstalls
   the older wheel in the upgraded environment, checks the original worker pin,
   verifies the promoted model again and checks the rejection. Reading the runs
   must preserve the saved files byte for byte. A promotion attempt on the
   rejected run must still fail.

Success ends with `Rollback preserved publication and rejection`. The temporary
environments, signing key, run state and local bucket are removed on normal
exit. Docker and uv keep their caches. If the process is killed, inspect the
specific `lazaret-install-*` directory under the system temporary directory
before removing it. It can contain a disposable signing key.

## Before changing a deployment

Pause writers and back up the run directory, decision logs, configuration
and corresponding state key together. Keep the previous wheel and worker
digest. Test against a copy of your state before switching traffic. If a
rollback cannot read the newer state, stop and reconcile any later decisions
and publication records before restoring a backup. Never discard a rejection
or overwrite a published revision to make a rollback succeed.

This rehearsal changes the application wheel in place. Dependencies can
remain at newer compatible versions. It does not restore an entire system
image or validate every older run format.

## Tested release pair

The following checks passed on Ubuntu 24.04.4 under WSL2 on x86-64 with
Python 3.12.3, uv 0.11.7, Docker Engine 29.10.2, gVisor release-20261207.4
and Cosign 3.1.7.

| Installation | Result |
| --- | --- |
| Clean 0.68.1 | Dependencies, worker signature, sandbox self-test and request passed |
| Clean 0.69.0 | Dependencies, worker signature, sandbox self-test, verification and a second request passed |
| 0.68.1 to 0.69.0 | Existing run opened unchanged, then approved, signed and published |
| 0.69.0 back to 0.68.1 | Original worker pin restored, published model verified and rejected run still blocked |

The two published wheels pinned these worker SHA-256 digests.

| Wheel | Worker digest |
| --- | --- |
| 0.68.1 | `2c2eaf2982c3dea39774ebbd7f09252c054dab0231b556071575d09cb68b49bc` |
| 0.69.0 | `b61cea6f0d36e8b62cfad56be9c4ea8f8b0abcd40c41b95a13624486debc0a81` |
