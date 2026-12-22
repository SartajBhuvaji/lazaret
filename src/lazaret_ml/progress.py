"""Step progress on stderr while a command works on a run. The report still goes to stdout."""

from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import typer

from lazaret_ml import guidance
from lazaret_ml.runs import Status, Step

STATUS_COLORS = {
    Status.RUNNING: typer.colors.CYAN,
    Status.PASSED: typer.colors.GREEN,
    Status.WARNING: typer.colors.YELLOW,
    Status.FAILED: typer.colors.RED,
    Status.SKIPPED: typer.colors.MAGENTA,
}
TICK = 1.0


class Progress:
    """Prints a line as each step starts and ends. On a terminal the running step is one
    line with a clock; anywhere else (CI, a file) every line is final."""

    def __init__(self, total: int, *, shown: bool, live: bool | None = None) -> None:
        self.total = total
        self.shown = shown
        self.live = shown and (sys.stderr.isatty() if live is None else live)
        self.number = 0

    @contextmanager
    def step(self, name: str, result: Callable[[], Step]) -> Iterator[None]:
        if not self.shown:
            yield
            return
        self.number += 1
        label = f"[{self.number}/{self.total}] {name:<12}"
        start = time.monotonic()
        done = threading.Event()
        ticker = threading.Thread(target=self._tick, args=(label, start, done), daemon=True)
        if self.live:
            ticker.start()
        else:
            typer.echo(f"{label} started", err=True)
        finished = False
        try:
            yield
            finished = True
        finally:
            done.set()
            if self.live:
                ticker.join()
                typer.echo("\r\x1b[K", nl=False, err=True)
            took = guidance.duration(time.monotonic() - start)
            typer.echo(f"{label} ", nl=False, err=True)
            if finished:
                step = result()
                color = STATUS_COLORS.get(step.status)
                typer.secho(f"{step.status.value:<8}", fg=color, nl=False, err=True)
            else:
                typer.secho("stopped ", fg=typer.colors.RED, nl=False, err=True)
            typer.echo(f" {took}", err=True)

    def _tick(self, label: str, start: float, done: threading.Event) -> None:
        while True:
            took = guidance.duration(time.monotonic() - start)
            typer.echo(f"\r\x1b[K{label} running  {took}", nl=False, err=True)
            if done.wait(TICK):
                return
