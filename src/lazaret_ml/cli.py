"""The ``lazaret`` command.

Every command takes ``--json`` so the web UI and CI read the same output. Errors go
to stderr, or as ``{"error": ...}`` on stdout with ``--json``, with exit code 2.
Commands that are not built yet exit with code 1.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, NoReturn, cast

import typer

from lazaret_ml import __version__
from lazaret_ml.config import (
    DEFAULT_CONFIG_PATH,
    DEFAULT_ENV_FILE,
    ConfigError,
    Settings,
    load_settings,
)
from lazaret_ml.runs import STEP_IDS, Mode, RunState, RunStateError, RunStore, StepId, new_run
from lazaret_ml.source import SourceError, parse_model_ref

TESTING_WARNING = "Testing, not promotable"

app = typer.Typer(
    help="Gate Hugging Face models before they reach the trusted bucket.",
    no_args_is_help=True,
    add_completion=False,
)

JsonOption = Annotated[bool, typer.Option("--json", help="Print JSON instead of text.")]


@dataclass(frozen=True)
class _Paths:
    config: Path
    env_file: Path


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"lazaret {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    ctx: typer.Context,
    config: Annotated[
        Path,
        typer.Option("--config", envvar="LAZARET_CONFIG", help="Path to lazaret.yaml."),
    ] = DEFAULT_CONFIG_PATH,
    env_file: Annotated[
        Path,
        typer.Option("--env-file", envvar="LAZARET_ENV_FILE", help="Path to the .env file."),
    ] = DEFAULT_ENV_FILE,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    ctx.obj = _Paths(config=config, env_file=env_file)


@app.command("config")
def show_config(ctx: typer.Context, json_out: JsonOption = False) -> None:
    """Show the loaded configuration and which secrets are set (never their values)."""
    settings = _settings(ctx, json_out)
    data = {
        "config_path": str(settings.config_path),
        "config": settings.config.model_dump(mode="json"),
        "secrets": {
            name: "set" if is_set else "missing"
            for name, is_set in settings.secrets.status().items()
        },
    }
    if json_out:
        _print_json(data)
        return
    typer.echo(f"Config: {settings.config_path}")
    typer.echo(json.dumps(data["config"], indent=2))
    typer.echo("Secrets:")
    for name, state in cast(dict[str, str], data["secrets"]).items():
        typer.echo(f"  {name}: {state}")


@app.command()
def request(
    ctx: typer.Context,
    model: Annotated[str, typer.Argument(help="Hugging Face model URL or owner/name.")],
    revision: Annotated[
        str | None, typer.Option(help="Branch, tag or commit. Defaults to main.")
    ] = None,
    testing: Annotated[
        bool,
        typer.Option("--testing", help="Testing mode: steps can be skipped; never promotable."),
    ] = False,
    skip: Annotated[
        str | None,
        typer.Option(
            help=f"Comma-separated steps to skip (testing mode only): {', '.join(STEP_IDS)}."
        ),
    ] = None,
    json_out: JsonOption = False,
) -> None:
    """Start a run for a model."""
    settings = _settings(ctx, json_out)
    try:
        ref = parse_model_ref(model, revision)
        run = new_run(
            ref,
            Mode.TESTING if testing else Mode.NORMAL,
            skip=_parse_skip(skip),
        )
        _store(settings).save(run)
    except (SourceError, RunStateError, ValueError) as exc:
        _fail(str(exc), json_out)

    _report(run, json_out)
    if not json_out:
        typer.echo("The pipeline steps are not built yet; the run stays pending.", err=True)


@app.command()
def status(
    ctx: typer.Context,
    run_id: Annotated[str, typer.Argument(help="Run id from `lazaret request`.")],
    json_out: JsonOption = False,
) -> None:
    """Show where a run is and what blocks promotion."""
    settings = _settings(ctx, json_out)
    try:
        run = _store(settings).load(run_id)
    except RunStateError as exc:
        _fail(str(exc), json_out)
    _report(run, json_out)


@app.command()
def checks(
    run_id: Annotated[str, typer.Argument()],
    step: Annotated[str | None, typer.Option(help="Only this step.")] = None,
    json_out: JsonOption = False,
) -> None:
    """List the checks of a run."""
    _not_built("checks", json_out)


@app.command()
def approve(
    run_id: Annotated[str, typer.Argument()],
    reason: Annotated[str, typer.Option(help="Why this is approved.")],
    json_out: JsonOption = False,
) -> None:
    """Approve a run that is waiting for review."""
    _not_built("approve", json_out)


@app.command()
def reject(
    run_id: Annotated[str, typer.Argument()],
    reason: Annotated[str, typer.Option(help="Why this is rejected.")],
    json_out: JsonOption = False,
) -> None:
    """Reject a run."""
    _not_built("reject", json_out)


@app.command()
def verify(
    location: Annotated[str, typer.Argument(help="s3:// path of a promoted model.")],
    json_out: JsonOption = False,
) -> None:
    """Verify the signature and manifest of a promoted model."""
    _not_built("verify", json_out)


def _settings(ctx: typer.Context, json_out: bool) -> Settings:
    paths = cast(_Paths, ctx.obj)
    try:
        return load_settings(paths.config, paths.env_file)
    except ConfigError as exc:
        _fail(str(exc), json_out)


def _store(settings: Settings) -> RunStore:
    runs_dir = settings.config.runs_dir
    if not runs_dir.is_absolute():
        runs_dir = settings.config_path.parent / runs_dir
    return RunStore(runs_dir)


def _parse_skip(skip: str | None) -> list[StepId]:
    if not skip:
        return []
    names = [name.strip() for name in skip.split(",") if name.strip()]
    unknown = [name for name in names if name not in STEP_IDS]
    if unknown:
        raise ValueError(f"unknown step(s): {', '.join(unknown)}; steps are {', '.join(STEP_IDS)}")
    return cast(list[StepId], names)


def _report(run: RunState, json_out: bool) -> None:
    blockers = run.promotion_blockers()
    if run.mode is Mode.TESTING:
        typer.secho(TESTING_WARNING, fg=typer.colors.YELLOW, err=True)
    if json_out:
        data: dict[str, Any] = run.model_dump(mode="json")
        data["promotable"] = not blockers
        data["blockers"] = blockers
        _print_json(data)
        return

    commit = run.source.commit or "commit not pinned yet"
    typer.echo(f"Run      {run.run_id}")
    typer.echo(f"Model    {run.source.repo_id} @ {run.source.requested_revision} ({commit})")
    typer.echo(f"Mode     {run.mode.value}")
    typer.echo("Steps")
    for step in run.steps:
        typer.echo(f"  {step.id:<12} {step.status.value}")
    if blockers:
        typer.echo("Promotion blocked:")
        for blocker in blockers:
            typer.echo(f"  - {blocker}")
    else:
        typer.echo("Promotion: nothing blocks it")


def _print_json(data: object) -> None:
    typer.echo(json.dumps(data, indent=2))


def _fail(message: str, json_out: bool, code: int = 2) -> NoReturn:
    if json_out:
        _print_json({"error": message})
    else:
        typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _not_built(command: str, json_out: bool) -> NoReturn:
    _fail(f"`lazaret {command}` is not built yet", json_out, code=1)
