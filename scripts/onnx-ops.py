"""Build src/lazaret_ml/data/onnx_ops.json: the operators the ONNX standard defines and the
extra ones onnxruntime runs in the standard domain, from the onnx and onnxruntime
versions pinned in the worker image.

It imports onnx and onnxruntime, so run it in the worker image, not on the host, review
the diff and commit the result. Rerun it whenever either pin changes:

    docker run --rm --network none -v "$PWD:/src" --entrypoint python \\
        lazaret-worker:<tag> -I /src/scripts/onnx-ops.py > src/lazaret_ml/data/onnx_ops.json
"""

from __future__ import annotations

import json

import onnx
import onnxruntime
from onnx import defs
from onnxruntime.capi import onnxruntime_pybind11_state as ort

STANDARD = ("", "ai.onnx.ml")
# onnxruntime's own copy operators: it inserts them itself, a model never should.
INTERNAL = {"MemcpyFromHost", "MemcpyToHost"}
OPEN = 2**31 - 1


def main() -> None:
    standard: dict[str, dict[str, int]] = {domain: {} for domain in STANDARD}
    for schema in defs.get_all_schemas_with_history():
        domain = schema.domain or ""
        if domain in standard:
            ops = standard[domain]
            ops[schema.name] = min(ops.get(schema.name, schema.since_version), schema.since_version)
    runtime: dict[str, list[int]] = {}
    for kernel in ort.get_all_opkernel_def():
        if (kernel.domain or "") != "" or kernel.op_name in INTERNAL:
            continue
        low, high = kernel.version_range
        since = standard[""].get(kernel.op_name)
        if since is not None and low >= since:
            continue
        top = high if since is None else min(high, since - 1)
        old = runtime.get(kernel.op_name)
        runtime[kernel.op_name] = [min(low, old[0]), max(top, old[1])] if old else [low, top]
    out = {
        "onnx": onnx.__version__,
        "onnxruntime": onnxruntime.__version__,
        "max_opset": {
            "": defs.onnx_opset_version(),
            "ai.onnx.ml": max(standard["ai.onnx.ml"].values()),
        },
        "standard": {d: dict(sorted(ops.items())) for d, ops in standard.items()},
        "runtime": {
            op: [low, None if high >= OPEN else high] for op, (low, high) in sorted(runtime.items())
        },
    }
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
