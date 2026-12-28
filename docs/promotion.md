# Approvals and promotion

[All guides](README.md)

Review findings in the [web UI](getting-started.md#web-ui) or CLI. After promotion, [verify the model](verification.md) before using it.

## Approving and rejecting

`approve` signs off warnings as they are at that moment, and `reject` stops a run from
ever being promoted; a rejection cannot be undone. Both need a reason, and the person
deciding (`--by`, or `LAZARET_APPROVER`) must be listed in `approvals.approvers`. Each
warning needs `approvals.required` sign-offs from different people, not necessarily the
same people for every warning.

There are two modes:

- Single operator (no `approvals.keys`, the default): `--by` is a name you give, not a
  login, and nothing checks it. So `approvals.required` must be 1; a config asking for
  more without keys is refused.
- Team: `approvals.keys` lists each approver's Ed25519 public key. Each person makes a
  key pair with `lazaret approver-key --out FILE`, keeps the private key to themselves,
  and gives it in `LAZARET_APPROVER_KEY` when they approve or reject. Each approval is signed over
  the run, its commit, the warnings it covers, the reason and the time, and counts only
  if the signature checks against that person's listed key. The gate holds public keys
  only, so the run state key alone cannot make another person's approval count.
  A rejection signs the decision, reviewer, time, reason, run ID, repository,
  requested revision, pinned commit if known, saved run revision and a digest of
  all checks at decision time, including failures.

The web UI and `lazaret status` show the rejection signature result. In JSON, look
for `rejection_signature` on rejected runs. `verified` means the listed key verifies
the signature and the checks still match. `findings-changed` means the signature
verified but the checks have changed, for example when a running step finished.
`unknown-key` means the reviewer has no configured key, and `invalid` means the
signature failed verification. Single-operator and older unsigned decisions show
`unsigned`. Every rejection remains final, even after a key change or upgrade.
A signature establishes who rejected a run. Someone with the state key can still
block a run by writing an unsigned rejection.

- Warnings are of two kinds. A routine one is a check that could not apply to this model
  (a model the GPU test cannot load, GGUF files it did not load, left-out files
  too large to scan). `--routine` signs off all
  of those at once. Anything else is a finding, and each one is named with
  `--check step/check` (repeat it for several).
- `lazaret checks` shows every line of a detail that `status` shortens, whether each
  warning is routine, and who has signed it off. Every line also goes into the manifest.
- An approval covers warnings only. It never clears a failure, a skipped check or
  testing mode.
- If a warning changes later, for example because a check is run again, earlier
  approvals of it stop counting and `status` says so.
- Both commands read the run back with its MAC checked, so `LAZARET_STATE_KEY` must be
  set.
- Decisions are kept apart from the pipeline's state, in `decisions.jsonl` in the run
  folder: an append-only log where each entry names the hash of the one before and carries
  its own MAC, with the last one recorded in `decisions.head`. A pipeline process saving
  an older copy of the run cannot remove a decision, two people deciding at the same time
  are both kept, and an entry that is changed or dropped makes the next read fail. A
  running `request` stops at the next step once the run is rejected.
- In single-operator mode anyone who can write the run folder and holds the state key
  can approve under any listed name. Team mode closes that for approvals, as long as the
  private keys stay off the gate machine.
- Approvals and their reasons go into the manifest when the model is promoted, as
  recorded. In team mode the signatures are in the run state with them.

`request` and `status` exit 1 when the run failed, stopped or was rejected, and 0
otherwise, with the run printed either way; errors in the command itself exit 2. With
`--strict` they exit 0 only when the run is promotable or promoted: 3 when it needs
sign-off, 4 when a step is still to run (the GPU test with no provider). The JSON output
says the same in `decision`: `promoted`, `promotable`, `needs-review`, `waiting`,
`failed`, `stopped` or `rejected`, and `review` gives the sign-off progress by the
gate's own rule.

## Promote

The last step writes a CycloneDX 1.6 ML-BOM (`lazaret.cdx.json`) and SLSA provenance
(`lazaret.intoto.json`, see [Provenance](#provenance)), signs the model folder
with OpenSSF model-signing, and uploads it to the trusted bucket at
`<trusted_bucket>/<org>/<model>/<commit>/model/`, with the signature at `.../<commit>/model.sig`
and a marker, `.../<commit>/promoted.json`, written last. A commit folder without the
marker is an unfinished promotion: do not use it.
It is the only step with bucket credentials or the signing key, and it needs
`pip install lazaret-ml[promote]`.

- It refuses a run in testing mode, or with any failed or skipped check. A run still waiting
  on a step or on approvals stays pending; run `lazaret promote <run-id>` later.
- Each warning needs `approvals.required` distinct people from `approvals.approvers`. An
  approval covers the warnings it names as they were when it was given, so a new or
  changed warning needs a new sign-off.
- With `LAZARET_STATE_KEY` set, every save of `run.json` writes an HMAC in the same file,
  so the state and its MAC are replaced together and cannot disagree after a crash.
  `lazaret promote` reads the run back and refuses it if the HMAC is missing or does not
  match, so a run edited on disk cannot be promoted. Without the key it fails as a setup
  problem. The key never enters a sandbox.
- `run.json` carries a revision. A save names the revision it read, so a process holding
  an older copy (a GPU retry next to a running request, say) is refused instead of
  overwriting newer results.
- Every read and write of a run's files (state, decision log, log head) happens under the
  run's lock, held only for that one read-check-write. An approval or rejection is checked
  and written inside one hold of the lock, against the state it is written against, so a
  reviewer never acts on, or sees, a half-written decision. The log head is written at 0
  before the first entry and moved after each entry is on disk, so a crash leaves the log
  at most one entry ahead (read as made). A missing authenticated head or a head more
  than one entry behind blocks promotion.
- Promotion first takes a publication reservation, under the run's lock: it reads the
  decisions again, checks nothing blocks the run, and logs the reservation. That is the
  one moment after which `approve` and `reject` are refused, so a rejection that was
  accepted always stops the promotion, and one that comes too late is refused rather than
  ignored. An attempt that fails before writing anything gives the reservation back; a
  later attempt reuses it.
- The promoted files are the kept files from the pinned commit that are not weights, plus
  the rebuilt weights. Each is hashed again as it is staged and must match.
- The manifest lists the source and commit, every promoted file with its SHA-256 and
  role (and the original's hash, for rebuilt weights), files left out or dropped, scanner
  versions, every check result, template verdicts, and every warning with its finding
  identities and approvals. Promoted files are components `file:<path>`; pinned files
  that are not promoted as they are (left out, dropped, or the input of a rebuilt file)
  are `source:<path>`, so no two components share a ref. Its `dependencies` section maps
  each rebuilt file to every input it was made from: an ONNX model and the external data
  file written beside it both depend on the model and all of its old data. `verify`
  refuses a manifest with a repeated ref or a dependency on an unknown component.
- The signature is checked before anything is uploaded. Sigstore signing needs
  `signing.identity` and `signing.oidc_issuer`; without them promotion fails as a setup
  problem, since the signature could not be checked.
- Every object is written once (`If-None-Match: *`) with the SHA-256 taken when it was
  staged, so the bucket refuses bytes that changed after staging. Model files go first,
  then the manifest, the provenance, the signature and the marker.
- Before the first write, promotion fixes its upload plan: every object's key and SHA-256
  and the order they go up in. The plan is saved in the run state, under its MAC, and the
  signed files stay in the run's `promote` folder. If an upload stops partway, run
  `lazaret promote` again: it uploads exactly those files, never newly signed ones, keeps
  objects already there when their hashes match, and fails if any differs. A write whose
  acknowledgement was lost is found on the next attempt; a marker from the same plan
  counts as finished. If the `promote` folder is gone (a wiped disk, another machine),
  the plan in run state is enough for whatever is already uploaded: those objects are
  confirmed in the bucket by hash, model files are copied again from quarantine, and the
  marker is written again from the plan, which fixes every byte of it. Only a manifest,
  provenance or signature that was lost before it was uploaded cannot be recovered: it is
  never rebuilt and passed off as the first attempt's. The retry then fails and names
  them. Nothing in the bucket depends on those files, so `lazaret promote RUN
  --new-attempt` signs again: it keeps every object the first attempt uploaded as it is
  (an uploaded manifest or provenance is fetched and signed over again, not rebuilt),
  records the abandoned attempt in run state, and refuses to run while the first attempt
  can still be finished. An object in the bucket that differs from the plan stops both.
- A plan is dropped, so the next attempt signs afresh, only by the attempt that made it
  and only if none of its writes landed: no other attempt ever wrote those signed files.
  A plan from an earlier attempt is never dropped, whatever went wrong: no bucket client,
  a failed `describe`, repeated outages or a restart all leave it to be finished later.
- Evidence and recovery: the run's evidence is out of date when it was checked under
  another scan policy (the `scan` and `policy` config, by digest). Where a step ran (the
  sandbox, GPU engine or review model) is recorded but does not make it out of date.
  Finishing a signed plan is allowed with out-of-date evidence, because those exact
  signed bytes may already be in the bucket. `--new-attempt` signs again, so it needs
  current evidence and current sign-off, checked before anything changes: if it is
  refused or fails, the first attempt stays the one on record and can be tried again.
- A second promotion of the same run that read it before the plan was saved is refused
  at the reservation, before it writes. Running `promote` on a run that is already
  promoted changes nothing and leaves its result as it was.
- AWS S3 uploads need versioning and a write-once bucket policy. The policy is checked
  even when `require_object_lock` is false. With `require_object_lock` enabled, the bucket
  also needs Object Lock with default retention. Use the following statements with your
  bucket and prefix in `Resource`. [AWS conditional-write guidance](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes-enforce.html)

  ```json
  {"Sid": "LazaretWriteOnce", "Effect": "Deny", "Principal": "*", "Action": "s3:PutObject",
   "Resource": "arn:aws:s3:::your-bucket/models/*",
   "Condition": {"Null": {"s3:if-none-match": "true"},
                 "Bool": {"s3:ObjectCreationOperation": "true"}}},
  {"Sid": "LazaretNoDeletes", "Effect": "Deny", "Principal": "*",
   "Action": ["s3:DeleteObject", "s3:DeleteObjectVersion"],
   "Resource": "arn:aws:s3:::your-bucket/models/*"}
  ```

### Resume an AWS S3 upload

Run `lazaret promote RUN` again with the original state key, run directory,
bucket and region. For AWS S3 objects over 256 MiB, Lazaret saves the upload
ID and receipts for acknowledged parts in `s3-*.jsonl` beside
`run.json`. Keep those files with the run. Keep a staged or quarantine
copy of each model file until its upload completes.

Lazaret chooses the part size for each file independently. Files up to
625 GiB keep the original 64 MiB parts and checkpoint format. For larger
files, Lazaret chooses the smallest multiple of 64 MiB that fits within
[S3's 10,000-part limit](https://docs.aws.amazon.com/AmazonS3/latest/userguide/qfacts.html).
A 1 TiB file uses 8,192 parts of 128 MiB. Files above 10,000 times 5 GiB
are rejected before starting a multipart upload.

Lazaret hashes each part in reads of at most 64 MiB. When a larger part
needs uploading, it reads that range again to stream the bytes to S3.
The checkpoint authenticates the part size so cleanup can still verify
the upload after the local file is gone. A retry cannot reuse parts from
a different layout. If an older version started a file above 625 GiB
with fixed parts, use [upload cleanup](#clean-up-abandoned-aws-s3-uploads)
once it is idle, then retry the promotion from the original file.
DigitalOcean Spaces keeps its fixed part sizes.

On retry Lazaret checks each recorded receipt against the local bytes and
S3's part listing. Parts without a matching size, SHA-256 and ETag are sent
again. This saves network traffic but still reads the entire file to verify
the signed plan. Completion retains the write-once condition. If the reply
was lost, the next promotion checks the existing object before uploading.
An expired upload starts over. A listing outage, invalid checkpoint or busy
publisher stops the retry without discarding the signed plan.

The publishing role needs `s3:ListMultipartUploadParts` and
`s3:AbortMultipartUpload` in addition to the normal bucket permissions.
See [AWS multipart upload permissions](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpuoverview.html).

### Clean up abandoned AWS S3 uploads

Choose a window longer than the longest pause you expect between retries.
Aborting an upload discards its partial progress. You can still promote
the same signed plan if you have the original bytes.

Preview the uploads idle for at least 14 days, then run the second command
to abort eligible uploads. Both commands accept `--json`.

```sh
lazaret cleanup-uploads --days 14
lazaret cleanup-uploads --days 14 --execute
```

To run cleanup automatically, set `multipart_cleanup_days: 14` under
`storage` in `lazaret.yaml`. The default is off. After a successful AWS S3
promotion Lazaret checks other runs in the same `runs_dir` and reports the
results in the upload check. If you rarely promote, you can schedule the
second command separately. Use the same state key, region and trusted bucket.

Lazaret verifies the saved plan, then takes the run's upload lock before
checking the receipt. The plan, local checkpoint and every part returned by S3 must
be old enough. Keep one shared run directory per upload. Separate copies
on different machines cannot coordinate through the lock.

Cleanup targets the recorded upload ID only. It leaves completed objects,
checksum proofs and signed plans in place. Lazaret removes a checkpoint
only when S3 reports the upload is gone or confirms no parts remain after
an abort. Busy or unverifiable checkpoints and failed requests can be
retried. The command exits with status 1 for unresolved errors. Cleanup
errors do not reverse a successful promotion.

Lazaret never lists all uploads in a bucket. If a machine crashes before
the upload ID reaches disk, or the run directory is lost, only a separate
safeguard such as an [S3 lifecycle rule](https://docs.aws.amazon.com/AmazonS3/latest/userguide/mpu-abort-incomplete-mpu-lifecycle-config.html)
can handle those uploads automatically. Lifecycle rules count from
initiation, so allow time for large transfers and retries. Lazaret leaves
bucket rules unchanged. This cleanup is unavailable for DigitalOcean
Spaces and local folders.

### Recover completed S3 objects after losing both local copies

Keep the authenticated run state, decision log, state key and bucket settings.
Run `lazaret promote RUN` again. If S3 already holds all signed files,
Lazaret checks each object against the original plan and can recreate
`promoted.json` without a signing key. Only use the model after `verify` passes.

For new multipart uploads, Lazaret saves an authenticated record in
`s3-*.proof` beside `run.json` before asking S3 to complete the upload.
The record binds the planned file hash to the destination, byte count and
multipart checksum. A matching S3 response avoids downloading the object.
A conflicting record stops promotion. For older uploads or a missing record,
Lazaret streams the object through SHA-256 with a conditional read. This
requires `s3:GetObject` and can transfer the entire model.

If the model files reached S3 but signed metadata or the signature was lost
before upload, use `--new-attempt` only after reviewing the failure. It needs
the signing key and enough space to stage the model again. It downloads and
checks missing model files before signing and keeps previously uploaded
objects unchanged. If no complete copy of a model file remains, restore its
original bytes from a backup before retrying. Incomplete parts alone cannot
be used as a published file.

### Recover an interrupted local promotion

1. Keep the run directory, state key and bucket location. Run
   `lazaret promote RUN` again. A missing `promoted.json` means the upload is
   incomplete. If the publisher stopped just after writing that marker, a retry
   checks the saved plan against the bucket and records completion.
2. From the consumer environment, run
   `lazaret verify LOCATION --public-key PUBLIC_KEY --to NEW_FOLDER` for a
   key-signed model. Use the trusted public key and a fresh output folder.
   Switch consumers only after verification succeeds.
3. To roll back, point consumers to the previously verified revision and verify
   it again under the current policy. Leave published objects intact. If a
   conflicting object blocks recovery, keep the old destination for investigation
   and use a fresh run and destination. Never create the marker by hand.

For `file://` buckets, Lazaret copies each object to a temporary file in the
bucket root, flushes it and checks the hash before publishing the final name.
The root and destination must share a filesystem. On non-Windows systems the
filesystem must support hard links. A killed process can leave a
`.lazaret-<32 hex digits>.part` file in the root. After all publishers using
that bucket have stopped, remove only those leftover temporary files.
They are outside the model revision and are never used for recovery.

### Provenance

`model/lazaret.intoto.json` is an [in-toto v1 Statement](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md)
with an [SLSA v1 provenance](https://slsa.dev/spec/v1.0/provenance) predicate:

- `subject`: every promoted file, with its SHA-256. The manifest and the provenance itself
  are not subjects.
- `buildType` uses the stable [README provenance URL](../README.md#provenance), and `builder.id` is the Lazaret repository. Its
  version names the Lazaret that took the run in and ran its checks, the Lazaret that
  promoted it, and the `model-signing` version that signs it.
- `externalParameters`: the repo, the revision asked for, and the run mode.
- `internalParameters`: the pinned commit, every step and check result, the warnings
  digest and each approval, scanner versions, the sandbox providers and policy digests the
  steps recorded, the worker images the sandboxed steps ran (name and image id), and
  `executions`. Nothing is read from the config at promotion: a setting is never shown
  as something that was done.
- `executions`: what the scan, rebuild and GPU test steps and the code review actually
  ran, recorded when they ran: `executed`, `failed` (attempted, did not finish),
  `inapplicable` (it could not apply, and ran nothing) or `not-run` (not attempted),
  with the images and their digests, tool versions, the reviewer that answered, the
  policy digest and the files read with their hashes. A step that finished before records were kept shows as
  `unrecorded`. The GPU test's record says only `local` or `rented`, never which
  provider. Promotion refuses a run whose GPU test loaded files other than the ones it
  is about to upload, and `verify` checks that the recorded files match the subjects.
- `resolvedDependencies`: the Hub repo at the pinned commit, every source file a promoted
  file was made from with its SHA-256 (or git blob id), including an ONNX model's
  external data, pinned PEFT base models, and the serving image the GPU test ran, taken
  from its record. Nothing is claimed for a GPU test that did not apply.
- `runDetails`: the run id, when the run started and finished, and the manifest's hash
  as a byproduct.

Changing the `scan` or `policy` settings after a run was checked makes its evidence out
of date: promotion compares the policy digest each step recorded with the current one
and refuses the run if they differ, so it has to be requested again. Changing where steps
run (the sandbox provider, the GPU engine or provider) or the review model changes
nothing that was checked; the statement keeps what was recorded.

It sits in the model folder, so the model signature covers it. It is not a separate DSSE
envelope.

### Object stores

`storage.provider` picks where the trusted bucket lives. Each provider has its own module
in `src/lazaret_ml/providers/`.

- `aws` (default): Amazon S3, as above. Credentials are `AWS_ACCESS_KEY_ID` and
  `AWS_SECRET_ACCESS_KEY`, else the machine's own; `promote_role_arn` is assumed first.
- `digitalocean`: DigitalOcean Spaces. Set `region` to a Spaces region such as `nyc3`,
  and put a Spaces access key for the trusted bucket in `SPACES_ACCESS_KEY_ID` and
  `SPACES_SECRET_ACCESS_KEY`. Turn versioning on with the API; Lazaret refuses the bucket
  without it. Spaces has no object lock and no conditional writes, so
  `require_object_lock` must be false and write-once is checked by Lazaret, not enforced
  by the store. Before upload Lazaret checks that the key is absent. Afterward it
  compares the upload ETag and checks the stored object's size and ETag again.
  These checks can detect a concurrent replacement visible at the final check.
  Use a single publisher for a Spaces status prefix. Consumers should run
  `lazaret verify` to hash every file against the signed manifest.
