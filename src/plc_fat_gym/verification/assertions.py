"""Five-state assertion evaluation for PLC-FAT-Gym scenario runs.

The :class:`AssertionEngine` converts one backend execution result plus a
scenario test case into a :class:`TestCaseResult` with an explicit verdict:

* ``PASS``          every expectation matched,
* ``FAIL``          at least one expectation mismatched (or execute returned
                    ``COMPILE_ERROR``),
* ``ERROR``         the trace is missing a required scan row, a float output
                    is ``NaN`` / ``Inf``, or execution timed out / crashed,
* ``UNSUPPORTED``   the backend reported it cannot run the request,
* ``INCONCLUSIVE``  the test case contains no ``expect`` steps at all.

Missing trace data is never silently treated as a pass.
"""

from __future__ import annotations

import math
from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, computed_field, model_validator

from ..backends.base import BackendExecutionResult, Diagnostic, ScanTraceRow
from ..core.io_mapping import FLOAT_TYPES, IOMapper
from ..scenarios.schema import ScenarioSpec, TestCaseSpec

DEFAULT_TOLERANCE: float = 1e-4


class Verdict(StrEnum):
    """Per-test-case verdict of the assertion engine."""

    PASS = "PASS"
    FAIL = "FAIL"
    ERROR = "ERROR"
    UNSUPPORTED = "UNSUPPORTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class AcceptanceOutcome(StrEnum):
    """Aggregate acceptance outcome of one scenario run."""

    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    ERROR = "ERROR"
    UNSUPPORTED = "UNSUPPORTED"
    INCONCLUSIVE = "INCONCLUSIVE"


class AssertionFailure(BaseModel):
    """One concrete expectation violation (or missing-trace / non-finite error)."""

    test_case_id: str
    scan: int
    timestamp_ms: int | None = None
    variable: str
    expected: Any
    actual: Any
    var_type: str
    tolerance: float | None = None
    message: str


class TestCaseResult(BaseModel):
    """Assertion result for one scenario test case."""

    __test__ = False

    test_case_id: str
    name: str = ""
    name_en: str = ""
    category: str = "normal"
    requirement_ids: list[str] = Field(default_factory=list)
    verdict: Verdict
    completed_scans: int = 0
    termination_reason: str = ""
    failures: list[AssertionFailure] = Field(default_factory=list)
    first_failure: AssertionFailure | None = None
    trace_path: str | None = None
    trace_sha256: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    truncated: bool = False


class ScenarioRunReport(BaseModel):
    """Complete report for one scenario / program acceptance run."""

    run_id: str
    created_at: str
    scenario_id: str
    scenario_name: str
    scenario_version: str = Field(
        default="1.0",
        description=(
            "Scenario schema version. Scenario files carry no independent version field; "
            "schema_version is the single source of truth."
        ),
    )
    scenario_sha256: str
    program_id: str
    program_sha256: str
    backend_name: str
    backend_version: str
    scan_interval_ms: int
    seed: int
    compilation_passed: bool
    compile_diagnostics: list[Diagnostic] = Field(default_factory=list)
    run_diagnostics: list[Diagnostic] = Field(default_factory=list)
    # None on pre-scope evidence. Never infer historical scope from today's YAML.
    declared_case_count: int | None = Field(default=None, ge=0, strict=True)
    selected_case_ids: list[str] | None = None
    total_cases: int
    passed_cases: int
    failed_cases: int
    error_cases: int
    unsupported_cases: int
    inconclusive_cases: int
    outcome: AcceptanceOutcome
    termination_reason: str
    first_failure: AssertionFailure | None = None
    test_results: list[TestCaseResult] = Field(default_factory=list)
    artifact_dir: str | None = None
    trace_path: str | None = None
    result_json_path: str | None = None

    @model_validator(mode="after")
    def _selection_consistent(self) -> Self:
        ids, declared = self.selected_case_ids, self.declared_case_count
        if ids is None and declared is None:
            return self
        if ids is None or declared is None or len(ids) > declared or len(set(ids)) != len(ids):
            raise ValueError("inconsistent case-selection metadata")
        results = [r.test_case_id for r in self.test_results]
        if self.total_cases != len(results) or len(set(results)) != len(results):
            raise ValueError("inconsistent recorded case results")
        if not set(results).issubset(ids):
            raise ValueError("a case result is outside the recorded selection")
        if self.outcome == AcceptanceOutcome.ACCEPTED and (not ids or len(results) != len(ids)):
            raise ValueError("accepted selection lacks a result for every selected case")
        return self

    @computed_field
    @property
    def case_scope(self) -> Literal["full", "subset", "unknown"]:
        if self.selected_case_ids is None or self.declared_case_count is None:
            return "unknown"
        return "full" if len(self.selected_case_ids) == self.declared_case_count else "subset"

    def case_scope_summary(self) -> str:
        count = len(self.test_results)
        if self.case_scope == "unknown":
            return f"Scope unknown (not recorded); case results: {count}"
        selected = len(self.selected_case_ids or [])
        label = "Full suite selected" if self.case_scope == "full" else "Selected subset only"
        return f"{label}: {selected}/{self.declared_case_count}; case results: {count}"


