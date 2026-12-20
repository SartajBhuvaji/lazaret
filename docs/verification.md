# Verification and rescanning

[All guides](README.md)

Use these commands to check a [promoted model](promotion.md) and its signed records.

## Verify

Before using a promoted model, check it:

```bash
lazaret verify s3://your-bucket/models/org/model/<commit>/ --public-key signing.pub.pem --to ./model
```

It downloads the folder with read-only access and checks the following. The object store
is `storage.provider` and `storage.region` from `lazaret.yaml`, or `--provider` and
`--region`; on AWS it uses the default credentials, on Spaces the `SPACES_*` keys.

- `promoted.json` is there and names this commit. Without it the promotion never finished.
- The folder holds exactly the objects the marker lists, with those hashes.
- The signature verifies against the public key, or against `--identity` and
  `--oidc-issuer` for Sigstore, and covers every file in `model/`, `.gitattributes`
  included. Without these options the signer comes from `signing.public_key_file` or
  `signing.identity` in `lazaret.yaml`; with neither, the check fails as a setup problem.
- The signed manifest names this model and commit, was written by a normal-mode run in
  which every step passed or warned (a step missing from the manifest fails), and lists
  exactly the files in `model/` with their hashes.
- The signed provenance names this repo and commit as its source, was written by a
  normal-mode run, and lists exactly the promoted files with their hashes, plus the
  manifest's hash. Models promoted before 0.26.0 have no provenance and fail this check.

It exits 1 unless every check passes. With `--to`, the verified copy is kept there, and
removed if anything fails.

### Your own policy

The gate decides what it promotes; a consumer can ask for more. Keep a policy file of
your own and pass it with `--policy`; verify then checks the signed manifest against it,
after the signature, as a `policy` check:

```yaml
warnings: routine          # any (default), routine (only checks that could not apply), or none
forbid_warnings: [resolve/remote-code]
min_approvers: 2           # distinct approvers recorded for each warning
signed_approvals: true     # count only approvals whose signature checks against approver_keys
approver_keys:             # your own copy of the approvers' public keys
  ana@example.com: "ed25519:..."
passed_steps: [gpu-test]   # these steps passed, not merely warned
allowed_kinds: [safetensors, data, docs]
status_keys: ["ed25519:..."]   # whose status records (revocation, rescans) count
max_status_age_days: 30        # the newest trusted record must be this recent
require_rescan: [modelscan]    # a trusted rescan of these exact files by these scanners
max_rescan_age_days: 30
```

The policy lives with the consumer, not in the bucket, so nothing promoted can loosen
it. A manifest from before a rule's data was recorded fails that rule.

`signed_approvals` checks each approval itself. The manifest carries every signed
approval's statement and signature; verify checks the signature with the key your policy
holds for that approver, and that the statement names this repo, commit and run, the
approver it is recorded under, the warning it is counted for, and every finding identity
the manifest lists for that warning (a signature over some of them, or others, does not
count). The gate's own `signed: true` is not taken on trust, so `signed_approvals` needs
`approver_keys`.

With `signed_approvals`, every warning needs at least one verified signature even when
`min_approvers` is left at 0; `min_approvers` can raise that. A signature that does not
check, a missing statement or signature, and an approver you hold no key for never
count, and each person counts once per warning. A model with no warnings needs no
approval. A policy whose `min_approvers` is more than the people in `approver_keys` is
refused when it is read, since it could never be met.

### Verifying a deployment's serving stack

Add `serving` to the consumer policy and fill it from your deployment settings.
Use the exact pinned image reference. Set `gpus` to match the GPU count if it
is fixed for the deployment.

```yaml
serving:
  engine: vllm
  image: registry.example.org/serving@sha256:<image-digest>
  platform: linux/amd64
  gpus: 1
  network: none
```

