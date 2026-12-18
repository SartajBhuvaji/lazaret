# Upgrading past the review fixes

These changes came out of an independent review of the gate. Most need nothing from
you; the ones below change behaviour you may rely on.

## Config

- `approvals.required` above 1 now needs `approvals.keys`. Without keys an approver's
  name is whatever was typed with `--by`, so one person could give every approval. Either
  set `required: 1` (single operator), or give each approver a key:

  ```bash
  lazaret approver-key --out ~/.lazaret-approver   # each person, on their own machine
  ```

  and list the printed public keys:

  ```yaml
  approvals:
    required: 2
    approvers: [ana@example.com, ben@example.com]
    keys:
      ana@example.com: ed25519:...
      ben@example.com: ed25519:...
  ```

  Each person then approves with `LAZARET_APPROVER_KEY` set to their private key. In
  team mode, approvals made before keys were set do not count; sign them off again.
- `storage.quarantine_bucket` is optional and unused. Leave it or remove it.
- New, with defaults: `download.max_total_gb` (200), `download.disk_factor` (2.2),
  `review_private_source` (false).
- `review_private_source: false` means the code of a private or gated model is no longer
  sent to the review model. The code-review check is then a warning that a person has to
  read the code. Set it to true only if the provider's terms allow that source to go
  there.

## Scripts

- `lazaret request` and `lazaret status` exit 1 when the run failed, stopped or was
  rejected. They used to exit 0 with the run printed. The run is still printed; errors in
  the command itself still exit 2. Add `--strict` to exit 0 only for a promotable or
  promoted run (3: needs sign-off, 4: a step is still to run).
- Their JSON has `decision` (`promoted`, `promotable`, `needs-review`, `waiting`,
  `failed`, `stopped`, `rejected`) and `review` (sign-off progress by the gate's rule).
- `lazaret verify` takes `--policy FILE` for your own rules; see [verification policies](verification.md#your-own-policy).
- The web UI without `--by` no longer starts runs.

## Results and records

- Benchmark results files have `schema: 2`. Run `lazaret bench relabel FILE` on older
  corpus results to score them again; nothing is run again. Under schema 2 a run refused
  only for setup or a scanner error is not counted as a catch, and a flag with the
  hidden bytes still promoted is not counted as neutralised.
- `known_templates.json` entries can carry `render_sha256`. Until it is rebuilt with
  `scripts/known-templates.py`, a template that matches a known one only once whitespace
  is dropped is a warning that needs sign-off, not a family match. Exact matches are
  unchanged.
- Manifests record each approval's approver, the warnings it covers and whether it was
  signed, plus `approvals_mode`. Older manifests fail consumer policies that need these.
- Run state from before these releases loads as before: decisions move to the decision
  log on the first save, and runs without execution records show their GPU image as
  unrecorded in provenance.

## Checks that now say less, or warn

- The weight diff says "identical to the base" only when both hold the same complete
  set of tensors, and warns about base tensors missing from the model.
- The GPU test of a model with GGUF and safetensors weights tests the safetensors
  variant and lists the GGUF files as not loaded (a warning). A GGUF-only model is "not
  applicable" even with no GPU provider set.
- Rebuilt ONNX models must compute the same outputs as the originals on the test
  inputs; a difference fails.
- The GGUF tensor check says it compares in canonical form.

## Second round of review fixes

- Consumer policies with `signed_approvals: true` now need at least one verified
  signature for every warning, even with `min_approvers` left at 0. A signature counts
  only if its statement names every finding the manifest lists for that warning, and
  approver names are compared without case or surrounding spaces. A policy whose
  `min_approvers` is more than the people in `approver_keys` is refused when it is read.
  A model with no warnings is not affected.
- Approvals are tied to the finding identities they saw. An approval recorded before
  identities existed still covers its warning as before; one recorded with identities
  no longer covers a warning whose findings changed since. Sign it off again.
- Failed and warned checks record a reason code where they are built, including the new
  `error` (the check did not finish). A check with no reason counts as `error`, never as
  a finding. Results files and runs from before reason codes are still read by their
  wording; scoring the committed corpus results that way changes none of them.
- `rescan --record` signs the hashes of the copy it verified and scanned and no longer
  downloads the model twice. A folder that does not verify gets no record. A policy
  refusal is recorded as a `finding`, a check that could not finish as an `error`. A
  status store that cannot be read is now an error, not an empty folder.
- A rescan in team mode treats only the findings of signed approvals as signed off.
- The weight diff's lineage verdict now needs enough coverage, by count and by bytes,
  of both the model and the base.
- ONNX load results carry `error_code`, onnxruntime's status code, beside the error.
- An unfinished promotion is kept across outages and restarts and finished with its
  signed plan. `--new-attempt` is refused when the run's evidence or approvals no longer
  match the current config; the first attempt stays on record.

## Third round of review fixes

- Status records now note, for each rescan, whether it came from a scanner or from one of
  Lazaret's own checks and which verified files the scanner read. A scanner with nothing
  to read is left out. Records signed before still verify, but their clean rescans no
  longer meet `require_rescan`: run `lazaret rescan --record` again for models whose
  consumers require rescans.
- Any trusted rescan finding about the verified files now fails verify, in both modes,
  whether or not the scanner is in `require_rescan`, until a later completed clean rescan
  by the same scanner clears it. Models with an old finding in their status will start
  failing.
- Status times must carry a time zone. A record or rescan more than five minutes ahead
  of the verifying clock is wrongly dated: in strict mode verify fails, in report-only
  mode it warns. Check the clock of the machine that publishes records.
- A scanner that found something and also could not finish now keeps both facts. Run
  state checks may carry `facts`; older run state loads as before. Benchmark results keep
  their schema, with one reason per fact, and per-scanner columns can read
  `flagged+error` or `blocked+error`.

## Fourth round of review fixes

- A clean rescan entry now counts only for the files the gate has that scanner read
  (the scan step's coverage rule, by file role). `require_rescan` naming a scanner with
  no such file in the promotion now always fails in strict mode and warns in report-only
  mode: ModelScan, for example, on a model with no pickle files. Require the scanners
  that apply to your models.
- Signed entries that list files outside the promotion, list a file twice, or miss a
  file the scanner must read no longer count, and do not clear findings. Nothing signed
  is rewritten; run `lazaret rescan --record` again.
- A finding is now cleared only by a later clean scan that also read every file the
  finding's scan read; models whose finding was "cleared" by a partial rescan start
  failing again until a complete rescan is recorded.
- Each rescan time is checked against the verifying clock on its own, so a rescan more
  than five minutes ahead fails even when its record is within the allowance.
- One of Lazaret's own checks (headers, roles, ...) now clears its own earlier finding
  with a later clean run that finished. Rescans no longer record checks that had nothing
  to apply to, and checks that passed that way carry the `inapplicable` reason in run
  state.
