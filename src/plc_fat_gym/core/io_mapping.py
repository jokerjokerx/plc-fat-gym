"""Mapping between scenario specs and backend I/O, plus strict value comparison."""

from __future__ import annotations

import math
import re
from decimal import Decimal, InvalidOperation
from typing import Any

from ..backends.base import IOVarSpec, StimulusEvent
from ..scenarios.schema import ScenarioIOSpec, ScenarioSpec, TestStepSpec

INTEGER_TYPES: frozenset[str] = frozenset(
    {
        "SINT",
        "INT",
        "DINT",
        "LINT",
        "USINT",
        "UINT",
        "UDINT",
        "ULINT",
        "BYTE",
        "WORD",
        "DWORD",
        "LWORD",
    }
)
FLOAT_TYPES: frozenset[str] = frozenset({"REAL", "LREAL"})
STRING_TYPES: frozenset[str] = frozenset({"STRING", "WSTRING"})

_TIME_LITERAL_RE = re.compile(r"^(?:TIME|T)#(.+)$", re.IGNORECASE)
_TIME_BODY_RE = re.compile(
    r"^(?:\d+(?:_\d+)*(?:\.\d+(?:_\d+)*)?(?:ms|s|m|h|d))+$",
    re.IGNORECASE,
)
_TIME_TOKEN_RE = re.compile(
    r"(\d+(?:_\d+)*(?:\.\d+(?:_\d+)*)?)(ms|s|m|h|d)",
    re.IGNORECASE,
)
_TIME_UNIT_MS: dict[str, int] = {
    "ms": 1,
    "s": 1000,
    "m": 60_000,
    "h": 3_600_000,
    "d": 86_400_000,
}


def _normalize_type(var_type: str) -> str:
    if not isinstance(var_type, str):
        raise ValueError(f"var_type must be a string, got {type(var_type).__name__}")
    return var_type.strip().upper()


