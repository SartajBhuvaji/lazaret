"""Push the worker image to its registry tag, retrying what is worth retrying.

    python scripts/push_image.py ghcr.io/OWNER/lazaret-worker:VERSION

Prints, and writes as ``image=`` to $GITHUB_OUTPUT, the pushed image by digest
(``REPO@sha256:...``). Expects ``docker login`` to have been done; it never sees a
credential.

The same local image is pushed under the same tag on every attempt (three in all, with
a pause before each retry). A timeout, a reset connection, a rate limit or a server
error is retried; an authorization, configuration or unknown error stops at once. Before
each attempt the registry is asked what the tag holds: nothing yet, push; this very
image, done (a push that landed although the client gave up); anything else, stop,
since a release tag is never overwritten. After a push the registry must report this
image's digest, or nothing is published.

Digests: with Docker's containerd image store, as on the release runner, an image's ID
is the digest the registry stores. With the older store it is not, and the pushed digest
is read from the image's repo digests instead.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

ATTEMPTS = 3
PAUSES = (10.0, 30.0)  # before the second and the third attempt

_PERMANENT = re.compile(
    r"unauthori[sz]ed|denied|forbidden|failed to authorize|\b40[13]\b|invalid reference|"
    r"manifest invalid|digest invalid|no such image|does not exist",
    re.IGNORECASE,
)
_TRANSIENT = re.compile(
    r"time(d)? ?out|deadline exceeded|connection (reset|refused)|broken pipe|\bEOF\b|"
    r"TLS handshake|\b429\b|too ?many ?requests|\b50[0234]\b|bad gateway|"
    r"service unavailable|internal server error|temporar|no such host|"
    r"server misbehaving|i/o timeout",
    re.IGNORECASE,
)


@dataclass
class Output:
    code: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[list[str]], Output]


class PushError(Exception):
    """Nothing was published, or what is there is not this image: stop the release."""


class Transient(Exception):
    pass


def classify(message: str) -> Exception:
    """A failure worth retrying (Transient) or not (PushError). Anything not known to be
    transient stops at once."""
    text = message.strip()[-500:] or "no error output"
    if _PERMANENT.search(text):
        return PushError(text)
    if _TRANSIENT.search(text):
        return Transient(text)
    return PushError(f"unrecognised failure, not retried: {text}")


def _run(command: list[str]) -> Output:
    done = subprocess.run(command, capture_output=True, text=True)  # noqa: S603 - argv built here
    return Output(done.returncode, done.stdout, done.stderr)


def split(ref: str) -> tuple[str, str]:
    repo, sep, tag = ref.rpartition(":")
    if not sep or "/" in tag or not repo or "@" in ref:
        raise PushError(f"not a REPO:TAG reference: {ref}")
    return repo, tag


def local_digests(run: Runner, ref: str) -> set[str]:
    """The digests the local image is known by: its ID and its repo digests here."""
    repo, _ = split(ref)
    out = run(["docker", "image", "inspect", "--format", "{{json .}}", ref])
    if out.code != 0:
        raise PushError(f"no local image {ref}: {out.stderr.strip()[-300:]}")
    data = json.loads(out.stdout)
    found = {data["Id"]} if data.get("Id") else set()
    for pinned in data.get("RepoDigests") or []:
        name, _, digest = pinned.partition("@")
        if name == repo and digest:
            found.add(digest)
    return found


def remote_digest(run: Runner, ref: str) -> str | None:
    """What the registry holds under ``ref``: its digest, or None for nothing."""
    out = run(["docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", ref])
    if out.code != 0:
        message = out.stderr or out.stdout
        if re.search(r"\bnot found\b|manifest unknown", message) and not _PERMANENT.search(message):
            return None
        raise classify(message)
    digest = json.loads(out.stdout).get("digest", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise PushError(f"the registry reports an unexpected digest for {ref}: {digest!r}")
    return str(digest)


def publish(
    ref: str,
    run: Runner = _run,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> str:
    repo, _ = split(ref)
    for attempt in range(1, ATTEMPTS + 1):
        try:
            mine = local_digests(run, ref)
            there = remote_digest(run, ref)
            if there is not None:
                if there in mine:
                    log(f"{ref} already holds this image ({there})")
                    return f"{repo}@{there}"
                raise PushError(
                    f"{ref} already holds {there}, not this image ({', '.join(sorted(mine))}); "
                    "a release tag is never overwritten"
                )
            log(f"pushing {ref} (attempt {attempt} of {ATTEMPTS})")
            pushed = run(["docker", "push", ref])
            if pushed.code != 0:
                raise classify(pushed.stderr or pushed.stdout)
            there = remote_digest(run, ref)
            mine = local_digests(run, ref)
            if there is None or there not in mine:
                raise PushError(
                    f"after the push the registry reports {there} for {ref}, "
                    f"not this image ({', '.join(sorted(mine))})"
                )
            log(f"pushed {ref} as {there}")
            return f"{repo}@{there}"
        except Transient as exc:
            if attempt == ATTEMPTS:
                # The last push might have landed with no acknowledgement.
                # Check once more without issuing another write.
                try:
                    there = remote_digest(run, ref)
                except Transient as check:
                    raise PushError(f"final registry check failed: {check}") from check
                if there is not None:
                    if there not in local_digests(run, ref):
                        raise PushError(f"conflicting digest for {ref}: {there}") from exc
                    return f"{repo}@{there}"
                raise PushError(f"gave up after {ATTEMPTS} attempts: {exc}") from None
            pause = PAUSES[attempt - 1]
            log(f"attempt {attempt} failed, retrying in {pause:.0f}s: {exc}")
            sleep(pause)
    raise AssertionError("unreachable")


def main(argv: Sequence[str]) -> int:
    try:
        image = publish(argv[0])
    except PushError as exc:
        print(f"::error::{exc}")
        return 1
    print(image)
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write(f"image={image}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
