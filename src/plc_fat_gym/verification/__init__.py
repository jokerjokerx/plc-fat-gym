"""Verification layer: assertions, run-to-run regression and test-quality metrics."""

from __future__ import annotations

from .assertions import (
    DEFAULT_TOLERANCE,
    AcceptanceOutcome,
    AssertionEngine,
    AssertionFailure,
    ScenarioRunReport,
    TestCaseResult,
    Verdict,
)
from .regression import (
    CaseComparison,
    ComparisonStatus,
    RegressionEngine,
    RegressionReport,
)
from .test_quality import (
    DefectCategory,
    DefectEvaluationItem,
    TestQualityEngine,
    TestQualityReport,
)

__all__ = [
    "AcceptanceOutcome",
    "AssertionEngine",
    "AssertionFailure",
    "CaseComparison",
    "ComparisonStatus",
    "DEFAULT_TOLERANCE",
    "DefectCategory",
    "DefectEvaluationItem",
    "RegressionEngine",
    "RegressionReport",
    "ScenarioRunReport",
    "TestCaseResult",
    "TestQualityEngine",
    "TestQualityReport",
    "Verdict",
]
