"""Backend capability descriptors.

Every backend MUST describe itself honestly: capabilities that IronPLC does not provide
(for example external per-scan interactive memory injection) are reported as ``False`` and
also listed in :attr:`BackendCapabilities.unsupported_features`.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class StimulusMode(StrEnum):
    """How a backend accepts deterministic per-scan input stimulus.

    ``native_ipc``
        The runtime natively exposes an external API for writing inputs between scans.
    ``compiled_iec_harness``
        Input stimulus is embedded into an auto-generated IEC 61131-3 harness that is
        compiled together with the candidate program and executed inside the real VM.
    ``unsupported``
        The backend cannot deliver deterministic per-scan stimulus.
    """

    NATIVE_IPC = "native_ipc"
    COMPILED_IEC_HARNESS = "compiled_iec_harness"
    UNSUPPORTED = "unsupported"


class BackendCapabilities(BaseModel):
    """Static capability report of a backend adapter (all values probed against the real toolchain)."""

    backend_name: str
    backend_version: str = "unavailable"
    available: bool = False
    binary_paths: dict[str, str] = Field(default_factory=dict)
    dialect: str = "iec61131-3-ed2"

    supports_validation: bool = False
    supports_compilation: bool = False
    supports_explicit_scan_interval: bool = False
    supports_simulated_time: bool = False
    supports_deterministic_stimulus: bool = False
    supports_interactive_step_ipc: bool = False
    supports_continuous_state: bool = False
    supports_per_scan_trace: bool = False

    stimulus_mode: StimulusMode = StimulusMode.UNSUPPORTED

    supported_types: list[str] = Field(default_factory=list)
    supported_standard_fbs: list[str] = Field(default_factory=list)
    unsupported_features: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
