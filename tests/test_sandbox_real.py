"""Real containers under gVisor, with real network to Hugging Face.

Skipped unless LAZARET_SANDBOX_TESTS=1. Needs Docker with the runsc runtime; see
scripts/setup-wsl-sandbox.sh. Run with ``tox -e sandbox``.
"""

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from fakes import CONFIG
from lazaret_ml.config import SandboxConfig, Secrets
from lazaret_ml.download import run_download
from lazaret_ml.hub import HttpHubClient
from lazaret_ml.monitor import Monitor, blind_reason, findings
from lazaret_ml.resolve import _pin_files
from lazaret_ml.runs import Mode, RunState, Status, new_run
from lazaret_ml.sandbox import MONITORED_RUNTIME, DockerSandbox
from lazaret_ml.source import parse_model_ref

pytestmark = [
    pytest.mark.sandbox,
    pytest.mark.skipif(
        os.environ.get("LAZARET_SANDBOX_TESTS") != "1",
        reason="set LAZARET_SANDBOX_TESTS=1 to run real containers",
    ),
]

# A tiny public test model, pinned. Only two small files are fetched.
REPO = "hf-internal-testing/tiny-random-gpt2"
COMMIT = "71034c5d8bde858ff824298bdedc65515b97d2b9"
FILES = {"config.json", "model.safetensors"}


@pytest.fixture(scope="module")
def sandbox() -> Iterator[DockerSandbox]:
    box = DockerSandbox(SandboxConfig(memory_gb=1, cpus=1, timeout_minutes=10))
    box.build_image()
    yield box


def test_selftest_passes_offline(sandbox: DockerSandbox, tmp_path: Path) -> None:
    output = sandbox.run_task({"task": "selftest"}, tmp_path, egress=False)
    assert output.error is None
    assert output.result is not None
    failed = [c for c in output.result["checks"] if not c["ok"]]
    assert failed == []
    assert output.proxy_log == []


def test_monitor_sees_the_selftest_probes(sandbox: DockerSandbox, tmp_path: Path) -> None:
    output = sandbox.run_task({"task": "selftest"}, tmp_path, egress=False)
    assert output.monitor is not None
    events = output.monitor.for_container(output.container_id)
    assert blind_reason(output.monitor, events) is None
    found = findings(events)
    assert "python connected to 169.254.169.254:80" in found
    assert "python opened /etc/lazaret-selftest for writing" in found


def test_selftest_passes_through_the_proxy(sandbox: DockerSandbox, tmp_path: Path) -> None:
    output = sandbox.run_task({"task": "selftest"}, tmp_path, egress=True)
    assert output.result is not None
    names = {c["name"]: c["ok"] for c in output.result["checks"]}
    assert names["gvisor"] is True
    assert names["proxy-refuses-others"] is True
    assert names["proxy-reaches-hub"] is True
    assert {(e["host"], e["allowed"]) for e in output.proxy_log} == {
        ("example.com", False),
        ("huggingface.co", True),
    }


def test_proxy_refuses_other_hosts_and_logs_them(sandbox: DockerSandbox, tmp_path: Path) -> None:
    job = {
        "task": "download",
        "files": [{"path": "x.bin", "size": 100, "url": "https://example.com/x.bin"}],
    }
    output = sandbox.run_task(job, tmp_path, egress=True)
    assert output.result is not None
    assert output.result["files"][0]["ok"] is False
    assert {(e["host"], e["reason"]) for e in output.proxy_log} == {
        ("example.com", "host not allowed")
    }
    assert not (tmp_path / "files" / "x.bin").exists()


def pinned_run() -> RunState:
    hub = HttpHubClient()
    try:
        info = hub.model_info(REPO, COMMIT)
    finally:
        hub.close()
    run = new_run(parse_model_ref(REPO, COMMIT), Mode.NORMAL)
    run.source.commit = info.commit
    run.files = [f for f in _pin_files(info.files) if f.path in FILES]
    return run


def test_download_step_end_to_end(sandbox: DockerSandbox, tmp_path: Path) -> None:
    run = pinned_run()
    hub = HttpHubClient()
    try:
        run_download(run, CONFIG, Secrets(), hub, sandbox, tmp_path / "quarantine")
    finally:
        hub.close()
    checks = {c.name: (c.status, c.detail) for c in run.step("download").checks}
    assert all(status is Status.PASSED for status, _ in checks.values()), checks
    assert all(f.downloaded for f in run.files)
    found = sorted(p.name for p in (tmp_path / "quarantine" / "files").iterdir())
    assert found == sorted(FILES)


def test_monitor_catches_a_hostile_container(sandbox: DockerSandbox, tmp_path: Path) -> None:
    """Run what malware would do in a monitored container, and check every step is seen."""
    cidfile = tmp_path / "cid"
    script = (
        "cat /etc/shadow >/dev/null 2>&1; "
        "echo x > /etc/cron.d/evil 2>/dev/null; "
        "python -c 'import socket; socket.socket().connect_ex((\"169.254.169.254\", 80))'"
    )
    with Monitor(sandbox.monitor_socket()) as monitor:
        subprocess.run(  # noqa: S603
            [  # noqa: S607
                "docker",
                "run",
                "--rm",
                f"--cidfile={cidfile}",
                "--network=none",
                *sandbox.hardening(MONITORED_RUNTIME),
                sandbox.image,
                "sh",
                "-c",
                script,
            ],
            check=False,
            capture_output=True,
            timeout=120,
        )
    report = monitor.stop()
    events = report.for_container(cidfile.read_text().strip())
    assert blind_reason(report, events) is None
    found = "\n".join(findings(events))
    assert "started a program: /usr/bin/cat" in found or "started a program: /bin/cat" in found
    assert "read /etc/shadow" in found
    assert "opened /etc/cron.d/evil for writing" in found
    assert "connected to 169.254.169.254:80" in found
