"""Tensors read from weight files, hashed, and written as safetensors. Runs in the worker.

A tensor's hash is the SHA256 of its data in C order, little-endian. Before and after a
rebuild the name, dtype, shape and hash of every tensor must be the same.

Readers parse strictly and never run anything from the file:

- :func:`read_safetensors` uses the header checks in :mod:`lazaret_ml.headers`.
- :func:`read_torch` reads a PyTorch zip checkpoint with an unpickler that only knows
  the handful of functions PyTorch uses to rebuild tensors. Any other global, a
  legacy (non-zip) checkpoint, or anything but a flat mapping of names to tensors is
  an error.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import pickle
import struct
import zipfile
from collections import OrderedDict
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

import numpy as np

from lazaret_ml import headers

MAX_DIMS = 32
MAX_PICKLE_BYTES = 256 * 1024 * 1024
# Header padding: safetensors writers pad the JSON header to a multiple of 8 bytes.
ALIGN = 8

# PyTorch storage classes and the safetensors dtype they hold.
STORAGES = {
    "FloatStorage": "F32",
    "HalfStorage": "F16",
    "BFloat16Storage": "BF16",
    "DoubleStorage": "F64",
    "LongStorage": "I64",
    "IntStorage": "I32",
    "ShortStorage": "I16",
    "CharStorage": "I8",
    "ByteStorage": "U8",
    "BoolStorage": "BOOL",
    "Float8_e5m2Storage": "F8_E5M2",
    "Float8_e4m3fnStorage": "F8_E4M3",
}
ITEM_BYTES = {
    "F32": 4,
    "F16": 2,
    "BF16": 2,
    "F64": 8,
    "I64": 8,
    "I32": 4,
    "I16": 2,
    "I8": 1,
    "U8": 1,
    "BOOL": 1,
    "F8_E5M2": 1,
    "F8_E4M3": 1,
}
# numpy types used only to move bytes around: same item size, no arithmetic.
_MOVER = {1: np.uint8, 2: np.uint16, 4: np.uint32, 8: np.uint64}


class TensorError(Exception):
    """A weight file is malformed, or holds something other than plain tensors."""


@dataclass(frozen=True)
class TensorHash:
    dtype: str
    shape: tuple[int, ...]
    sha256: str

    def as_list(self) -> list[Any]:
        return [self.dtype, list(self.shape), self.sha256]


def tensor_hash(dtype: str, shape: tuple[int, ...], data: bytes) -> TensorHash:
    return TensorHash(dtype, shape, hashlib.sha256(data).hexdigest())


# -- safetensors ---------------------------------------------------------------------


def read_safetensors(
    path: Path,
) -> tuple[dict[str, str], Iterator[tuple[str, str, tuple[int, ...], bytes]]]:
    """Check a safetensors file strictly; return its metadata and its tensors in name order."""
    header, data_size = headers.read_header(path)
    errors: list[str] = []
    entries = dict(header)
    metadata = entries.get("__metadata__") or {}
    names = headers.check_header(entries, data_size, errors)
    if errors:
        raise TensorError("; ".join(errors[: headers.MAX_ERRORS]))
    for name in names:
        dtype = entries[name]["dtype"]
        if dtype not in ITEM_BYTES:
            raise TensorError(f"{name[:100]}: dtype {dtype} is not supported for rebuild yet")
    start = path.stat().st_size - data_size

    def tensors() -> Iterator[tuple[str, str, tuple[int, ...], bytes]]:
        with path.open("rb") as handle:
            for name in sorted(names):
                entry = entries[name]
                begin, end = entry["data_offsets"]
                handle.seek(start + begin)
                data = handle.read(end - begin)
                if len(data) != end - begin:
                    raise TensorError(f"{name[:100]}: file ends inside the tensor")
                yield name, entry["dtype"], tuple(entry["shape"]), data

    return dict(metadata), tensors()


def write_safetensors_from(
    path: Path,
    layout: Sequence[tuple[str, str, tuple[int, ...], int]],
    tensors: Iterator[tuple[str, str, tuple[int, ...], bytes]],
    metadata: dict[str, str] | None = None,
) -> dict[str, TensorHash]:
    """Write a safetensors file whose layout (name, dtype, shape, byte length) is known
    up front, streaming the data one tensor at a time in name order."""
    planned = sorted(layout, key=lambda item: item[0])
    header: dict[str, Any] = {}
    if metadata:
        header["__metadata__"] = dict(sorted(metadata.items()))
    offset = 0
    for name, dtype, shape, length in planned:
        if name in header or name == "__metadata__":
            raise TensorError(f"duplicate tensor name {name[:100]!r}")
        header[name] = {
            "dtype": dtype,
            "shape": list(shape),
            "data_offsets": [offset, offset + length],
        }
        offset += length
    raw = json.dumps(header, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    raw += b" " * (-(len(raw) + 8) % ALIGN)

    hashes: dict[str, TensorHash] = {}
    expected = iter(planned)
    with path.open("xb") as out:
        out.write(struct.pack("<Q", len(raw)))
        out.write(raw)
        for name, dtype, shape, data in tensors:
            want = next(expected, None)
            if want is None or want[:3] != (name, dtype, shape) or want[3] != len(data):
                raise TensorError(f"{name[:100]}: does not match the planned layout")
            out.write(data)
            hashes[name] = tensor_hash(dtype, shape, data)
    if next(expected, None) is not None:
        raise TensorError("fewer tensors than planned")
    return hashes


# -- PyTorch checkpoints ---------------------------------------------------------------


class _Sealed:
    """Pickle's BUILD opcode may not change these objects after they are checked."""

    __slots__ = ()

    def __setstate__(self, state: object) -> None:
        raise TensorError("checkpoint tries to change an object's state")


