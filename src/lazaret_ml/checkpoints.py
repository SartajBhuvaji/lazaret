"""Host-side checkpoints for public files with a pinned SHA-256.

Only one range at a time is mounted into a worker. The cache stays outside
every sandbox. Its contents are untrusted until the whole file matches the pin.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

from lazaret_ml.paths import linked_part
from lazaret_ml.runs import PinnedFile


class CheckpointError(Exception):
    pass


def _directory(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or not path.is_dir():
        raise CheckpointError("unsafe checkpoint directory")


def _regular(path: Path, length: int) -> bool:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise CheckpointError("unsafe checkpoint file")
    return info.st_size == length


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@dataclass(frozen=True)
class Checkpoints:
    root: Path
    chunk: int

    _used: list[Path] = field(default_factory=list, init=False)

    def clear(self) -> None:
        """Remove this request's ranges only after all download checks passed."""
        for path in self._used:
            with suppress(OSError):
                path.unlink(missing_ok=True)
                path.parent.rmdir()
        self._used.clear()

    def eligible(self, file: PinnedFile) -> bool:
        return bool(file.sha256) and file.size > self.chunk

    def assemble(
        self,
        repo: str,
        commit: str,
        file: PinnedFile,
        quarantine: Path,
        fetch: Callable[[Path, int, int], None],
    ) -> int:
        """Fetch missing ranges and return the number of bytes reused."""
        key = json.dumps([repo, commit, file.path, file.size, file.sha256, self.chunk])
        directory = self.root / hashlib.sha256(key.encode()).hexdigest()
        _directory(self.root)
        _directory(directory)
        reused = 0
        parts: list[Path] = []
        # Reuse one scratch mount so remote sync removes the previous range.
        with tempfile.TemporaryDirectory(dir=quarantine.parent) as tmp:
            stage = Path(tmp)
            for start in range(0, file.size, self.chunk):
                length = min(file.size - start, self.chunk)
                for saved in directory.glob(f"{start}.*"):
                    if _regular(saved, length) and saved.suffix == "." + _digest(saved):
                        reused += length
                        parts.append(saved)
                        break
                    saved.unlink()
                else:
                    fetch(stage, start, length)
                    part = stage / "files/part"
                    if linked_part(stage, "files/part") or not _regular(part, length):
                        raise CheckpointError("invalid checkpoint range file")
                    saved = directory / f"{start}.{_digest(part)}"
                    with part.open("r+b") as stream:
                        os.fsync(stream.fileno())
                    os.replace(part, saved)
                    if os.name == "posix":
                        fd = os.open(directory, os.O_RDONLY)
                        try:
                            os.fsync(fd)
                        finally:
                            os.close(fd)
                    parts.append(saved)

        relative = f"files/{file.path}"
        target = quarantine / relative
        if (
            linked_part(quarantine, relative)
            or quarantine.resolve() not in target.resolve().parents
        ):
            raise CheckpointError("unsafe download path")
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with target.open("xb") as out:
            for part in parts:
                with part.open("rb") as stream:
                    while data := stream.read(1024 * 1024):
                        digest.update(data)
                        out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != file.sha256:
            for part in parts:
                part.unlink(missing_ok=True)
            target.unlink()
            raise CheckpointError("assembled file does not match the pinned SHA-256")
        self._used.extend(parts)
        return reused
