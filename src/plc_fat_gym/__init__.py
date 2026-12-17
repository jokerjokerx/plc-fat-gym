"""PLC-FAT-Gym — deterministic factory-acceptance test bench for IEC 61131-3 PLC programs.

**Virtual-only. Not a functional-safety certification tool.**
PLC-FAT-Gym executes candidate IEC 61131-3 Structured Text programs only inside
isolated virtual software PLC backends. It is not certified, assessed, or approved
under IEC 61508, IEC 62061, ISO 13849, or any other functional-safety standard,
and it is not a substitute for hardware-in-the-loop testing, certified safety
PLCs, or on-site FAT/SAT. ``ACCEPTED`` is software-behaviour evidence for one
pinned virtual backend, dialect, scenario version, and time line only.
See ``docs/safety-boundaries.md`` for the normative boundaries.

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
