"""Backend-neutral data models and the abstract backend adapter contract.

Downstream modules (case corpus, defect injection, evaluation and reporting) depend ONLY on
these models and on :class:`BackendAdapter`. Backend-specific mechanics stay behind the adapter.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .capabilities import BackendCapabilities


class IODirection(StrEnum):
    """Direction of an I/O variable relative to the PLC program."""

    INPUT = "input"
    OUTPUT = "output"
    IN_OUT = "in_out"


class IOVarSpec(BaseModel):
    """Schema entry describing one PLC I/O variable."""

    name: str
    var_type: str
    initial: bool | int | float | str | None = None


class Diagnostic(BaseModel):
    """Compiler / runtime / adapter diagnostic message."""

    severity: Literal["error", "warning", "info"] = "error"
    message: str
    code: str | None = None
    line: int | None = None
    column: int | None = None


class ValidationResult(BaseModel):
    """Result of syntax + semantic validation (no bytecode produced)."""

    ok: bool
    backend_name: str
    backend_version: str
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class CompiledProgram(BaseModel):
    """Result of compiling one candidate ST program into a runnable backend artifact."""

    ok: bool
    program_id: str
    program_name: str | None = None
    source_code: str
    source_sha256: str
    backend_name: str
    backend_version: str
    artifact_path: str | None = None
    container_id: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class StimulusEvent(BaseModel):
    """Set one or more input variables at a specific scan index (0-based).

    Values persist on the input until a later stimulus event changes them (or the program
    itself overwrites the variable).
    """

    scan: int
    set_values: dict[str, Any]


class ExecutionRequest(BaseModel):
    """Everything needed to run a compiled program deterministically for ``total_scans`` scans."""

    scan_interval_ms: int = 10
    total_scans: int
    inputs: dict[str, IOVarSpec]
    outputs: dict[str, IOVarSpec]
    stimulus: list[StimulusEvent] = Field(default_factory=list)
    seed: int = 42
    timeout_seconds: float = Field(
        default=5.0,
        description=(
            "Wall-clock budget in seconds. The adapter may cap it further "
            "(IronPLC caps at 5000 ms); the default is already the cap used by "
            "the engine so no silent truncation happens."
        ),
    )


class ScanTraceRow(BaseModel):
    """One scan's sampled I/O state (end-of-scan values, plus the inputs applied for that scan)."""

    scan: int
    timestamp_ms: int
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    internals: dict[str, Any] = Field(default_factory=dict)

    @field_validator("scan")
    @classmethod
    def _validate_scan(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("scan must be a non-negative integer")
        return value

    @field_validator("timestamp_ms")
    @classmethod
    def _validate_timestamp(cls, value: int) -> int:
        if isinstance(value, bool) or value < 0:
            raise ValueError("timestamp_ms must be a non-negative integer")
        return value


class BackendExecutionResult(BaseModel):
    """Result of a deterministic multi-scan execution."""

    status: Literal["OK", "COMPILE_ERROR", "RUNTIME_ERROR", "TIMEOUT", "UNSUPPORTED"]
    termination_reason: str
    backend_name: str
    backend_version: str
    scan_interval_ms: int
    completed_scans: int
    trace: list[ScanTraceRow] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    truncated: bool = False


class BackendAdapter(ABC):
    """Unified PLC backend interface (7 core methods + context-manager support)."""

    # -- lifecycle / introspection -------------------------------------------------------
    @abstractmethod
    def capabilities(self) -> BackendCapabilities:
        """Return the honest, probed capability descriptor of this backend."""

    @abstractmethod
    def validate(
        self,
        source_code: str,
        inputs: dict[str, IOVarSpec] | None = None,
        outputs: dict[str, IOVarSpec] | None = None,
    ) -> ValidationResult:
        """Check candidate ST source for syntax + semantic correctness (no artifact)."""

    @abstractmethod
    def compile(
        self,
        source_code: str,
        program_id: str = "candidate",
        inputs: dict[str, IOVarSpec] | None = None,
        outputs: dict[str, IOVarSpec] | None = None,
    ) -> CompiledProgram:
        """Compile the candidate ST program into a backend execution artifact."""

    @abstractmethod
    def reset(self) -> None:
        """Drop all execution state and cached traces/containers (fresh VM on next execute)."""

    @abstractmethod
    def execute(
        self,
        compiled: CompiledProgram,
        request: ExecutionRequest,
    ) -> BackendExecutionResult:
        """Execute a compiled program with deterministic per-scan stimulus and record a trace."""

    @abstractmethod
    def read_trace(self, start_scan: int = 0, end_scan: int | None = None) -> list[ScanTraceRow]:
        """Return trace rows from the most recent execution, half-open range ``[start, end)``."""

    @abstractmethod
    def close(self) -> None:
        """Release all backend resources (subprocesses, temp artifacts). Idempotent."""

    # -- context manager ------------------------------------------------------------------
    def __enter__(self) -> "BackendAdapter":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()
