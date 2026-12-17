"""Backend registry — the only import downstream team members need.

Usage::

    from plc_fat_gym.backends import get_backend, list_backends

    with get_backend("ironplc") as backend:
        caps = backend.capabilities()
        result = backend.validate(source)
"""

from __future__ import annotations

from .base import (
    BackendAdapter,
    BackendExecutionResult,
    CompiledProgram,
    Diagnostic,
    ExecutionRequest,
    IODirection,
    IOVarSpec,
    ScanTraceRow,
    StimulusEvent,
    ValidationResult,
)
from .capabilities import BackendCapabilities, StimulusMode

__all__ = [
    "BackendAdapter",
    "BackendCapabilities",
    "BackendExecutionResult",
    "CompiledProgram",
    "Diagnostic",
    "ExecutionRequest",
    "IODirection",
    "IOVarSpec",
    "ScanTraceRow",
    "StimulusEvent",
    "StimulusMode",
    "ValidationResult",
    "get_backend",
    "list_backends",
]

_AVAILABLE_BACKENDS: tuple[str, ...] = ("ironplc",)


def get_backend(name: str = "ironplc") -> BackendAdapter:
    """Instantiate a fresh backend adapter by name (default: ``ironplc``)."""
    key = (name or "ironplc").strip().lower()
    if key == "ironplc":
        from .ironplc import IronPLCBackend

        return IronPLCBackend()
    raise ValueError(f"Unknown backend '{name}'. Available backends: {', '.join(_AVAILABLE_BACKENDS)}")


def list_backends() -> list[BackendCapabilities]:
    """Probe every registered backend and return their capability descriptors."""
    from .ironplc import IronPLCBackend

    results: list[BackendCapabilities] = []
    backend = IronPLCBackend()
    try:
        results.append(backend.capabilities())
    finally:
        backend.close()
    return results
