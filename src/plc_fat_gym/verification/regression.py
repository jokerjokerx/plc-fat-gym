"""Run-to-run regression comparison between two scenario run reports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ..backends.base import ScanTraceRow
from ..trace.diff import TraceDiffResult, diff_traces
from .assertions import AcceptanceOutcome, ScenarioRunReport, Verdict

ComparisonStatus = Literal[
    "regressed",
    "fixed",
    "unchanged_pass",
    "unchanged_fail",
    "changed",
    "only_in_a",
    "only_in_b",
]


class CaseComparison(BaseModel):
    """Per-test-case comparison between run A (baseline) and run B (candidate)."""

    test_case_id: str
    verdict_a: Verdict | None = None
    verdict_b: Verdict | None = None
    status: ComparisonStatus
    trace_diff: TraceDiffResult | None = None


class RegressionReport(BaseModel):
    """Aggregate comparison of two :class:`ScenarioRunReport` objects."""

    run_id_a: str
    run_id_b: str
    scenario_id_a: str
    scenario_id_b: str
    program_sha256_a: str
    program_sha256_b: str
    outcome_a: AcceptanceOutcome
    outcome_b: AcceptanceOutcome
    passed_delta: int
    regressions: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)
    case_comparisons: list[CaseComparison] = Field(default_factory=list)


class RegressionEngine:
    """Classifies per-case verdict transitions and optional trace divergence."""

    @staticmethod
    def compare(
        report_a: ScenarioRunReport,
        report_b: ScenarioRunReport,
        traces_a: dict[str, list[ScanTraceRow]] | None = None,
        traces_b: dict[str, list[ScanTraceRow]] | None = None,
    ) -> RegressionReport:
        """Compare ``report_a`` (baseline) with ``report_b`` (candidate)."""

        if report_a.scenario_id != report_b.scenario_id:
            raise ValueError(
                "cannot compare runs from different scenarios: "
                f"{report_a.scenario_id!r} vs {report_b.scenario_id!r}"
            )
        if report_a.scenario_sha256 != report_b.scenario_sha256:
            raise ValueError(
                "cannot compare runs bound to different scenario contents "
                f"(scenario_sha256 {report_a.scenario_sha256!r} vs "
                f"{report_b.scenario_sha256!r} for scenario {report_a.scenario_id!r})"
            )
        if report_a.scenario_version != report_b.scenario_version:
            raise ValueError(
                "cannot compare runs from different scenario schema versions: "
                f"{report_a.scenario_version!r} vs {report_b.scenario_version!r}"
            )

        results_a = {result.test_case_id: result for result in report_a.test_results}
        results_b = {result.test_case_id: result for result in report_b.test_results}

        ordered_ids: list[str] = []
        seen: set[str] = set()
        for result in report_a.test_results:
            if result.test_case_id not in seen:
                seen.add(result.test_case_id)
                ordered_ids.append(result.test_case_id)
        for result in report_b.test_results:
            if result.test_case_id not in seen:
                seen.add(result.test_case_id)
                ordered_ids.append(result.test_case_id)

        comparisons: list[CaseComparison] = []
        regressions: list[str] = []
        fixes: list[str] = []

        for case_id in ordered_ids:
            result_a = results_a.get(case_id)
            result_b = results_b.get(case_id)
            verdict_a = result_a.verdict if result_a is not None else None
            verdict_b = result_b.verdict if result_b is not None else None

            if result_a is not None and result_b is None:
                status: ComparisonStatus = "only_in_a"
            elif result_a is None and result_b is not None:
                status = "only_in_b"
            elif verdict_a == Verdict.PASS and verdict_b != Verdict.PASS:
                status = "regressed"
            elif verdict_a != Verdict.PASS and verdict_b == Verdict.PASS:
                status = "fixed"
            elif verdict_a == verdict_b:
                status = (
                    "unchanged_pass"
                    if verdict_a == Verdict.PASS
                    else "unchanged_fail"
                )
            else:
                status = "changed"

            trace_diff: TraceDiffResult | None = None
            if (
                traces_a is not None
                and traces_b is not None
                and case_id in traces_a
                and case_id in traces_b
            ):
                trace_diff = diff_traces(traces_a[case_id], traces_b[case_id])

            comparisons.append(
                CaseComparison(
                    test_case_id=case_id,
                    verdict_a=verdict_a,
                    verdict_b=verdict_b,
                    status=status,
                    trace_diff=trace_diff,
                )
            )
            if status == "regressed":
                regressions.append(case_id)
            elif status == "fixed":
                fixes.append(case_id)

        return RegressionReport(
            run_id_a=report_a.run_id,
            run_id_b=report_b.run_id,
            scenario_id_a=report_a.scenario_id,
            scenario_id_b=report_b.scenario_id,
            program_sha256_a=report_a.program_sha256,
            program_sha256_b=report_b.program_sha256,
            outcome_a=report_a.outcome,
            outcome_b=report_b.outcome,
            passed_delta=report_b.passed_cases - report_a.passed_cases,
            regressions=regressions,
            fixes=fixes,
            case_comparisons=comparisons,
        )


__all__ = [
    "CaseComparison",
    "ComparisonStatus",
    "RegressionEngine",
    "RegressionReport",
]
