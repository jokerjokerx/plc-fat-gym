"""Per-scan, per-variable deterministic trace diffing."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..backends.base import ScanTraceRow
from ..core.io_mapping import IOMapper


class TraceDifference(BaseModel):
    """One concrete divergence between two traces."""

    scan: int
    timestamp_ms: int | None = None
    section: Literal["timeline", "inputs", "outputs", "length"]
    variable: str
    value_a: Any = None
    value_b: Any = None
    message: str = ""


class TraceDiffResult(BaseModel):
    """Full diff outcome including the earliest divergence."""

    identical: bool
    total_scans_a: int
    total_scans_b: int
    first_divergence: TraceDifference | None = None
    differences: list[TraceDifference] = Field(default_factory=list)


def _plain_equal(a: Any, b: Any) -> bool:
    """Type-strict equality when no IEC type information is available."""

    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, float) or isinstance(b, float):
        if isinstance(a, float) and isinstance(b, float):
            if math.isnan(a) or math.isnan(b):
                return False
            return a == b
        return False
    if type(a) is not type(b):
        return False
    try:
        return bool(a == b)
    except Exception:
        return False


def _plain_message(section: str, variable: str, a: Any, b: Any) -> str:
    return f"{section} '{variable}' differs: {a!r} != {b!r}"


def diff_traces(
    trace_a: list[ScanTraceRow],
    trace_b: list[ScanTraceRow],
    output_types: dict[str, str] | None = None,
    abs_tol: float = 1e-4,
) -> TraceDiffResult:
    """Compare rows in recorded order over timing, inputs, outputs and total length."""

    length_a = len(trace_a)
    length_b = len(trace_b)
    common = min(length_a, length_b)
    differences: list[TraceDifference] = []

    for index in range(common):
        row_a = trace_a[index]
        row_b = trace_b[index]
        scan = row_a.scan
        timestamp_ms = row_a.timestamp_ms

        # Equal I/O samples at different virtual times are not the same trace.
        for field, value_a, value_b in (
            ("scan", scan, row_b.scan),
            ("timestamp_ms", timestamp_ms, row_b.timestamp_ms),
        ):
            if value_a != value_b:
                differences.append(
                    TraceDifference(
                        scan=scan,
                        timestamp_ms=timestamp_ms,
                        section="timeline",
                        variable=field,
                        value_a=value_a,
                        value_b=value_b,
                        message=_plain_message("timeline", field, value_a, value_b),
                    )
                )

        input_keys = sorted(set(row_a.inputs) | set(row_b.inputs))
        for variable in input_keys:
            present_a = variable in row_a.inputs
            present_b = variable in row_b.inputs
            if not present_a or not present_b:
                missing_in = "trace B" if not present_b else "trace A"
                differences.append(
                    TraceDifference(
                        scan=scan,
                        timestamp_ms=timestamp_ms,
                        section="inputs",
                        variable=variable,
                        value_a=row_a.inputs.get(variable),
                        value_b=row_b.inputs.get(variable),
                        message=f"input '{variable}' missing in {missing_in}",
                    )
                )
                continue
            value_a = row_a.inputs[variable]
            value_b = row_b.inputs[variable]
            if not _plain_equal(value_a, value_b):
                differences.append(
                    TraceDifference(
                        scan=scan,
                        timestamp_ms=timestamp_ms,
                        section="inputs",
                        variable=variable,
                        value_a=value_a,
                        value_b=value_b,
                        message=_plain_message("inputs", variable, value_a, value_b),
                    )
                )

        output_keys = sorted(set(row_a.outputs) | set(row_b.outputs))
        for variable in output_keys:
            present_a = variable in row_a.outputs
            present_b = variable in row_b.outputs
            if not present_a or not present_b:
                missing_in = "trace B" if not present_b else "trace A"
                differences.append(
                    TraceDifference(
                        scan=scan,
                        timestamp_ms=timestamp_ms,
                        section="outputs",
                        variable=variable,
                        value_a=row_a.outputs.get(variable),
                        value_b=row_b.outputs.get(variable),
                        message=f"output '{variable}' missing in {missing_in}",
                    )
                )
                continue
            value_a = row_a.outputs[variable]
            value_b = row_b.outputs[variable]
            var_type = output_types.get(variable) if output_types else None
            if var_type is not None:
                equal, message = IOMapper.compare_value(
                    value_a,
                    value_b,
                    var_type,
                    abs_tol=abs_tol,
                )
                if not equal:
                    differences.append(
                        TraceDifference(
                            scan=scan,
                            timestamp_ms=timestamp_ms,
                            section="outputs",
                            variable=variable,
                            value_a=value_a,
                            value_b=value_b,
                            message=message
                            or _plain_message("outputs", variable, value_a, value_b),
                        )
                    )
            elif not _plain_equal(value_a, value_b):
                differences.append(
                    TraceDifference(
                        scan=scan,
                        timestamp_ms=timestamp_ms,
                        section="outputs",
                        variable=variable,
                        value_a=value_a,
                        value_b=value_b,
                        message=_plain_message("outputs", variable, value_a, value_b),
                    )
                )

    if length_a != length_b:
        first_extra = (trace_a if length_a > length_b else trace_b)[common]
        differences.append(
            TraceDifference(
                scan=first_extra.scan,
                timestamp_ms=first_extra.timestamp_ms,
                section="length",
                variable="total_scans",
                value_a=length_a,
                value_b=length_b,
                message=(
                    f"trace length differs: {length_a} scan(s) in trace A vs "
                    f"{length_b} scan(s) in trace B"
                ),
            )
        )

    return TraceDiffResult(
        identical=not differences,
        total_scans_a=length_a,
        total_scans_b=length_b,
        first_divergence=differences[0] if differences else None,
        differences=differences,
    )


__all__ = ["TraceDiffResult", "TraceDifference", "diff_traces"]
