"""PLC-FAT-Gym — deterministic factory-acceptance test bench for IEC 61131-3 PLC programs.

Public surface:

* backends: ``get_backend``, ``list_backends``
* core: ``AcceptanceEngine``, ``SuiteRunItem``, ``SuiteRunReport``, report models
* verification: ``Verdict``, ``AcceptanceOutcome``, ``AssertionEngine``,
  ``RegressionEngine``, ``TestQualityEngine`` and their report models

All program validation, compilation and execution is performed by the real
IronPLC toolchain (``ironplcc`` / ``ironplcmcp``) deployed under
``.tools/ironplc/bin``.
"""

from __future__ import annotations

__version__ = "0.1.0"

from .backends import get_backend, list_backends
from .core import (
    AcceptanceEngine,
    ExecutionLimits,
    SuiteRunItem,
    SuiteRunReport,
)
from .verification import (
    AcceptanceOutcome,
    AssertionEngine,
    AssertionFailure,
    CaseComparison,
    DefectCategory,
    DefectEvaluationItem,
    RegressionEngine,
    RegressionReport,
    ScenarioRunReport,
    TestCaseResult,
    TestQualityEngine,
    TestQualityReport,
    Verdict,
)

__all__ = [
    "__version__",
    "AcceptanceEngine",
    "AcceptanceOutcome",
    "AssertionEngine",
    "AssertionFailure",
    "CaseComparison",
    "DefectCategory",
    "DefectEvaluationItem",
    "ExecutionLimits",
    "RegressionEngine",
    "RegressionReport",
    "ScenarioRunReport",
    "SuiteRunItem",
    "SuiteRunReport",
    "TestCaseResult",
    "TestQualityEngine",
    "TestQualityReport",
    "Verdict",
    "get_backend",
    "list_backends",
]
