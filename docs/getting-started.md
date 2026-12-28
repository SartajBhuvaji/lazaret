# Getting started

[All guides](README.md)

Use Python 3.11 or newer. You can preview a public model before setting up Docker, a GPU or a storage bucket.

## Install

```bash
pip install lazaret-ml
```

The package is `lazaret-ml` on PyPI and `lazaret_ml` in Python, because the name `lazaret` is
taken by an unrelated package. The command-line tool is `lazaret`.

## Configure Lazaret

Run `lazaret init` to save [lazaret.example.yaml](../lazaret.example.yaml) as `lazaret.yaml`
in your working directory. It also makes the two keys promotion needs:

- `LAZARET_STATE_KEY`, added to `.env`. Lazaret signs run state with it.
- A signing key for promoted models, in `~/.lazaret/signing.pem`, with its public key beside it
  in `signing.pub.pem`. It is not encrypted. Keep it private and back it up. To use another key,
  or Sigstore, change `signing` in `lazaret.yaml`.

It never overwrites a config or a key, and `--no-keys` leaves the keys to you. It then lists
what to set next. For a public preview, the example settings are enough. Run
`lazaret config` to check the settings. Keep credentials in environment variables
or a local `.env` file using [.env.example](../.env.example) as a template.

For a full run, edit the policy and storage settings, configure the
[sandbox](sandbox.md), and review the [GPU requirements](runtime.md#gpu-test)
and [promotion settings](promotion.md). See the [upgrade notes](migration.md)
if you have an existing configuration.

If you did not use `lazaret init`, set `LAZARET_STATE_KEY` (32 or more random characters)
before you start a run you want to keep. A run started without it can never be approved, rejected or promoted, and `request`
says so at the start.

## Preview an intake

```bash
lazaret inspect Qwen/Qwen2.5-0.5B-Instruct
lazaret plan Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --json
```

Both commands query Hub metadata without fetching repository files, writing a run,
starting a sandbox or contacting a code reviewer. Use the returned commit with
`request --revision` to keep the same revision if a branch moves.

`inspect` checks the revision, access metadata, author, license and formats.
Architecture, parameter counts by dtype and declared bases come from the Hub.
A token's presence does not confirm permission to download gated files.
Counting Python files cannot rule out remote code.

`plan` adds the download budget, a local free space check, a file list, where the result
would be stored, and the GPU machine the run would rent with its price.
Each listed file is marked `intake`, `scan-only` or `skip`. Estimates use
the same selection and disk factor as the download step. Separate base
downloads, retries and remote disk capacity are outside this estimate.

Both support `--json` with sizes in bytes. Exit 1 means a preflight check
failed. Exit 2 indicates an input or configuration error. Exit 0 can include
warnings. Full intake still needs to verify the files and check the code,
dependencies and runtime behavior.

## Start and follow a run

Replace the example repository, run ID and reviewer with your own values.
See [approving and rejecting](promotion.md#approving-and-rejecting) before making a decision.

```bash
lazaret config                                    # loaded settings, and which secrets are set
lazaret request https://huggingface.co/org/model  # start a run
lazaret request org/model --testing --skip gpu-test,weight-diff   # testing mode, never promotable
lazaret runs                                      # every run, newest first, and where it stands
lazaret status                                    # the latest run: what blocks it, what to do next
lazaret status <run-id> --all                     # also list the checks that passed
lazaret checks <run-id> [--step scan]             # every check, in full, or one step's
lazaret checks <run-id> --status warning          # only the checks to review
lazaret approve <run-id> --check scan/fickling --reason "..." --by you@example.com
lazaret approve <run-id> --routine --reason "..." --by you@example.com  # checks that could not apply
lazaret reject <run-id> --reason "..." --by you@example.com    # never promote this run
lazaret promote <run-id>                          # once nothing blocks it
lazaret status <run-id> --strict                  # exit 0 only if promotable or promoted
lazaret approver-key --out ~/.lazaret-approver    # team mode: your own approver key
```

A run ID can be shortened to its last 8 characters, or to any start or end that matches
one run. `status`, `checks` and `report` use the latest run when you name none. Commands that
decide or publish always need an ID.

`request` first shows the model, the machines it will use and their price, and the bucket
path for the result, then waits for a `y` before it downloads or rents anything. If the GPU
test needs a rented machine, it asks about that too. `--yes` answers both. Without a terminal,
as in a script, the run starts by itself, but needs `--yes` to rent the GPU machine (see [choosing the machine](runtime.md#choosing-the-machine)).

`request`, `gpu-test` and `promote` print each step to stderr as it starts and ends. On a
terminal the running step also shows its time, the total time and what it is doing. The
report on stdout lists the checks that need attention, then the commands to run next.
`status` in another terminal shows a run that is still working, or one that was cut off.

Use `--json` with `inspect`, `plan`, `runs`, `status` or `checks` for machine-readable output.

The download step checks the size first: it refuses a run whose files to fetch add up to more than
`download.max_total_gb` (200 by default), or that has less free disk than
`download.disk_factor` (2.2) times that total, before anything is fetched. The
`download` check says how much it fetched. Quarantine is a folder in each run's folder;
`storage.quarantine_bucket` is not used.

## Interrupted downloads

The sandbox worker retries an interrupted transfer once. If it received part
of a file, it asks for the remaining bytes from the same pinned URL. When the
server sends the full file instead, the worker starts the file and both hashes
over. A partial response must match the requested offset and pinned size.
The host still verifies the entire file against the pinned digest.

This happens automatically during a running download, including base weights.
By default a new job starts from scratch.

### Keep completed ranges across restarts

For large public files, choose a range size in MiB and pin the revision.
After an interruption, repeat the same command on the same persistent disk.

```bash
lazaret request Qwen/Qwen2.5-0.5B-Instruct --revision 7ae557604adf67be50417f59c2c2f167def9a775 --checkpoint-mib 256
```

This starts a fresh intake. It repeats resolution, policy and sandbox checks
and carries no approvals forward. Only public files larger than the range
size with a pinned SHA-256 use checkpoints. Private and gated repositories,
separate base comparisons and smaller files keep their normal download path.
The server must support HTTP ranges. If it ignores a range, retry without
`--checkpoint-mib`. Use a worker built with checkpoint support.

Each range runs as a separate sandbox task. The host checks the task's
activity, network destinations and files before saving the range under
`runs_dir/.checkpoints`. Remote workers copy each completed range back to
the host. Losing a worker can cost the current range. Losing the host disk
loses all progress. Smaller ranges save progress more often and start more
containers. The default disk factor of 2.2 covers assembly. The minimum for
checkpoint downloads is 2. Keep enough space for the full preflight estimate
in addition to any existing cache and earlier run folders.

Reuse requires the same repository, revision, path, length, digest and range
size. Lazaret rehashes saved ranges and verifies the assembled file against
the pinned digest. The download check reports bytes reused. Successful
downloads clear their ranges. Small lock files can remain after a run.

### Recover a checkpoint download

Run the same request again with the pinned revision, the same
`--checkpoint-mib` value and the same runs directory. This starts a new
run. The previous run keeps its original result.

- If the worker disappears, the next run requests only missing or corrupt
  ranges. If the combined SHA-256 fails, Lazaret discards the ranges for
  that file. Check the revision before retrying.
- If the disk fills, free space and retry. Assembly happens in a temporary
  `.assembling` file in the host checkpoint cache. After a hard exit, the
  next matching request removes that file before checking disk space.
- If another download is using the same checkpoints, wait for it to finish.
  A lock file on disk does not mean a process still holds the lock. The OS
  releases it when the process exits.

Lazaret publishes the completed file to quarantine only after checking its
size and SHA-256. It refuses to overwrite an existing destination. Keep the
cache and quarantine on the same local filesystem with file locking and,
on Linux, hard link support. Treat abandoned ranges as untrusted bytes.
You can delete the checkpoint directory when no downloads are running.

## Web UI

`lazaret ui --by you@example.com` serves a page at http://127.0.0.1:8321/ to follow runs,
start new ones from a Hugging Face URL, read each step's checks as they come in, see a changed chat
template side by side with the base model's, and approve the warnings you tick or reject
the run. It uses the same code as `approve` and `reject`, so the same rules apply, and
it shows sign-off progress as the server works it out. Without `--by` the page is read
only: it cannot start runs, approve or reject. Nobody signs in to the page; it says who
it decides as, and in team mode it signs approvals and rejections with `LAZARET_APPROVER_KEY` from the
environment it was started in.

The [screenshots](screenshot/README.md) show one run from start to finish. Use `--port` to serve the
page on another port and `--no-open` to keep it from opening a browser.

The runs are listed on the left, the ones that need you first. Press **+** to check a model.
Naming a model shows its plan first: the machines, their price and where the result goes.
Nothing starts until you press **Start run**, and a GPU machine is rented only if you tick it.

**Cancel run** stops a run that is still working and deletes the machines it rented and the
files it downloaded. Its record stays, but it can't be resumed. `lazaret cancel <run>` does the
same from a terminal. A run that is already being signed and stored can't be cancelled.

- It listens on a loopback address only and checks the Host header. Anyone who can open
  the page acts as the `--by` person, so do not forward the port.
- Each change needs a token the server makes at start, so other sites cannot act through
  your browser.
- Model names, file names and templates come from the Hub and are shown as text only.
- It needs nothing beyond the base install. Runs started from the page are
  `lazaret request` processes; their errors are kept in `runs/ui-requests/`.

A run shows its eight steps, then what needs you: what went wrong, the warnings to review
and the next command. Tick a warning, give a reason and sign it off. Checks have plain names;
the name the commands use, such as `scan/tensor-anomalies`, is under each finding. Every step's checks are
listed below, and the other tabs cover the rest of the run. **What was tested** has:

- What this run tested: the model family and its tier, the dequantised weight diff,
  GGUF serving, the GPU test tier, remote-code detonation, the agent probes and the
  containment checks. Each line comes from the checks that ran. A part with no checks
  says "not exercised" with the reason; it is never shown as passed.
- **Every check**: every check of every step with its status, including routine
  not-applicable checks and their reasons, and steps that have no checks yet.
- **Model family**: the family named by the architecture check and its tier (fully
  checked, layout not checked, or review tier), with the list of registered families. A family not on the
  list is unsupported.
- **GGUF**, for runs with GGUF files: how the GPU test served them (engine and pinned
  images) or why it did not, the weight diff against the base, and the scan checks that
  name them.

`lazaret report` includes the same coverage in its Coverage section.