Run `lazaret verify --policy consumer.yaml` before serving the verified files.
The policy requires a passed GPU test over the complete promoted file set. It
checks signed evidence for the engine, pinned image, platform, any required GPU
count, and isolation on a dedicated rental with restricted node egress, a
read-only container root and dropped capabilities. Choose `network: none` to
require a network-disabled test. Choose `canary` to also accept an isolated
canary network. Set `trust_remote_code: true` only if the intended deployment
enables remote code too. Set `tool_call_parser` to the parser your deployment
uses if the GPU test ran the native tool probe. Older bundles without this evidence need a new GPU test and
publication to meet the policy.

Verification compares the deployment settings you supply with the signed
evidence. Your deployment system must use those settings and serve the files
that were verified.

### Revocation and status records

A promoted folder is write-once, so it cannot say later that a model was revoked or
scanned again. Status records do. They sit beside the folder, in
`<org>/<model>/<commit>.status/`, each a small JSON file with a detached Ed25519 signature,
numbered `000001.json`, `000002.json`, ... Each names the manifest digest of the promotion
it is about, so it cannot be moved to another model. Records are written once too: a new
one takes the next free number, the signature goes up before the record, and a number
already taken is never overwritten, so two publishers cannot clobber each other.

```bash
lazaret approver-key --out status.key        # an Ed25519 key pair; give consumers the public key
export LAZARET_STATUS_KEY="$(cat status.key)"
lazaret revoke s3://your-bucket/models/org/model/<commit>/ --reason "leaks a key"
lazaret rescan s3://your-bucket/models/org/model/<commit>/ --record
```

`revoke` and `rescan --record` need write access to the trusted bucket. A revocation is
carried into every later record and cannot be taken back.

`rescan --record` writes the record from the copy it verified and scanned: the manifest
digest and file hashes in it are those of the bytes it checked, and the model is not
downloaded a second time. A folder that does not verify gets no rescan record. Each check
is recorded by its reason code: a finding, or a rule today's gate would refuse the model
by, is `finding`; a check that did not finish, could not run or was not run is `error`.
`revoke` has no verified copy to go by, since it must also work on a model that no longer
verifies, so it hashes the folder as it is. A status folder that does not exist yet holds
no records; one that cannot be listed or read is an error, and nothing is written.

With `status_keys` in your policy, verify adds a `status` check:

| Evidence | Strict (default) | `--report-only` |
| --- | --- | --- |
| A trusted record revokes the model (any record, not just the newest) | fails | fails |
| A trusted rescan of these files found something, required or not, and no later complete clean rescan by that scanner (or that check) cleared it | fails | fails |
| No record, or the status folder cannot be read | fails | warns |
| A record not signed by a trusted key, changed, or about another promotion | fails | warns |
| A record or rescan dated more than five minutes ahead of the verifying clock, or a rescan more than five minutes after its record | fails | warns |
| The newest trusted record, or a required rescan, is older than the policy allows | fails | warns |
| No trusted rescan of these exact files by a required scanner | fails | warns |
| A required scanner's latest rescan did not finish, read files outside this promotion, missed a file it must read, or predates records of what it read | fails | warns |
| A required scanner has no file here that Lazaret has it read | fails | warns |

A rescan counts only if it lists the same promoted files, with the same hashes, as the
folder being verified. A record notes, for each scanner, the verified files it read; a
scanner with nothing to read is left out, and Lazaret's own checks (file roles, headers,
coverage) are marked as such, so none of them can stand in for a required scanner. A
check that had nothing to apply to is left out too. A clean scanner entry counts only if
it lists verified files, each once, and every file the gate has that scanner read: the
scan step's coverage rule, by file role (ModelAudit reads safetensors, GGUF, ONNX and
pickle weights; ModelScan and Fickling pickles; gguf-radar GGUF files). A scanner with no
such file here cannot meet `require_rescan`.
Records signed before Lazaret noted what each scanner read still verify, but their clean
rescans no longer meet `require_rescan`: run `lazaret rescan --record` again.

