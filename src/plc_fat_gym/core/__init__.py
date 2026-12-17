"""Core sandbox, clock, I/O mapping, acceptance engine and report models."""

from __future__ import annotations

from .clock import VirtualClock
from .io_mapping import IOMapper
from .session import (
    WINDOWS_RESERVED_NAMES,
    ExecutionLimits,
    RunSession,
    SandboxViolationError,
    compute_sha256,
    resolve_within_root,
    validate_safe_filename,
    validate_safe_identifier,
    validate_source_size,
)
from .engine import (
    AcceptanceEngine,
    SuiteRunItem,
    SuiteRunReport,
)
from ..verification.assertions import (
    AcceptanceOutcome,
    AssertionFailure,
    ScenarioRunReport,
    TestCaseResult,
    Verdict,
)

__all__ = [
    "WINDOWS_RESERVED_NAMES",
    "AcceptanceEngine",
    "AcceptanceOutcome",
    "AssertionFailure",
    "ExecutionLimits",
    "IOMapper",
    "RunSession",
    "SandboxViolationError",
    "ScenarioRunReport",
    "SuiteRunItem",
    "SuiteRunReport",
    "TestCaseResult",
    "Verdict",
    "VirtualClock",
    "compute_sha256",
    "resolve_within_root",
    "validate_safe_filename",
    "validate_safe_identifier",
    "validate_source_size",
]
