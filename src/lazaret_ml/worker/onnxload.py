"""Load rebuilt ONNX models in onnxruntime and run each once. Runs only in the worker.

Each model is opened on the CPU execution provider, with no custom op libraries, and run
once with inputs of zeros (ones for an ``attention_mask``). Symbolic dimensions are 1,
or 0 when their name mentions ``past`` (so a decoder with a key-value cache starts with
an empty one). onnxruntime's own telemetry, which would try to reach Microsoft, is turned
off before it is imported; the sandbox has no network either way. A model that
does not load is an error; one that loads but fails the run is reported, and the host
makes it a warning, since synthetic inputs do not suit every model.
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


def load(root: Path, paths: list[str]) -> dict[str, Any]:
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    import onnxruntime as ort

    ort.disable_telemetry_events()
    base = root.resolve()
    files: list[dict[str, Any]] = []
    for rel in paths:
        item: dict[str, Any] = {"path": rel, "loaded": False, "ran": False, "error": ""}
        item.update(run_error="", inputs=0, outputs=0)
        files.append(item)
        path = (root / rel).resolve()
        if base not in path.parents or not path.is_file():
            item["error"] = "not a file under rebuilt/"
            continue
        options = ort.SessionOptions()
        options.log_severity_level = 3
        options.intra_op_num_threads = THREADS
        options.inter_op_num_threads = 1
        try:
            session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        except Exception as exc:
            item["error"] = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
            continue
        item["loaded"] = True
        inputs = session.get_inputs()
        item["inputs"] = len(inputs)
        feeds, reason = synthetic_inputs(inputs)
        if feeds is None:
            item["run_error"] = reason
            continue
        try:
            outputs = session.run(None, feeds)
        except Exception as exc:
            item["run_error"] = f"{type(exc).__name__}: {exc}"[:MAX_ERROR]
            continue
        item["ran"] = True
        item["outputs"] = len(outputs)
    return {
        "version": ort.__version__,
        "files": files,
        "ok": all(f["loaded"] for f in files),
    }
