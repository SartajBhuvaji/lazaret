"""Load rebuilt ONNX models in onnxruntime and run each once. Runs only in the worker.

Each model is opened on the CPU execution provider, with no custom op libraries, and run
once with inputs of zeros (ones for an ``attention_mask``). Symbolic dimensions are 1,
or 0 when their name mentions ``past`` (so a decoder with a key-value cache starts with
an empty one). onnxruntime's own telemetry, which would try to reach Microsoft, is turned
off before it is imported; the sandbox has no network either way. A model that
does not load is an error; one that loads but fails the run is reported, and the host
makes it a warning, since synthetic inputs do not suit every model. A model whose inputs
cannot be made up at all (a type we do not fill) is reported as ``unsupported``, apart
from one whose run failed.

With ``sources``, the original model each rebuilt one came from is run on the same
inputs, and the outputs are compared: the rebuild rewrites only where the weights are
stored, so the two must compute the same thing. ``matches`` is True when every output
has the same shape and type and equal values, False when any differs (``difference``
says how), and None when there was nothing to compare.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

MAX_ERROR = 300
THREADS = 2

# onnxruntime type strings for the inputs we can make, as numpy dtype names.
DTYPES = {
    "tensor(float)": "float32",
    "tensor(float16)": "float16",
    "tensor(double)": "float64",
    "tensor(int8)": "int8",
    "tensor(int16)": "int16",
    "tensor(int32)": "int32",
    "tensor(int64)": "int64",
    "tensor(uint8)": "uint8",
    "tensor(uint16)": "uint16",
    "tensor(uint32)": "uint32",
    "tensor(uint64)": "uint64",
    "tensor(bool)": "bool",
}


def dimension(value: object, name: str = "") -> int:
    """A concrete size for one input dimension."""
    if isinstance(value, int) and value >= 0:
        return value
    label = value if isinstance(value, str) else name
    return 0 if "past" in label.lower() else 1


def synthetic_inputs(inputs: list[Any]) -> tuple[dict[str, Any] | None, str]:
    """Zeros for every input, or None and the reason we cannot make them."""
    import numpy as np

    feeds: dict[str, Any] = {}
    for item in inputs:
        dtype = DTYPES.get(item.type)
        if dtype is None:
            return None, f"input {item.name!r} has type {item.type}, not made up"
        shape = [dimension(d, item.name) for d in (item.shape or [])]
        fill = np.ones if "attention_mask" in item.name else np.zeros
        feeds[item.name] = fill(shape, dtype=dtype)
    return feeds, ""


def _session(ort: Any, path: Path) -> Any:  # noqa: ANN401
    options = ort.SessionOptions()
    options.log_severity_level = 3
    options.intra_op_num_threads = THREADS
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def compare_outputs(ours: list[Any], theirs: list[Any]) -> tuple[bool, str]:
    """Whether two runs' outputs are the same: count, shape, type and values (NaN equal
    to NaN). The rebuild keeps every tensor's bytes, so nothing looser is needed."""
    import numpy as np

    if len(ours) != len(theirs):
        return False, f"{len(ours)} outputs, the original has {len(theirs)}"
    for number, (a, b) in enumerate(zip(ours, theirs, strict=True)):
        a, b = np.asarray(a), np.asarray(b)
        if a.shape != b.shape or a.dtype != b.dtype:
            return False, f"output {number}: {a.dtype}{list(a.shape)} vs {b.dtype}{list(b.shape)}"
        equal_nan = a.dtype.kind in "fc"
        if not np.array_equal(a, b, equal_nan=equal_nan):
            if a.dtype.kind in "fc":
                gap = float(np.nanmax(np.abs(a.astype("float64") - b.astype("float64"))))
                return False, f"output {number}: values differ, by up to {gap:.3g}"
            return False, f"output {number}: values differ"
    return True, ""


def load(
    root: Path,
    paths: list[str],
    source_root: Path | None = None,
    sources: dict[str, str] | None = None,
) -> dict[str, Any]:
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime as ort

    ort.disable_telemetry_events()
    base = root.resolve()
    files: list[dict[str, Any]] = []
    for rel in paths:
        item: dict[str, Any] = {"path": rel, "loaded": False, "ran": False, "error": ""}
        item.update(run_error="", inputs=0, outputs=0, unsupported=False)
        item.update(matches=None, difference="")
        files.append(item)
        path = (root / rel).resolve()
        if base not in path.parents or not path.is_file():
            item["error"] = "not a file under rebuilt/"
            continue
        try:
            session = _session(ort, path)
        except Exception as exc:
            item["error"] = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
            continue
        item["loaded"] = True
        inputs = session.get_inputs()
        item["inputs"] = len(inputs)
        feeds, reason = synthetic_inputs(inputs)
        if feeds is None:
            item["run_error"] = reason
            item["unsupported"] = True
            continue
        try:
            outputs = session.run(None, feeds)
        except Exception as exc:
            item["run_error"] = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
            continue
        item["ran"] = True
        item["outputs"] = len(outputs)
        source = (sources or {}).get(rel)
        if source is None or source_root is None:
            continue
        original = (source_root / source).resolve()
        if source_root.resolve() not in original.parents or not original.is_file():
            item["matches"], item["difference"] = False, "the original is not under files/"
            continue
        try:
            reference = _session(ort, original).run(None, feeds)
        except Exception as exc:
            item["matches"] = False
            item["difference"] = f"the original did not run: {type(exc).__name__}: {exc}"[
                :MAX_ERROR
            ]
            continue
        item["matches"], item["difference"] = compare_outputs(outputs, reference)
    return {
        "version": ort.__version__,
        "files": files,
        "ok": all(f["loaded"] for f in files),
    }
