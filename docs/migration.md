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
- `lazaret verify` takes `--policy FILE` for your own rules; see the README.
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
