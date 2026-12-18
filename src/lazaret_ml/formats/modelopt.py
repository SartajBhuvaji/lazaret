"""Validate explicitly selected ModelOpt linear weight layouts inside the sandbox."""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path

from lazaret_ml.formats import headers


@dataclass(frozen=True)
class _Tensor:
    path: Path
    dtype: str
    shape: tuple[int, ...]
    start: int
    length: int


def _scale(entry: _Tensor | None, shape: tuple[int, ...] | None = None) -> bool:
    if entry is None:
        return False
    if shape is None:
        if entry.dtype != "F32" or entry.shape not in ((), (1,)):
            return False
    elif entry.dtype != "F8_E4M3" or entry.shape != shape:
        return False
    with entry.path.open("rb") as f:
        f.seek(entry.start)
        left = entry.length
        while left:
            size = min(left, 65536)
            data = f.read(size)
            if len(data) != size:
                raise OSError("incomplete scale read")
            if shape is None:
                value = struct.unpack("<f", data)[0]
                return math.isfinite(value) and value > 0
            # E4M3FN block scales may be zero. Reject NaN and negative encodings.
            if max(data) >= 127:
                return False
            left -= size
    return True


@dataclass(frozen=True)
class Linear:
    weight: _Tensor
    scale: _Tensor
    global_scale: _Tensor | None


def validate(root: Path, files: list[str], profile: str) -> int:
    return len(layers(root, files, profile))


def layers(root: Path, files: list[str], profile: str) -> dict[tuple[Path, str], Linear]:
    """Bind each weight to validated scales, possibly from another shard."""
    if profile not in ("nvfp4", "fp8"):
        raise ValueError("unsupported ModelOpt profile")
    by_name: dict[tuple[Path, str], _Tensor] = {}
    for rel in files:
        path = (root / rel).resolve()
        if not path.is_relative_to(root.resolve()) or not rel.endswith(".safetensors"):
            raise ValueError("invalid checkpoint path")
        data, size = headers.read_header(path)
        errors: list[str] = []
        names = headers.check_header(data, size, errors)
        if errors:
            raise ValueError(errors[0])
        start = path.stat().st_size - size
        for name in names:
            key = (path.parent, name)
            if key in by_name:
                raise ValueError(f"duplicate tensor {name[:100]}")
            t = data[name]
            lo, hi = t["data_offsets"]
            by_name[key] = _Tensor(path, t["dtype"], tuple(t["shape"]), start + lo, hi - lo)
    used = set()
    checked: dict[tuple[Path, str], Linear] = {}
    for (folder, name), weight in by_name.items():
        if name.rsplit(".", 1)[-1] != "weight" or weight.dtype not in {"U8", "F8_E4M3", "F8_E5M2"}:
            continue
        if len(weight.shape) != 2 or not all(weight.shape):
            raise ValueError(f"{name[:100]} requires a nonempty matrix")
        rows, width = weight.shape
        scale = (folder, name + "_scale")
        secondary = None
        if profile == "nvfp4":
            if (
                weight.dtype != "U8"
                or width % 8
                or not _scale(by_name.get(scale), (rows, width // 8))
            ):
                raise ValueError(f"{name[:100]} invalid NVFP4 weight or block scales")
            global_scale = (folder, name + "_scale_2")
            if not _scale(by_name.get(global_scale)):
                raise ValueError(f"{name[:100]} invalid global weight scale")
            used.add(global_scale)
            secondary = by_name[global_scale]
        elif weight.dtype != "F8_E4M3" or not _scale(by_name.get(scale)):
            raise ValueError(f"{name[:100]} invalid FP8 weight or scale")
        activation = (folder, name.removesuffix("weight") + "input_scale")
        if activation in by_name and not _scale(by_name[activation]):
            raise ValueError(f"{name[:100]} invalid input scale")
        used.add(scale)
        checked[weight.path, name] = Linear(weight, by_name[scale], secondary)
    for key in by_name:
        if key[1].rsplit(".", 1)[-1] in {"weight_scale", "weight_scale_2"} and key not in used:
            raise ValueError(f"unmatched scale {key[1][:100]}")
    if not checked:
        raise ValueError("no matching quantized linear weights")
    return checked