class _Storage(_Sealed):
    __slots__ = ("dtype", "key", "numel")

    def __init__(self, dtype: str, key: str, numel: int) -> None:
        self.dtype = dtype
        self.key = key
        self.numel = numel


class _StorageType(_Sealed):
    __slots__ = ("dtype",)

    def __init__(self, dtype: str) -> None:
        self.dtype = dtype


class _Tensor(_Sealed):
    __slots__ = ("offset", "shape", "storage", "stride")

    def __init__(
        self, storage: _Storage, offset: int, shape: tuple[int, ...], stride: tuple[int, ...]
    ) -> None:
        self.storage = storage
        self.offset = offset
        self.shape = shape
        self.stride = stride


def _ints(value: object, what: str) -> tuple[int, ...]:
    if not isinstance(value, tuple | list) or len(value) > MAX_DIMS:
        raise TensorError(f"{what} is not a short tuple")
    if not all(type(v) is int and v >= 0 for v in value):
        raise TensorError(f"{what} holds something other than non-negative integers")
    return tuple(value)


def _rebuild_tensor(
    storage: object, offset: object, size: object, stride: object, *rest: object
) -> _Tensor:
    if not isinstance(storage, _Storage):
        raise TensorError("tensor is not backed by a storage")
    if type(offset) is not int or offset < 0:
        raise TensorError("tensor offset is not a non-negative integer")
    shape, strides = _ints(size, "tensor size"), _ints(stride, "tensor stride")
    if len(shape) != len(strides):
        raise TensorError("tensor size and stride differ in length")
    # requires_grad, backward hooks and metadata: allowed only when empty.
    for extra in rest:
        if extra not in (None, False, True) and not (isinstance(extra, dict) and not extra):
            raise TensorError("tensor carries hooks or metadata")
    return _Tensor(storage, offset, shape, strides)


def _rebuild_parameter(
    data: object, requires_grad: object = False, hooks: object = None, *rest: object
) -> _Tensor:
    if not isinstance(data, _Tensor):
        raise TensorError("parameter does not wrap a tensor")
    if hooks not in (None,) and not (isinstance(hooks, dict) and not hooks):
        raise TensorError("parameter carries hooks")
    if rest and not all(isinstance(r, dict) and not r for r in rest):
        raise TensorError("parameter carries state")
    return data


class _TensorClass(_Sealed):
    """Stands in for torch.Tensor and torch.nn.Parameter in _rebuild_from_type_v2."""

    __slots__ = ()


def _rebuild_from_type(func: object, kind: object, args: object, state: object) -> _Tensor:
    if func not in (_rebuild_tensor, _rebuild_parameter) or kind is not _TensorClass:
        raise TensorError("tensor of an unknown type")
    if not isinstance(args, tuple):
        raise TensorError("tensor arguments are not a tuple")
    if state and not (isinstance(state, dict) and not state):
        raise TensorError("tensor carries state")
    return func(*args)


_GLOBALS: dict[tuple[str, str], object] = {
    ("torch._utils", "_rebuild_tensor_v2"): _rebuild_tensor,
    ("torch._utils", "_rebuild_tensor"): _rebuild_tensor,
    ("torch._utils", "_rebuild_parameter"): _rebuild_parameter,
    ("torch._tensor", "_rebuild_from_type_v2"): _rebuild_from_type,
    ("torch", "Tensor"): _TensorClass,
    ("torch.nn.parameter", "Parameter"): _TensorClass,
    ("collections", "OrderedDict"): OrderedDict,
    **{("torch", name): _StorageType(dtype) for name, dtype in STORAGES.items()},
}


class _Unpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:  # noqa: ANN401
        found = _GLOBALS.get((module, name))
        if found is None:
            raise TensorError(f"checkpoint uses {module[:60]}.{name[:60]}, which is not allowed")
        return found

    def persistent_load(self, pid: Any) -> _Storage:  # noqa: ANN401
        if not (isinstance(pid, tuple) and len(pid) == 5 and pid[0] == "storage"):
            raise TensorError("checkpoint has an unknown persistent reference")
        _, kind, key, _location, numel = pid
        if not isinstance(kind, _StorageType):
            raise TensorError("storage of an unknown type")
        if not isinstance(key, str) or not key.isdigit() or len(key) > 20:
            raise TensorError("storage key is not a number")
        if type(numel) is not int or numel < 0:
            raise TensorError("storage size is not a non-negative integer")
        return _Storage(kind.dtype, key, numel)


