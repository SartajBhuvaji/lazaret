"""Read-only Hub previews. Never persist the partial resolve step."""

from datetime import UTC, datetime
from math import ceil
from typing import Any

from lazaret_ml.config import Settings
from lazaret_ml.hub.client import HubClient
from lazaret_ml.runs import RunState, Status
from lazaret_ml.steps.download import GB, files_to_download, size_refusal
from lazaret_ml.steps.resolve import resolve_metadata


def preview(run: RunState, settings: Settings, hub: HubClient, *, plan: bool) -> dict[str, Any]:
    config = settings.config
    info = resolve_metadata(run, config, settings.secrets, hub, datetime.now(UTC))
    checks = [
        {"name": c.name, "status": c.status.value, "detail": c.detail}
        for c in run.step("resolve").checks
    ]
    report: dict[str, Any] = {
        "scope": "plan" if plan else "inspect",
        "model": run.source.repo_id,
        "revision": run.source.requested_revision,
        "commit": run.source.commit,
        "checks": checks,
        "deferred": [
            "remote code and configuration",
            "base verification",
            "scans and runtime checks",
        ],
    }
    if info is not None and run.source.commit:
        arch = info.config.get("architectures")
        architecture = arch[0] if isinstance(arch, list) and arch else info.config.get("model_type")
        report.update(
            architecture=architecture if isinstance(architecture, str) else None,
            license=info.license,
            safetensors_parameters=info.safetensors_parameters,
            gpu_provider=config.gpu_test.provider,
            declared_bases=list(info.base_models),
            python_files=sum(f.path.lower().endswith(".py") for f in info.files),
            repository_bytes=sum(f.size for f in info.files),
        )
        if plan:
            wanted, skipped = files_to_download(run, config)
            selected = {f.path for f in wanted}
            total = sum(f.size for f in wanted)
            folder = settings.config_path.parent / config.runs_dir
            refusal = size_refusal(total, config, folder)
            checks.append(
                {
                    "name": "download-budget",
                    "status": "failed" if refusal else "passed",
                    "detail": refusal.detail
                    if refusal
                    else "within download and local disk limits",
                }
            )
            report.update(
                download_bytes=total,
                download_limit_bytes=int(config.download.max_total_gb * GB),
                required_local_bytes=ceil(total * config.download.disk_factor),
                files_to_download=len(wanted),
                unscanned_files=[f.path for f in skipped],
                files=[
                    {
                        "path": f.path,
                        "bytes": f.size,
                        "kind": f.kind,
                        "action": "skip"
                        if f.path not in selected
                        else "scan-only"
                        if f.left_out
                        else "intake",
                    }
                    for f in run.files
                ],
            )
    report["blocked"] = any(c["status"] == Status.FAILED.value for c in checks)
    return report


def render(report: dict[str, Any]) -> str:
    lines = [f"Model  {report['model']}", f"Commit  {report['commit'] or 'unresolved'}"]
    if "architecture" in report:
        counts = report["safetensors_parameters"]
        parameters = ", ".join(f"{n:,} {dtype}" for dtype, n in counts.items())
        lines.extend(
            [
                f"Safetensors parameters  {parameters or 'unknown'}",
                f"GPU test provider  {report['gpu_provider']}",
                f"Architecture  {report['architecture'] or 'unknown'}",
                f"Declared bases  {', '.join(report['declared_bases']) or 'none'}",
                f"Python files  {report['python_files']}",
                f"Repository  {report['repository_bytes'] / GB:.3f} GiB",
            ]
        )
    if "download_bytes" in report:
        lines.extend(
            [
                f"Download  {report['download_bytes'] / GB:.3f} GiB in {report['files_to_download']} files",
                f"Local disk required  {report['required_local_bytes'] / GB:.3f} GiB",
                f"Left out without scanning  {len(report['unscanned_files'])}",
            ]
        )
        lines.extend(f"{f['action']:10} {f['bytes']:>14}  {f['path']}" for f in report["files"])
    lines.extend(f"{c['status']:8} {c['name']}  {c['detail']}" for c in report["checks"])
    lines.append("Deferred checks include " + ", ".join(report["deferred"]))
    lines.append("Blocked" if report["blocked"] else "No preflight blockers. Full intake required.")
    return "\n".join("".join(ch if ch.isprintable() else "?" for ch in line) for line in lines)