Each finding stays until a later clean rescan by the same scanner, of the same files,
that counts as above and also read every file the finding's scan read (a finding that
does not say what it read needs a complete scan). One of Lazaret's own checks clears its
own earlier finding with a later clean run of that check that finished; it never clears a
scanner's finding, and a scanner never clears a check's. An error, a partial scan, a
scanner or check with nothing to apply to, an older-style clean entry, a rescan of other
files, or one with the same time as the finding clears nothing, and a later finding
never replaces an earlier one. A revocation is never cleared. When carrying status
forward, the publisher refuses a record signed by its own key if the record cannot
be parsed.

Times must carry a time zone and are compared in UTC. A record and each rescan in it
may be up to five minutes ahead of the verifying clock, each on its own (exactly five
minutes is allowed), and a rescan up to five minutes after its record; past that the
record is wrongly dated and cannot show freshness or clear a finding, though its
revocations and findings still count.
`rescan --record` refuses to write a rescan dated after its record. Whoever controls the bucket can hide newer records, a revocation
included, but only until the newest record left visible is older than
`max_status_age_days`; without a maximum age a hidden revocation goes unnoticed, so set
one and publish a record (a rescan, say) more often than that.

Rotating the status key: a new key carries forward only what it signed itself, not the
old key's revocations. Add the new public key to consumers' `status_keys` beside the old
one, run `lazaret revoke` again with the new key for every model the old key revoked, and
only then drop the old key. A consumer that drops it early still fails in strict mode (on
a record it cannot check), but in `--report-only` mode that is only a warning.

### What verify proves, and what it does not

`verify` proves that the files are exactly what a Lazaret promote step signed with your
key (or Sigstore identity), and that the manifest and provenance signed with them say
every step passed or warned. It does not prove more than that:

- The manifest and provenance are written and signed by the same promote step, with the
  same key or identity as the model. They are Lazaret's own account of its run, not
  evidence from anyone else. Whoever can sign as that key or identity can produce a
  folder that verifies, whatever happened to the model. In SLSA terms this is about
  Build Level 1: provenance exists, but nothing outside Lazaret vouches for it.
- It does not run any check again. It trusts what the run recorded.
- A promoted model had no failed check and every warning signed off. That is not the
  same as safe. See the [scan limits](scanning.md) and [evaluation results](evaluation.md).