def _archive(zf: zipfile.ZipFile) -> str:
    names = zf.namelist()
    if len(names) != len(set(names)):
        raise TensorError("checkpoint archive has duplicate entries")
    pickles = [n for n in names if PurePosixPath(n).name == "data.pkl" and n.count("/") == 1]
    if len(pickles) != 1:
        raise TensorError("checkpoint archive must hold exactly one <name>/data.pkl")
    prefix = pickles[0].split("/", 1)[0]
    order = f"{prefix}/byteorder"
    if order in names and zf.read(order).strip() not in {b"little", b""}:
        raise TensorError("big-endian checkpoints are not supported")
    return prefix


def read_torch(
    path: Path,
) -> tuple[
    list[tuple[str, str, tuple[int, ...], int]],
    Callable[[], Iterator[tuple[str, str, tuple[int, ...], bytes]]],
]:
    """Parse a PyTorch zip checkpoint. Returns the layout (name, dtype, shape, byte length)
    and a function that yields each tensor's contiguous data in name order."""
    with path.open("rb"):  # a missing or unreadable file is an OSError, not "legacy"
        pass
    if not zipfile.is_zipfile(path):
        raise TensorError("not a zip checkpoint (legacy PyTorch format is not supported)")
    with zipfile.ZipFile(path) as zf:
        prefix = _archive(zf)
        info = zf.getinfo(f"{prefix}/data.pkl")
        if info.file_size > MAX_PICKLE_BYTES:
            raise TensorError("data.pkl is too large")
        try:
            state = _Unpickler(io.BytesIO(zf.read(info))).load()
        except TensorError:
            raise
        except Exception as exc:  # any unpickling problem means a malformed file
            raise TensorError(f"cannot read data.pkl: {type(exc).__name__}") from None
        if not isinstance(state, dict) or not state:
            raise TensorError("checkpoint is not a mapping of tensor names to tensors")
        storages: dict[str, _Storage] = {}
        layout = []
        for name, tensor in state.items():
            if not isinstance(name, str) or not isinstance(tensor, _Tensor):
                raise TensorError(f"{str(name)[:100]}: is not a tensor")
            _check_bounds(name, tensor)
            seen = storages.setdefault(tensor.storage.key, tensor.storage)
            if seen.dtype != tensor.storage.dtype or seen.numel != tensor.storage.numel:
                raise TensorError(
                    f"{name[:100]}: storage {tensor.storage.key} is described two ways"
                )
            item = ITEM_BYTES[tensor.storage.dtype]
            layout.append(
                (name, tensor.storage.dtype, tensor.shape, math.prod(tensor.shape) * item)
            )
        for key, storage in storages.items():
            member = f"{prefix}/data/{key}"
            try:
                size = zf.getinfo(member).file_size
            except KeyError:
                raise TensorError(f"storage {key} is missing from the archive") from None
            if size != storage.numel * ITEM_BYTES[storage.dtype]:
                raise TensorError(f"storage {key} holds {size} bytes, not {storage.numel} items")
    tensors: dict[str, _Tensor] = dict(state)

    def data() -> Iterator[tuple[str, str, tuple[int, ...], bytes]]:
        cache: tuple[str, bytes] | None = None
        with zipfile.ZipFile(path) as zf:
            for name in sorted(tensors):
                tensor = tensors[name]
                key = tensor.storage.key
                if cache is None or cache[0] != key:
                    cache = (key, zf.read(f"{prefix}/data/{key}"))
                yield name, tensor.storage.dtype, tensor.shape, _contiguous(tensor, cache[1])

    return layout, data


def _check_bounds(name: str, tensor: _Tensor) -> None:
    if math.prod(tensor.shape) == 0:
        return
    last = tensor.offset + sum(
        (d - 1) * s for d, s in zip(tensor.shape, tensor.stride, strict=True)
    )
    if last >= tensor.storage.numel:
        raise TensorError(f"{name[:100]}: reaches past the end of its storage")


def _contiguous(tensor: _Tensor, raw: bytes) -> bytes:
    item = ITEM_BYTES[tensor.storage.dtype]
    count = math.prod(tensor.shape)
    if count == 0:
        return b""
    values = np.frombuffer(raw, dtype=_MOVER[item])
    view = np.lib.stride_tricks.as_strided(
        values[tensor.offset :],
        shape=tensor.shape,
        strides=tuple(s * item for s in tensor.stride),
        writeable=False,
    )
    # Items are moved, never interpreted, so the host's byte order does not matter.
    return np.ascontiguousarray(view).tobytes()
