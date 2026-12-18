"""Evidence shared by the tensor worker and the host that reviews its output."""

from __future__ import annotations

import math
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MIN_ELEMENTS = 1024
MIN_LAYERS = 5
PEAK_LIMIT = 64
RMS_LIMIT = 16

Code = Literal[
    "nonfinite", "all_zero", "constant", "peak_rms", "duplicate", "layer_rms", "minority_dtype"
]


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    path: str = Field(min_length=1, max_length=1024)
    tensor: str = Field(max_length=2048)

    def label(self) -> str:
        return f"{self.path}: {self.tensor!r}"


class TensorFinding(Location):
    code: Code
    severity: Literal["failed", "warning"]
    observed: float | str
    threshold: float | str
    peer: Location | None = None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        """Reject untrusted results that don't satisfy the stated rule."""
        value = self.observed
        if self.severity != ("failed" if self.code == "nonfinite" else "warning"):
            raise ValueError("wrong severity")
        if (self.peer is not None) != (self.code == "duplicate"):
            raise ValueError("wrong reference tensor")
        numeric = isinstance(value, float) and math.isfinite(value)
        if self.code == "nonfinite":
            valid = value in ("NaN", "+infinity", "-infinity") and self.threshold == "finite"
        elif self.code in ("all_zero", "constant"):
            valid = (
                numeric
                and (value == 0) == (self.code == "all_zero")
                and self.threshold == MIN_ELEMENTS
            )
        elif self.code == "peak_rms":
            valid = (
                isinstance(value, float)
                and math.isfinite(value)
                and value >= PEAK_LIMIT
                and self.threshold == PEAK_LIMIT
            )
        elif self.code == "layer_rms":
            valid = (
                isinstance(value, float)
                and math.isfinite(value)
                and abs(value) > math.log2(RMS_LIMIT)
                and self.threshold == math.log2(RMS_LIMIT)
            )
        elif self.code == "duplicate":
            valid = (
                value == "identical"
                and self.threshold == "exact match"
                and self.peer != Location(path=self.path, tensor=self.tensor)
            )
        else:
            valid = (
                isinstance(value, str)
                and isinstance(self.threshold, str)
                and value != self.threshold
                and all(
                    0 < len(v) <= 32 and v.isascii() and v.replace("_", "").isalnum()
                    for v in (value, self.threshold)
                )
            )
        if not valid:
            raise ValueError("invalid tensor finding evidence")
        return self

    def message(self) -> str:
        value = self.observed
        if self.code == "nonfinite":
            text = f"NaN or infinity ({value}, expected finite)"
        elif self.code in ("all_zero", "constant"):
            kind = "all zero" if self.code == "all_zero" else "constant"
            text = f"{kind} matrix (value {value}, at least {MIN_ELEMENTS} elements)"
        elif self.code == "peak_rms":
            text = f"peak magnitude is {float(value):.1f} times RMS (threshold >= {PEAK_LIMIT})"
        elif self.code == "layer_rms":
            direction = "above" if float(value) > 0 else "below"
            text = f"RMS more than {RMS_LIMIT} times {direction} layer median (log2 ratio {value})"
        elif self.peer:
            text = f"identical to {self.peer.label()}"
        else:
            text = f"{value} differs from layer majority {self.threshold}"
        return f"{self.label()}: [{self.code}] {text}"
