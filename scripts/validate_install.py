"""Exercise two released wheels in a disposable Linux workspace. See docs/installation.md."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).with_name("installation_fixture.py").resolve()
WORKFLOW = "https://github.com/SartajBhuvaji/lazaret/.github/workflows/release.yml@refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"
WORKER = "ghcr.io/sartajbhuvaji/lazaret-worker"
REVIEWER = "reviewer@example.invalid"


def command(*args: str, code: int = 0, cwd: Path | None = None) -> str:
    result = subprocess.run(  # noqa: S603 - explicit arguments, no shell
        args,
        cwd=cwd,
        text=True,
        stdout=subprocess.PIPE,
        timeout=1200,
    )
    if result.returncode != code:
        raise RuntimeError(f"{args[:3]} returned {result.returncode}: {result.stdout[-1500:]}")
    return result.stdout.strip()


def install(env: Path, version: str, *, fresh: bool) -> str:
    if fresh:
        command("uv", "venv", "--python", sys.executable, str(env))
    python = str(env / "bin/python")
    command(
        "uv",
        "pip",
        "install",
        "--refresh-package",
        "lazaret-ml",
        "--quiet",
        "--python",
        python,
        "--only-binary",
        ":all:",
        "--index-url",
        "https://pypi.org/simple",
        f"lazaret-ml[promote]=={version}",
    )
    command("uv", "pip", "check", "--python", python)
    if command(str(env / "bin/lazaret"), "--version") != f"lazaret {version}":
        raise RuntimeError("unexpected CLI version")
    image = command(
        python,
        "-I",
        "-c",
        "from lazaret_ml.sandbox.docker import published_image; print(published_image())",
    )
    if not re.fullmatch(re.escape(WORKER) + r"@sha256:[0-9a-f]{64}", image):
        raise RuntimeError("missing or unexpected worker pin")
    print(version, image, flush=True)
    return image


def check_worker(env: Path, image: str, work: Path) -> None:
    command(
        "cosign",
        "verify",
        image,
        "--certificate-identity",
        WORKFLOW,
        "--certificate-oidc-issuer",
        ISSUER,
    )
    command("docker", "pull", "--quiet", image)
    command(str(env / "bin/lazaret"), "sandbox", "check", cwd=work)
    print("Worker signature, digest pull and sandbox checks passed", flush=True)


def setup(work: Path) -> None:
    work.mkdir()
    private = work / "signing.pem"
    command(
        "openssl",
        "genpkey",
        "-algorithm",
        "EC",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-out",
        str(private),
    )
    command("openssl", "pkey", "-in", str(private), "-pubout", "-out", str(work / "public.pem"))
    config = {
        "storage": {
            "trusted_bucket": (work / "bucket").as_uri(),
            "quarantine_bucket": "s3://unused/quarantine/",
            "require_object_lock": False,
            "region": "us-west-2",
        },
        "policy": {"allowed_formats": ["gguf"], "allowed_licenses": ["mit"]},
        "approvals": {"approvers": [REVIEWER]},
        "signing": {"method": "key", "key_file": str(private)},
    }
    (work / "lazaret.yaml").write_text(json.dumps(config), encoding="utf8")


def cli(env: Path, work: Path, *args: str, code: int = 0) -> dict[str, Any]:
    entry = (
        [str(env / "bin/python"), "-I", str(FIXTURE)]
        if args[0] == "request"
        else [str(env / "bin/lazaret")]
    )
    data = json.loads(command(*entry, *args, "--json", cwd=work, code=code))
    if not isinstance(data, dict):
        raise RuntimeError("expected a CLI report")
    return data


def request(env: Path, work: Path) -> str:
    result = cli(env, work, "request", "fixture/tiny")
    warnings = {
        f"{s['id']}/{c['name']}": c["routine"]
        for s in result["steps"]
        for c in s["checks"]
        if c["status"] == "warning"
    }
    if result["decision"] != "needs-review" or warnings != {
        "weight-diff/base": True,
        "gpu-test/machine": True,
    }:
        raise RuntimeError(f"unexpected gate: {warnings} {result['blockers']}")
    return str(result["run_id"])


def verify(env: Path, work: Path, run_id: str, destination: str) -> None:
    state = cli(env, work, "status", run_id)
    if state["decision"] != "promoted" or not state["review"]["complete"]:
        raise RuntimeError("promoted state or sign-off missing")
    result = cli(
        env,
        work,
        "verify",
        state["promoted"]["location"],
        "--public-key",
        "public.pem",
        "--to",
        destination,
    )
    if not result["verified"] or result["run_id"] != run_id:
        raise RuntimeError("consumer verification failed")


def snapshot(work: Path) -> dict[Path, bytes]:
    return {
        p: hashlib.sha256(p.read_bytes()).digest()
        for name in ("runs", "bucket")
        for p in (work / name).rglob("*")
        if p.is_file()
    }


def exercise(root: Path, previous: str, current: str) -> None:
    env = root / "upgrade"
    clean = root / "clean"
    work = root / "case"
    setup(work)
    before = install(env, previous, fresh=True)
    after = install(clean, current, fresh=True)
    check_worker(env, before, work)
    run_id = request(env, work)
    print("Baseline request awaiting two routine sign-offs", flush=True)
    saved = snapshot(work)
    check_worker(clean, after, work)
    if install(env, current, fresh=False) != after:
        raise RuntimeError("upgraded worker differs from clean installation")
    if cli(env, work, "status", run_id)["decision"] != "needs-review" or snapshot(work) != saved:
        raise RuntimeError("existing run changed during upgrade")
    approved = cli(
        env,
        work,
        "approve",
        run_id,
        "--routine",
        "--by",
        REVIEWER,
        "--reason",
        "Fixture has no base and GGUF cannot use the GPU loader",
    )
    if approved["decision"] != "promotable":
        raise RuntimeError("review did not clear the fixture")
    cli(env, work, "promote", run_id)
    verify(clean, work, run_id, "clean-copy")
    print("Upgraded publisher verified by clean installation", flush=True)
    rejected = request(clean, work)
    cli(clean, work, "reject", rejected, "--by", REVIEWER, "--reason", "Rollback fixture")
    saved = snapshot(work)
    if install(env, previous, fresh=False) != before:
        raise RuntimeError("rollback changed the worker pin")
    verify(env, work, run_id, "rollback-copy")
    if cli(env, work, "status", rejected, code=1)["decision"] != "rejected":
        raise RuntimeError("rollback lost a rejection")
    if snapshot(work) != saved:
        raise RuntimeError("rollback changed saved files")
    if cli(env, work, "promote", rejected, code=1)["decision"] != "rejected":
        raise RuntimeError("rollback allowed a rejected run")
    print("Rollback preserved publication and rejection", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous")
    parser.add_argument("current")
    args = parser.parse_args()
    for version in (args.previous, args.current):
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            parser.error("expected a released version such as 0.68.1")
    if tuple(map(int, args.previous.split("."))) >= tuple(map(int, args.current.split("."))):
        parser.error("the second release must be newer")
    os.umask(0o077)
    for name in ("PYTHONPATH", "PYTHONHOME", "LAZARET_SIGNING_KEY_PASSWORD", "HF_TOKEN"):
        os.environ.pop(name, None)
    os.environ["LAZARET_STATE_KEY"] = secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix="lazaret-install-") as tmp:
        root = Path(tmp).resolve()
        os.chdir(root)
        exercise(root, args.previous, args.current)


if __name__ == "__main__":
    main()