class AssertionEngine:
    """Stateless five-state assertion evaluator."""

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _resolve_tolerance(spec: ScenarioSpec, step: Any, variable: str) -> float:
        """Resolve tolerance: step override > output spec > default 1e-4."""

        step_tolerance = getattr(step, "tolerance", None)
        if isinstance(step_tolerance, (int, float)) and not isinstance(step_tolerance, bool):
            return float(step_tolerance)
        if isinstance(step_tolerance, dict) and variable in step_tolerance:
            value = step_tolerance[variable]
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return float(value)
        output_spec = spec.outputs.get(variable)
        if output_spec is not None and output_spec.tolerance is not None:
            return float(output_spec.tolerance)
        return DEFAULT_TOLERANCE

    @staticmethod
    def _non_finite_message(var_type: str, expected: Any, actual: Any) -> str | None:
        normalized = var_type.strip().upper()
        if normalized not in FLOAT_TYPES:
            return None
        for label, value in (("expected", expected), ("actual", actual)):
            if isinstance(value, float) and not math.isfinite(value):
                return (
                    f"Non-finite float for {normalized}: {label}={value!r}"
                )
        return None

    # --------------------------------------------------------------- evaluation

    @staticmethod
    def evaluate_case(
        spec: ScenarioSpec,
        test_case: TestCaseSpec,
        exec_result: BackendExecutionResult,
        trace_path: str | None = None,
        trace_sha256: str | None = None,
    ) -> TestCaseResult:
        """Evaluate all ``expect`` assertions of one test case against a trace."""

        common: dict[str, Any] = {
            "test_case_id": test_case.id,
            "name": test_case.name,
            "name_en": test_case.name_en,
            "category": test_case.category,
            "requirement_ids": list(test_case.requirement_ids),
            "completed_scans": exec_result.completed_scans,
            "termination_reason": exec_result.termination_reason,
            "trace_path": trace_path,
            "trace_sha256": trace_sha256,
            "diagnostics": list(exec_result.diagnostics),
        }

        status = exec_result.status
        if status == "UNSUPPORTED":
            return TestCaseResult(verdict=Verdict.UNSUPPORTED, **common)
        if status in ("TIMEOUT", "RUNTIME_ERROR"):
            return TestCaseResult(verdict=Verdict.ERROR, **common)
        if status == "COMPILE_ERROR":
            return TestCaseResult(verdict=Verdict.FAIL, **common)
        if status != "OK":
            return TestCaseResult(verdict=Verdict.ERROR, **common)

        if exec_result.truncated:
            # A truncated/incomplete trace can never be assertion-clean: the rows
            # that are missing were not evaluated, so PASS would be a false accept.
            truncated_failure = AssertionFailure(
                test_case_id=test_case.id,
                scan=max((row.scan for row in exec_result.trace), default=0),
                timestamp_ms=None,
                variable="*",
                expected=None,
                actual=len(exec_result.trace),
                var_type="TRACE",
                tolerance=None,
                message=(
                    f"execution trace is truncated/incomplete "
                    f"({len(exec_result.trace)} row(s), completed_scans="
                    f"{exec_result.completed_scans}); assertions cannot be accepted"
                ),
            )
            return TestCaseResult(
                verdict=Verdict.ERROR,
                failures=[truncated_failure],
                first_failure=truncated_failure,
                truncated=True,
                **common,
            )

        rows_by_scan: dict[int, ScanTraceRow] = {}
        for row in exec_result.trace:
            rows_by_scan.setdefault(row.scan, row)

        failures: list[AssertionFailure] = []
        has_expect = False
        has_error = False
        has_fail = False

        for step in test_case.steps:
            if not step.expect:
                continue
            has_expect = True

            row = rows_by_scan.get(step.scan)
            if row is None:
                has_error = True
                failures.append(
                    AssertionFailure(
                        test_case_id=test_case.id,
                        scan=step.scan,
                        timestamp_ms=step.scan * exec_result.scan_interval_ms,
                        variable="*",
                        expected=dict(step.expect),
                        actual=None,
                        var_type="TRACE",
                        tolerance=None,
                        message=(
                            f"missing trace row for scan {step.scan}; "
                            "expected assertions cannot be evaluated"
                        ),
                    )
                )
                continue

            for variable, expected in step.expect.items():
                output_spec = spec.outputs.get(variable)
                if output_spec is None:
                    has_error = True
                    failures.append(
                        AssertionFailure(
                            test_case_id=test_case.id,
                            scan=step.scan,
                            timestamp_ms=row.timestamp_ms,
                            variable=variable,
                            expected=expected,
                            actual=row.outputs.get(variable),
                            var_type="UNKNOWN",
                            tolerance=None,
                            message=f"unknown output variable {variable!r} in scenario spec",
                        )
                    )
                    continue

                var_type = output_spec.type
                tolerance = AssertionEngine._resolve_tolerance(spec, step, variable)
                actual = row.outputs.get(variable)

                non_finite = AssertionEngine._non_finite_message(var_type, expected, actual)
                if non_finite is not None:
                    has_error = True
                    failures.append(
                        AssertionFailure(
                            test_case_id=test_case.id,
                            scan=step.scan,
                            timestamp_ms=row.timestamp_ms,
                            variable=variable,
                            expected=expected,
                            actual=actual,
                            var_type=var_type,
                            tolerance=tolerance,
                            message=non_finite,
                        )
                    )
                    continue

                try:
                    matched, message = IOMapper.compare_value(
                        expected, actual, var_type, abs_tol=tolerance
                    )
                except ValueError as exc:  # defensive: malformed value / type
                    has_error = True
                    matched, message = False, str(exc)

                if not matched:
                    has_fail = True
                    failures.append(
                        AssertionFailure(
                            test_case_id=test_case.id,
                            scan=step.scan,
                            timestamp_ms=row.timestamp_ms,
                            variable=variable,
                            expected=expected,
                            actual=actual,
                            var_type=var_type,
                            tolerance=tolerance,
                            message=message or (
                                f"{var_type} mismatch: expected {expected!r}, "
                                f"got {actual!r}"
                            ),
                        )
                    )

        if has_error:
            verdict = Verdict.ERROR
        elif has_fail:
            verdict = Verdict.FAIL
        elif not has_expect:
            verdict = Verdict.INCONCLUSIVE
        else:
            verdict = Verdict.PASS

        return TestCaseResult(
            verdict=verdict,
            failures=failures,
            first_failure=failures[0] if failures else None,
            **common,
        )

    # ---------------------------------------------------------------- aggregate

    @staticmethod
    def aggregate_outcome(
        compilation_passed: bool, case_results: list[TestCaseResult]
    ) -> AcceptanceOutcome:
        """Aggregate per-case verdicts into a single acceptance outcome."""

        if not compilation_passed:
            return AcceptanceOutcome.REJECTED
        if not case_results:
            return AcceptanceOutcome.INCONCLUSIVE

        verdicts = [result.verdict for result in case_results]
        if Verdict.UNSUPPORTED in verdicts:
            return AcceptanceOutcome.UNSUPPORTED
        if Verdict.FAIL in verdicts:
            return AcceptanceOutcome.REJECTED
        # Truncation is an execution-completeness failure independent of the
        # per-case verdict booleans: never let it aggregate to ACCEPTED.
        if any(result.truncated for result in case_results):
            return AcceptanceOutcome.ERROR
        if Verdict.ERROR in verdicts:
            return AcceptanceOutcome.ERROR
        if Verdict.INCONCLUSIVE in verdicts:
            return AcceptanceOutcome.INCONCLUSIVE
        if all(verdict == Verdict.PASS for verdict in verdicts):
            return AcceptanceOutcome.ACCEPTED
        return AcceptanceOutcome.INCONCLUSIVE


__all__ = [
    "AcceptanceOutcome",
    "AssertionEngine",
    "AssertionFailure",
    "DEFAULT_TOLERANCE",
    "ScenarioRunReport",
    "TestCaseResult",
    "Verdict",
]
