"""Stream validated ModelOpt linear weights in logical element order."""

from __future__ import annotations

import struct
from collections.abc import Callable, Iterator
from typing import BinaryIO

import numpy as np
from numpy.typing import NDArray

from lazaret_ml.formats.modelopt import Linear

# One packed block holds sixteen E2M1 values and has one E4M3FN scale.
BLOCKS = 16384
_POSITIVE = np.array([0, 0.5, 1, 1.5, 2, 3, 4, 6], dtype=np.float32)
_E2M1 = np.concatenate((_POSITIVE, -_POSITIVE))


def _e4m3fn(code: int) -> float:
    exponent, fraction = divmod(code & 127, 8)
    if exponent == 15 and fraction == 7:
        return float("nan")
    value = fraction / 512 if not exponent else (1 + fraction / 8) * 2 ** (exponent - 7)
    return -value if code & 128 else value


_E4M3 = np.array([_e4m3fn(i) for i in range(256)], dtype=np.float32)


def _read(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise OSError("incomplete ModelOpt tensor read")
    return data


def chunks(
    layer: Linear, update: Callable[[bytes], None] | None = None
) -> Iterator[NDArray[np.float64]]:
    """Hash decoded values with canonical zero signs, then widen for RMS."""
    for values in _decode(layer):
        if update is not None:
            values[values == 0] = 0.0
            update(values.tobytes())
        yield values.astype(np.float64)


def _decode(layer: Linear) -> Iterator[NDArray[np.float32]]:
    """Decode in float32 so overflow is visible."""
    scalar = layer.global_scale or layer.scale
    with scalar.path.open("rb") as f:
        f.seek(scalar.start)
        factor = np.float32(struct.unpack("<f", _read(f, 4))[0])
    weight = layer.weight
    with weight.path.open("rb") as data:
        data.seek(weight.start)
        if layer.global_scale is None:
            for start in range(0, weight.length, BLOCKS * 16):
                size = min(BLOCKS * 16, weight.length - start)
                values = _E4M3[np.frombuffer(_read(data, size), np.uint8)]
                with np.errstate(over="ignore", invalid="ignore"):
                    values *= factor
                yield values
            return

        with layer.scale.path.open("rb") as scales:
            scales.seek(layer.scale.start)
            for start in range(0, layer.scale.length, BLOCKS):
                count = min(BLOCKS, layer.scale.length - start)
                packed = np.frombuffer(_read(data, count * 8), np.uint8)
                block = _E4M3[np.frombuffer(_read(scales, count), np.uint8)]
                values = np.empty(count * 16, dtype=np.float32)
                values[0::2] = _E2M1[packed & 15]
                values[1::2] = _E2M1[packed >> 4]
                with np.errstate(over="ignore", invalid="ignore"):
                    values.reshape(count, 16)[:] *= (block * factor)[:, None]
                yield values