- Approvals in the manifest are names unless the gate ran in team mode. In team mode
  each approval's signed statement is in the manifest, and a policy with
  `signed_approvals` and your own `approver_keys` checks it independently of the gate.
  See [Approving and rejecting](promotion.md#approving-and-rejecting).
- Without a status policy it says nothing about what happened after promotion: a
  revocation or a newer rescan is only seen through status records.

So keep the signing key or identity with the promote step only, and treat `verify` as
proof that the model is the one your gate passed, not as an independent audit.

### Rescan

Scanners learn about new attacks, so a model promoted last month was only checked
against what the scanners knew then. To scan it again with today's scanners:

```bash
lazaret rescan s3://your-bucket/models/org/model/<commit>/ --public-key signing.pub.pem
```

It runs `verify` first and stops there if that fails. Then it puts the promoted files in a
new quarantine and runs the scan step on them in the configured sandbox: header checks,
every scanner, coverage and sandbox activity. Lazaret's own manifest and provenance are
not scanned. The bucket is never changed.

Each file is scanned in the role the signed manifest gives it (an ONNX model, ONNX
external data, a data file, ...), read with the same classifier the intake uses. A file
whose signed role and name disagree, or that the manifest does not list, fails the
`roles` check.

It exits 1 if the folder does not verify, a check fails, or a check raises a finding that
no approval covered when the model was promoted. Every warning is made of findings, and
each finding has an identity: the file in the pinned commit it is about and that file's
hash (a rebuilt weight counts as the original it came from), the evidence, the tool and
its version, and a digest of the scan and policy config. The signed manifest lists each
warning's identities and the ones each approval covered. A finding that differs in any
of these, including the same text on another file or from a newer scanner, goes back for
review. A model promoted before identities were recorded has none, so any warning on it
goes back for review. Taking a failed model out of use is up to you; promoted files are
never replaced. Run it from a schedule, for example after updating Lazaret or the
worker image.

Tensor findings use the full recorded measurement, rule, severity, tensor
name and threshold. For example, peak ratios of `64.00` and `64.01` both
display as `64.0`, but the second requires a new review. A duplicate finding
also identifies the original file, hash and tensor of the matching weight.
Rebuilding a file under a new name preserves its original identity.

Older tensor approvals based only on display text cannot establish that
the exact measurement is unchanged. A rescan reports those findings for
review. Existing signed manifests stay intact.

### Offline verification summaries

An independent verifier can supply a signed
[SLSA verification summary](https://slsa.dev/spec/v1.2/verification_summary)
for a local file. Obtain the public key, verifier ID, expected resource URI,
minimum build level and policy from a trusted channel outside the envelope.
Keep the verifier key separate from the promotion key.

```bash
lazaret verify-vsa lazaret.cdx.json --envelope summary.dsse.json \
  --public-key verifier.pub.pem --policy verification-policy.json \
  --verifier-id https://verifier.example/review \
  --resource-uri https://models.example/revision/lazaret.cdx.json \
  --minimum-build-level 2
```

This command accepts a single Ed25519 signature in a
[DSSE envelope](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md)
with payload type `application/vnd.in-toto+json`. It requires an in-toto v1
statement with one subject named by the local basename, SHA-256 digests of
the file and the exact policy bytes, a passing v1 summary and one build
level from 1 to 3. The envelope and PEM key are limited to 1 MiB each.

Success means the supplied key signed that claim. The command does not
contact a service, establish signer independence, check revocation or
freshness, or verify other files. Run `lazaret verify` separately for the
promoted folder. No signer is configured and promotion issues no summary.

### Rehearse independent signing

Use `rehearse-vsa` to test the full exchange with a local, key-signed promotion.
Run it in a separate environment with `lazaret-ml[promote]` installed. Give it
read-only access to the promoted folder, a trusted publisher public key and a
consumer policy obtained separately. Keep the publisher's private key, run
state and service credentials out of that environment. The command uses a
temporary copy of the whole promotion, so allow enough free disk space.

Supply the consumer policy as a JSON object, for example
`{"warnings":"none"}`. If it requires signed status records, copy the
adjacent `<commit>.status` directory too. Select a file named in the provenance,
relative to `model/`. Use a fresh output directory outside the promotion.

```bash
revision='/srv/models/org/model/<commit>'
python -I -m lazaret_ml rehearse-vsa "$revision" \
  --artifact model.safetensors --publisher-key publisher.pub.pem \
  --policy consumer.json --out rehearsal --json

python -I -m lazaret_ml verify-vsa "$revision/model/model.safetensors" \
  --envelope rehearsal/summary.dsse.json --public-key rehearsal/verifier.pub.pem \
  --policy consumer.json --verifier-id https://example.invalid/lazaret/offline-test \
  --resource-uri "file://$revision/model/model.safetensors" --minimum-build-level 1
```

Replace `<commit>` with the full commit hash. The example assumes an absolute
Unix path without spaces. For other paths use the resolved artifact's file URI,
including percent escapes. The first command reports it in `resource`.

The verifier checks the marker, files, publisher signature, manifest, provenance,
builder ID and policy before generating a one-use Ed25519 key. The summary binds
one file's verified digest and the exact policy bytes. The rehearsal is limited
to Build L1. It does not assess a hosted builder or build isolation.

Only the envelope and disposable public key are saved. Anyone can generate such
a pair. Never trust a key delivered alongside a summary for production decisions.
The command does not create a sandbox or configure a production signer.
