"""Per-run diagnostics with a separate stderr view."""

from __future__ import annotations

import gzip
import os
import re
import shutil
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from lazaret_ml.config import SECRET_NAMES, Secrets

LOG_NAME = "run.log"
MAX_LOG_BYTES = 50 * 1024 * 1024
_PRIVATE_KEY = re.compile(r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*")
_TOKEN = re.compile(r"\bhf_[A-Za-z0-9]{16,}|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_BEARER = re.compile(r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9_./+=-]+")
_USERINFO = re.compile(r"(?<=://)[^/\s@]+@")


@dataclass(frozen=True)
class Log:
    path: Path
    verbose: int
    secrets: tuple[tuple[str, str], ...]

    def redact(self, message: str) -> str:
        for value, kind in self.secrets:
            message = message.replace(value, f"[redacted:{kind}]")
        message = _PRIVATE_KEY.sub("[redacted:ssh-key]", message)
        message = _TOKEN.sub("[redacted:token]", message)
        message = _BEARER.sub("[redacted:authorization]", message)
        message = _USERINFO.sub("[redacted:url-credentials]@", message)
        return "".join(c if c.isprintable() else repr(c)[1:-1] for c in message)

    def append(self, line: str) -> None:
        # Separate from the state/decision lock. A logger must never hold that lock.
        from lazaret_ml.runs import _FileLock

        data = (line + "\n").encode("utf-8", errors="backslashreplace")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _FileLock(self.path.with_name(".run-log.lock")):
            rotated = None
            if self.path.exists() and self.path.stat().st_size + len(data) > MAX_LOG_BYTES:
                rotated = self.path.with_name(f"run.log.{time.time_ns()}")
                os.replace(self.path, rotated)
            with self.path.open("ab") as out:
                out.write(data)
            if rotated is not None:
                compressed = rotated.with_suffix(rotated.suffix + ".gz")
                temp = compressed.with_suffix(".gz.tmp")
                with rotated.open("rb") as source, gzip.open(temp, "wb") as target:
                    shutil.copyfileobj(source, target)
                os.replace(temp, compressed)
                rotated.unlink()


_current: ContextVar[Log | None] = ContextVar("run_log", default=None)


@contextmanager
def capture(folder: Path, verbose: int, secrets: Secrets, command: str) -> Iterator[None]:
    known = sorted(
        ((value, name.lower()) for name in SECRET_NAMES if (value := secrets.get(name))),
        key=lambda item: -len(item[0]),
    )
    logger = Log(folder / LOG_NAME, verbose, tuple(known))
    token = _current.set(logger)
    start = time.monotonic()
    try:
        emit(f"command {command} started")
        yield
    finally:
        try:
            emit(f"command {command} ended after {time.monotonic() - start:.3f}s")
        finally:
            _current.reset(token)


def emit(message: str, *, debug: bool = False) -> None:
    logger = _current.get()
    if logger is None:
        return
    from lazaret_ml.runs import RunStateError

    level = "DEBUG" if debug else "INFO"
    line = (
        f"{datetime.now(UTC).isoformat(timespec='milliseconds')} {level} {logger.redact(message)}"
    )
    try:
        logger.append(line)
    except (OSError, RunStateError):
        # Diagnostics do not change the gate's verdict or its machine-readable output.
        print("lazaret: could not append to run.log", file=sys.stderr)
    if logger.verbose >= (2 if debug else 1):
        print(line, file=sys.stderr)


@contextmanager
def phase(name: str) -> Iterator[None]:
    start = time.monotonic()
    emit(f"step {name} started")
    try:
        yield
    except BaseException as exc:
        emit(f"step {name} interrupted ({type(exc).__name__})")
        raise
    finally:
        emit(f"step {name} ended after {time.monotonic() - start:.3f}s")


def subprocess_done(executable: str, started: float, outcome: int | str) -> None:
    # Command arguments and child output can contain inline scripts or credentials.
    emit(
        f"subprocess {Path(executable).name} outcome={outcome} duration={time.monotonic() - started:.3f}s"
    )
