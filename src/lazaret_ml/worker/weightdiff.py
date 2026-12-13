"""Compare a fine-tune's tensors with its base model's. Runs in the worker.

Both sides are safetensors, read with the strict header checks of :mod:`lazaret_ml.formats.headers`
and streamed in chunks, so memory stays small whatever the tensor size. For every tensor
name the two share with the same shape and a float dtype, the result gives:

- the relative change, ``|a - b| / |b|`` (L2 norms),
- the cosine similarity of ``a`` and ``b``, and
- for matrices up to :data:`MAX_SPECTRAL` values, the share of the change ``a - b`` that
  lies in its single largest direction (``s1^2 / |a - b|^2``, by power iteration). A
  fine-tune spreads its change over many directions; a rank-one edit, the way ROME-style
  model edits plant a fact or a trigger, puts it in one.

Nothing here decides anything: the host reads these numbers (see
:mod:`lazaret_ml.steps.weight_diff`).
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from lazaret_ml.formats import headers
from lazaret_ml.formats.tensors import TensorError

FLOATS = {"F64": 8, "F32": 4, "F16": 2, "BF16": 2}
CHUNK_ITEMS = 4 * 1024 * 1024
# The top-direction share needs the whole change in memory: up to 1 GB as float32.
MAX_SPECTRAL = 256 * 1024 * 1024
POWER_STEPS = 30


@dataclass(frozen=True)
class Entry:
    path: Path
    dtype: str
    shape: tuple[int, ...]
    offset: int
    nbytes: int


def index(folder: Path, files: list[str]) -> dict[str, Entry]:
    """Every tensor in the given safetensors files, by name. Duplicates are an error."""
    found: dict[str, Entry] = {}
    for rel in files:
        path = folder / rel
        if folder.resolve() not in path.resolve().parents:
            raise TensorError(f"{rel}: path leaves the folder")
        header, data_size = headers.read_header(path)
        entries = dict(header)
        errors: list[str] = []
        names = headers.check_header(entries, data_size, errors)
        if errors:
            raise TensorError(f"{rel}: " + "; ".join(errors[: headers.MAX_ERRORS]))
        start = path.stat().st_size - data_size
        for name in names:
            if name in found:
                raise TensorError(f"{name[:100]}: in more than one file")
            entry = entries[name]
            begin, end = entry["data_offsets"]
            found[name] = Entry(
                path, entry["dtype"], tuple(entry["shape"]), start + begin, end - begin
            )
    return found


def _floats(entry: Entry) -> Iterator[np.ndarray[Any, np.dtype[np.float64]]]:
    """The tensor's values as float64, CHUNK_ITEMS at a time."""
    size = FLOATS[entry.dtype]
    total = entry.nbytes // size
    with entry.path.open("rb") as handle:
        handle.seek(entry.offset)
        done = 0
        while done < total:
            count = min(CHUNK_ITEMS, total - done)
            raw = handle.read(count * size)
            if len(raw) != count * size:
                raise TensorError("file ends inside a tensor")
            yield _decode(raw, entry.dtype)
            done += count


def _decode(raw: bytes, dtype: str) -> np.ndarray[Any, np.dtype[np.float64]]:
    if dtype == "BF16":
        bits = np.frombuffer(raw, dtype="<u2").astype(np.uint32) << 16
        return bits.view("<f4").astype(np.float64)
    native = {"F64": "<f8", "F32": "<f4", "F16": "<f2"}[dtype]
    return np.frombuffer(raw, dtype=native).astype(np.float64)


def _pairs(
    a: Entry, b: Entry
) -> Iterator[tuple[np.ndarray[Any, np.dtype[np.float64]], np.ndarray[Any, np.dtype[np.float64]]]]:
    left, right = _floats(a), _floats(b)
    buffer = np.empty(0)
    for chunk in left:
        while buffer.size < chunk.size:
            buffer = np.concatenate([buffer, next(right)])
        yield chunk, buffer[: chunk.size]
        buffer = buffer[chunk.size :]


def compare_tensor(a: Entry, b: Entry) -> tuple[float | None, float | None]:
    """(relative change, cosine) of ``a`` against ``b``; None where undefined."""
    ab = aa = bb = dd = 0.0
    for x, y in _pairs(a, b):
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            return None, None
        ab += float(np.dot(x, y))
        aa += float(np.dot(x, x))
        bb += float(np.dot(y, y))
        d = x - y
        dd += float(np.dot(d, d))
    rel = math.sqrt(dd / bb) if bb > 0 else (0.0 if dd == 0 else None)
    cos = ab / math.sqrt(aa * bb) if aa > 0 and bb > 0 else None
    return rel, cos


def top_share(a: Entry, b: Entry) -> float | None:
    """The share of the change ``a - b`` in its largest singular direction."""
    rows = a.shape[0]
    cols = math.prod(a.shape[1:])
    if rows * cols > MAX_SPECTRAL or rows == 0 or cols == 0:
        return None
    delta = np.empty(rows * cols, dtype=np.float32)
    done = 0
    for x, y in _pairs(a, b):
        delta[done : done + x.size] = x - y
        done += x.size
    matrix = delta.reshape(rows, cols)
    total = float(np.dot(delta.astype(np.float64), delta.astype(np.float64)))
    if total == 0 or not math.isfinite(total):
        return None
    vector = np.random.default_rng(0).normal(size=cols).astype(np.float32)
    top = 0.0
    for _ in range(POWER_STEPS):
        left = matrix @ vector
        vector = matrix.T @ left
        norm = float(np.linalg.norm(vector))
        if norm == 0:
            return 0.0
        vector /= norm
        top = float(np.linalg.norm(matrix @ vector)) ** 2
    return min(top / total, 1.0)


def compare(
    candidate: Path, candidate_files: list[str], base: Path, base_files: list[str]
) -> dict[str, Any]:
    ours = index(candidate, candidate_files)
    theirs = index(base, base_files)
    tensors: dict[str, list[float | int | None]] = {}
    shape_differs: dict[str, list[list[int]]] = {}
    not_float = sorted(n for n, e in ours.items() if e.dtype not in FLOATS)
    for name in sorted(set(ours) & set(theirs)):
        a, b = ours[name], theirs[name]
        if a.dtype not in FLOATS or b.dtype not in FLOATS:
            continue
        if a.shape != b.shape:
            shape_differs[name] = [list(a.shape), list(b.shape)]
            continue
        rel, cos = compare_tensor(a, b)
        share = top_share(a, b) if len(a.shape) >= 2 and rel else None
        tensors[name] = [rel, cos, len(a.shape), share]
    return {
        "ok": True,
        "tensors": tensors,
        "shape_differs": shape_differs,
        "only_candidate": sorted(set(ours) - set(theirs)),
        "only_base": sorted(set(theirs) - set(ours)),
        "not_float": not_float,
        "candidate_count": len(ours),
        "base_count": len(theirs),
    }
