"""Base-independent checks of kept weights in the read-only worker."""

from __future__ import annotations

import hashlib
import math
import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np

from lazaret_ml.formats import gguf_file, headers, modelopt, onnx_file
from lazaret_ml.formats.tensors import TensorError
from lazaret_ml.worker import gguf_values, modelopt_values, weightdiff

MIN_ELEMENTS = 1024
MIN_LAYERS = 5
MAX_EXAMPLES = 200
MAX_MATRICES = 100_000
LAYER = re.compile(r"\b(layers|layer|blocks|block|blk|h)\.([0-9]+)\.")


@dataclass(frozen=True)
class Matrix:
    label: str
    dtype: str
    digest: bytes
    log_rms: float


def _inspect(
    entry: weightdiff.Entry,
    label: str,
    compare: bool,
    problems: list[str],
    warnings: list[str],
    layer: modelopt.Linear | None = None,
) -> Matrix | None:
    count = math.prod(entry.shape)
    matrix = len(entry.shape) >= 2 and count >= MIN_ELEMENTS
    digest = hashlib.sha256()
    low, high = math.inf, -math.inf
    peak = squares = 0.0
    update = digest.update if compare and matrix else None
    if layer is not None:
        chunks = modelopt_values.chunks(layer, update)
    elif entry.dtype in gguf_values.QUANTS:
        chunks = gguf_values.chunks(entry, update)
    else:
        chunks = weightdiff.float_chunks(entry, update=update)
    for chunk in chunks:
        if not np.isfinite(chunk).all():
            problems.append(f"{label}: NaN or infinity")
            return None
        if not matrix:
            continue
        lo, hi = float(np.min(chunk)), float(np.max(chunk))
        low, high = min(low, lo), max(high, hi)
        # Scale before squaring, including when the largest value arrives late.
        scale = max(abs(lo), abs(hi))
        if scale > peak:
            squares *= (peak / scale) ** 2
            peak = scale
        if scale:
            chunk /= peak
            squares += float(np.sum(np.square(chunk)))
    if not matrix:
        return None
    if low == high:
        kind = "all zero" if high == 0 else "constant"
        warnings.append(f"{label}: {kind} matrix")
        return None
    ratio = math.sqrt(count / squares)
    if ratio >= 64:
        warnings.append(f"{label}: peak magnitude is {ratio:.1f} times RMS")
    if not compare:
        return None
    return Matrix(label, entry.dtype, digest.digest(), math.log(peak) - math.log(ratio))


def _compare(group: list[Matrix], warnings: list[str]) -> None:
    seen: dict[tuple[str, bytes], str] = {}
    for item in group:
        key = item.dtype, item.digest
        if key in seen:
            warnings.append(f"{item.label}: identical to {seen[key]}")
        else:
            seen[key] = item.label
    if len(group) < MIN_LAYERS:
        return
    median = statistics.median(m.log_rms for m in group)
    dtype, count = Counter(m.dtype for m in group).most_common(1)[0]
    for item in group:
        if abs(item.log_rms - median) > math.log(16):
            direction = "above" if item.log_rms > median else "below"
            warnings.append(f"{item.label}: RMS more than 16 times {direction} layer median")
        if count > len(group) // 2 and item.dtype != dtype:
            warnings.append(f"{item.label}: {item.dtype} differs from layer majority {dtype}")


def _entries(
    root: Path, path: str, external: list[str]
) -> Iterator[tuple[str, str, weightdiff.Entry | None, bool]]:
    """Use graph positions for unnamed constants and repeated names in subgraphs."""
    if path.endswith(".gguf"):
        for label, name, entry in gguf_values.entries(root, path):
            yield label, name, entry, not entry.nbytes
    elif path.endswith(".onnx"):
        for tensor in weightdiff.onnx_tensors(root, path, external):
            top = tensor.where.startswith("graph/initializer[")
            yield (
                tensor.key,
                tensor.name if top else "",
                weightdiff.onnx_entry(root, path, tensor),
                0 in tensor.dims,
            )
    else:
        for name, entry in weightdiff.index(root, [path]).items():
            yield name, name, entry, not entry.nbytes


def scan(
    root: Path, files: list[str], external: list[str] | None = None, profile: str | None = None
) -> dict[str, Any]:
    """Scan each file separately so independent submodels may repeat tensor names."""
    problems: list[str] = []
    warnings: list[str] = []
    coverage: dict[str, list[int]] = {}
    skips: dict[str, Counter[str]] = {}
    groups: dict[tuple[Path, str, tuple[int, ...]], list[Matrix]] = defaultdict(list)
    layers: set[tuple[Path, str]] = set()
    matrices = 0
    try:
        shards = [p for p in files if p.endswith(".safetensors")]
        weights = modelopt.layers(root, shards, profile) if profile else {}
        for path in sorted(files):
            source = (root / path).resolve() if weights and path.endswith(".safetensors") else None
            checked = 0
            reasons: Counter[str] = Counter()
            # Shards share a namespace. Independent ONNX and GGUF exports never do.
            scope = Path(path) if path.endswith((".onnx", ".gguf")) else Path(path).parent
            for label_name, name, entry, empty in _entries(root, path, external or []):
                layer = weights.get((source, name)) if source else None
                if layer and entry is not None:
                    rows, width = entry.shape
                    if layer.global_scale is not None:
                        entry = replace(entry, dtype="NVFP4", shape=(rows, 2 * width))
                    else:
                        entry = replace(entry, dtype="FP8")
                if (
                    entry is None
                    or (
                        layer is None
                        and entry.dtype not in weightdiff.FLOATS
                        and entry.dtype not in gguf_values.QUANTS
                    )
                    or not entry.nbytes
                ):
                    if empty:
                        reasons["empty"] += 1
                    elif (
                        source and profile == "nvfp4" and name.rsplit(".", 1)[-1] == "weight_scale"
                    ):
                        # Every weight_scale in a validated NVFP4 selection belongs to a matrix.
                        reasons["block_scale"] += 1
                    else:
                        reasons["unsupported_dtype"] += 1
                    continue
                checked += 1
                label = f"{path[:160]}: {label_name[:160]!r}"
                role, matched = LAYER.subn(r"\1.#.", name, count=1)
                result = _inspect(entry, label, bool(matched), problems, warnings, layer)
                if result:
                    # Two exports of the same layer are not sibling layers.
                    identity = scope, name
                    if identity in layers:
                        continue
                    layers.add(identity)
                    matrices += 1
                    if matrices > MAX_MATRICES:
                        raise TensorError("too many comparable matrices")
                    groups[scope, role, entry.shape].append(result)
                if len(problems) + len(warnings) > MAX_EXAMPLES:
                    raise TensorError("tensor finding limit exceeded")
            coverage[path] = [checked, reasons.total()]
            if reasons:
                skips[path] = reasons
        for group in groups.values():
            _compare(group, warnings)
            if len(problems) + len(warnings) > MAX_EXAMPLES:
                raise TensorError("tensor finding limit exceeded")
    except (
        OSError,
        ValueError,
        gguf_file.GgufError,
        headers.HeaderError,
        onnx_file.OnnxError,
        TensorError,
    ) as exc:
        return {"ok": False, "error": str(exc)[:300]}
    return {
        "ok": True,
        "coverage": coverage,
        "skip_reasons": skips,
        "problems": problems,
        "warnings": warnings,
    }
