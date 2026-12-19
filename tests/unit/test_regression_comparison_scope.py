"""Comparison describes shared recorded scope without rerunning a scenario."""

import pytest

from plc_fat_gym import AcceptanceOutcome, RegressionEngine, RegressionReport, ScenarioRunReport
from plc_fat_gym.verification import TestCaseResult, Verdict


def snapshot(run_id, selected, observed):
    # Fixed virtual reports with independently chosen case IDs, no runtime needed.
    complete = selected is None or set(selected) == set(observed)
    outcome = AcceptanceOutcome.ACCEPTED if observed and complete else AcceptanceOutcome.ERROR
    return ScenarioRunReport(
        run_id=run_id,
        created_at="2026-01-01T00:00:00Z",
        scenario_id="counting_fixture",
        scenario_name="Virtual test fixture",
        scenario_sha256="a" * 64,
        program_id="sample",
        program_sha256="b" * 64,
        backend_name="ironplc",
        backend_version="0.241.0",
        scan_interval_ms=10,
        seed=42,
        compilation_passed=True,
        declared_case_count=None if selected is None else 3,
        selected_case_ids=selected,
        total_cases=len(observed),
        passed_cases=len(observed),
        failed_cases=0,
        error_cases=0,
        unsupported_cases=0,
        inconclusive_cases=0,
        outcome=outcome,
        termination_reason="completed" if complete else "interrupted",
        test_results=[TestCaseResult(test_case_id=name, verdict=Verdict.PASS) for name in observed],
    )


@pytest.mark.parametrize(
    "a, b, relation, status, shared_selected, shared_results",
    [
        ((["a", "b", "c"], ["a", "b", "c"]), (["a", "b", "c"], ["a", "b", "c"]),
         "same_full_suite", "comparable_case_scope", 3, 3),
        ((["a", "b"], ["a", "b"]), (["b", "a"], ["b", "a"]),
         "same_subset", "comparable_case_scope", 2, 2),
        ((["a", "b"], ["a", "b"]), (["b", "c"], ["b", "c"]),
         "overlap", "shared_results_only", 1, 1),
        ((["a", "b"], ["a", "b"]), (["a", "b"], ["a"]),
         "same_subset", "shared_results_only", 2, 1),
        ((["a"], ["a"]), (["b"], ["b"]),
         "disjoint", "not_comparable", 0, 0),
        ((["a"], ["a"]), ([], []),
         "empty", "not_comparable", 0, 0),
        ((None, ["a"]), (["a"], ["a"]),
         "unknown", "unknown_selection", None, 1),
        ((None, ["a"]), (["b"], ["b"]),
         "unknown", "not_comparable", None, 0),
    ],
)
def test_regression_report_distinguishes_selection_and_shared_results(
    a, b, relation, status, shared_selected, shared_results,
):
    result = RegressionEngine.compare(snapshot("run_a", *a), snapshot("run_b", *b))
    scope = result.model_dump(mode="json")["comparison_scope"]
    assert (scope["selection_relation"], scope["status"]) == (relation, status)
    assert scope["shared_selected_case_count"] == shared_selected
    assert scope["shared_result_count"] == shared_results
    assert result.passed_delta == len(b[1]) - len(a[1])
    assert result.regressions == [] and result.fixes == []


def test_legacy_comparison_payload_without_scope_still_loads():
    result = RegressionEngine.compare(
        snapshot("run_a", ["a"], ["a"]), snapshot("run_b", ["a"], ["a"]),
    )
    snapshot_without_scope = result.model_dump()
    snapshot_without_scope.pop("comparison_scope")
    parsed = RegressionReport.model_validate(snapshot_without_scope)
    assert parsed.comparison_scope is None and parsed.passed_delta == 0