class IOMapper:
    """Stateless translation helpers between scenario/test specs and backend I/O."""

    @staticmethod
    def default_value_for_type(var_type: str) -> Any:
        """Return the zero/default value for an IEC 61131-3 elementary type."""

        normalized = _normalize_type(var_type)
        if normalized == "BOOL":
            return False
        if normalized in INTEGER_TYPES:
            return 0
        if normalized in FLOAT_TYPES:
            return 0.0
        if normalized == "TIME":
            return 0
        if normalized in STRING_TYPES:
            return ""
        raise ValueError(f"unsupported IEC 61131-3 type: {var_type!r}")

    @staticmethod
    def to_backend_io(
        spec: ScenarioSpec,
    ) -> tuple[dict[str, IOVarSpec], dict[str, IOVarSpec]]:
        """Convert a scenario spec's I/O declarations into backend ``IOVarSpec`` maps."""

        inputs: dict[str, IOVarSpec] = {}
        for name, io_spec in spec.inputs.items():
            initial = io_spec.initial
            if initial is None:
                initial = IOMapper.default_value_for_type(io_spec.type)
            inputs[name] = IOVarSpec(
                name=name,
                var_type=io_spec.type,
                initial=initial,
            )

        outputs: dict[str, IOVarSpec] = {}
        for name, io_spec in spec.outputs.items():
            outputs[name] = IOVarSpec(
                name=name,
                var_type=io_spec.type,
                initial=io_spec.initial,
            )
        return inputs, outputs

    @staticmethod
    def steps_to_stimulus(steps: list[TestStepSpec]) -> list[StimulusEvent]:
        """Keep only steps that set inputs, ordered by ascending scan index."""

        events = [
            StimulusEvent(scan=step.scan, set_values=dict(step.set))
            for step in steps
            if step.set
        ]
        events.sort(key=lambda event: event.scan)
        return events

    @staticmethod
    def _initial_input_value(input_spec: Any) -> Any:
        if isinstance(input_spec, IOVarSpec):
            if input_spec.initial is not None:
                return input_spec.initial
            return IOMapper.default_value_for_type(input_spec.var_type)
        if isinstance(input_spec, ScenarioIOSpec):
            if input_spec.initial is not None:
                return input_spec.initial
            return IOMapper.default_value_for_type(input_spec.type)
        return input_spec

    @staticmethod
    def expand_inputs_timeline(
        total_scans: int,
        inputs: dict[str, IOVarSpec],
        stimulus: list[StimulusEvent],
    ) -> list[dict[str, Any]]:
        """Expand stimulus into one input snapshot per scan ("sticky until changed")."""

        if isinstance(total_scans, bool) or not isinstance(total_scans, int):
            raise ValueError("total_scans must be an integer")
        if total_scans < 0:
            raise ValueError(f"total_scans must be >= 0, got {total_scans}")

        events_by_scan: dict[int, list[StimulusEvent]] = {}
        for event in sorted(stimulus, key=lambda item: item.scan):
            scan = event.scan
            if isinstance(scan, bool) or not isinstance(scan, int):
                raise ValueError("stimulus scan must be an integer")
            if scan < 0:
                raise ValueError(f"stimulus scan must be >= 0, got {scan}")
            events_by_scan.setdefault(scan, []).append(event)

        current: dict[str, Any] = {
            name: IOMapper._initial_input_value(input_spec)
            for name, input_spec in inputs.items()
        }

        timeline: list[dict[str, Any]] = []
        for scan in range(total_scans):
            for event in events_by_scan.get(scan, ()):
                current.update(event.set_values)
            timeline.append(dict(current))
        return timeline

    @staticmethod
    def parse_time_ms(value: Any) -> int:
        """Convert milliseconds (int/float) or an IEC TIME literal into whole ms."""

        if isinstance(value, bool):
            raise ValueError(f"invalid TIME value: {value!r}")
        if isinstance(value, int):
            if value < 0:
                raise ValueError(f"TIME value must be non-negative, got {value}")
            return value
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError(f"TIME value must be finite, got {value!r}")
            if value < 0:
                raise ValueError(f"TIME value must be non-negative, got {value}")
            return int(value)
        if isinstance(value, str):
            text = value.strip()
            if not text:
                raise ValueError("TIME literal must not be empty")
            match = _TIME_LITERAL_RE.fullmatch(text)
            if match is None:
                raise ValueError(
                    f"invalid IEC TIME literal {value!r}; expected T#<duration> "
                    "or TIME#<duration>"
                )
            body = match.group(1)
            if not _TIME_BODY_RE.fullmatch(body):
                raise ValueError(f"invalid IEC TIME literal {value!r}")
            total = Decimal(0)
            for token in _TIME_TOKEN_RE.finditer(body):
                number_text = token.group(1).replace("_", "")
                unit = token.group(2).lower()
                try:
                    amount = Decimal(number_text)
                except InvalidOperation as exc:  # pragma: no cover - regex-guarded
                    raise ValueError(f"invalid IEC TIME literal {value!r}") from exc
                total += amount * _TIME_UNIT_MS[unit]
            if total < 0:  # pragma: no cover - grammar has no sign
                raise ValueError(f"TIME value must be non-negative: {value!r}")
            return int(total)
        raise ValueError(f"unsupported TIME value {value!r} ({type(value).__name__})")

    @staticmethod
    def compare_value(
        expected: Any,
        actual: Any,
        var_type: str,
        abs_tol: float = 1e-4,
        rel_tol: float = 1e-4,
    ) -> tuple[bool, str]:
        """Type-strict comparison of one expected/actual value pair."""

        normalized = _normalize_type(var_type)

        if normalized == "BOOL":
            if not isinstance(expected, bool) or not isinstance(actual, bool):
                return False, (
                    "BOOL type mismatch: both values must be bool, got "
                    f"{type(expected).__name__} and {type(actual).__name__}"
                )
            if expected == actual:
                return True, ""
            return False, f"BOOL mismatch: expected {expected}, got {actual}"

        if normalized in INTEGER_TYPES:
            if (
                isinstance(expected, bool)
                or isinstance(actual, bool)
                or not isinstance(expected, int)
                or not isinstance(actual, int)
            ):
                return False, (
                    f"{normalized} type mismatch: both values must be int "
                    f"(bool is not accepted), got {type(expected).__name__} and "
                    f"{type(actual).__name__}"
                )
            if expected == actual:
                return True, ""
            return False, f"{normalized} mismatch: expected {expected}, got {actual}"

        if normalized in FLOAT_TYPES:
            if (
                isinstance(expected, bool)
                or isinstance(actual, bool)
                or not isinstance(expected, (int, float))
                or not isinstance(actual, (int, float))
            ):
                return False, (
                    f"{normalized} type mismatch: both values must be numeric, got "
                    f"{type(expected).__name__} and {type(actual).__name__}"
                )
            a = float(expected)
            b = float(actual)
            if not math.isfinite(a) or not math.isfinite(b):
                return False, (
                    f"Non-finite float for {normalized}: expected={expected!r}, "
                    f"actual={actual!r}"
                )
            diff = abs(a - b)
            tolerance = max(float(abs_tol), float(rel_tol) * max(abs(a), abs(b)))
            if diff <= tolerance:
                return True, ""
            return False, (
                f"{normalized} mismatch: expected {expected!r}, got {actual!r} "
                f"(diff={diff:.6g}, tolerance={tolerance:.6g})"
            )

        if normalized == "TIME":
            try:
                expected_ms = IOMapper.parse_time_ms(expected)
                actual_ms = IOMapper.parse_time_ms(actual)
            except (ValueError, TypeError) as exc:
                return False, f"Invalid TIME value: {exc}"
            diff = abs(expected_ms - actual_ms)
            tolerance = float(abs_tol) if abs_tol > 0 else 0.0
            if diff <= tolerance:
                return True, ""
            return False, (
                f"TIME mismatch: expected {expected_ms} ms, got {actual_ms} ms "
                f"(diff={diff} ms, tolerance={tolerance} ms)"
            )

        if normalized in STRING_TYPES:
            if not isinstance(expected, str) or not isinstance(actual, str):
                return False, (
                    f"{normalized} type mismatch: both values must be str, got "
                    f"{type(expected).__name__} and {type(actual).__name__}"
                )
            if expected == actual:
                return True, ""
            return False, f"{normalized} mismatch: expected {expected!r}, got {actual!r}"

        raise ValueError(f"unsupported IEC 61131-3 type: {var_type!r}")


__all__ = ["IOMapper", "FLOAT_TYPES", "INTEGER_TYPES", "STRING_TYPES"]
