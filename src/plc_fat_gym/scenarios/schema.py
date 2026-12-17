"""Pydantic v2 models for PLC-FAT-Gym scenario specifications.

These models are the single source of truth for the open YAML scenario format
(``schema_version: "1.0"``):

* ``scenario.yaml``  -> :class:`ScenarioSpec`
* ``tests.yaml``     -> :class:`ScenarioTestSuite`
* ``defective_examples/manifest.yaml`` -> :class:`DefectsManifest`

JSON Schema files under ``schemas/`` are generated from these models by
:class:`plc_fat_gym.scenarios.validator.ScenarioValidator`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

VALID_IEC_TYPES: frozenset[str] = frozenset(
    {
        "BOOL",
        "SINT",
        "INT",
        "DINT",
        "LINT",
        "USINT",
        "UINT",
        "UDINT",
        "ULINT",
        "REAL",
        "LREAL",
        "BYTE",
        "WORD",
        "DWORD",
        "LWORD",
        "TIME",
        "STRING",
        "WSTRING",
    }
)

_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,63}$"

# JSON Schema (ECMA-262) pattern matching the supported IEC types while remaining
# consistent with the case-insensitive Pydantic validator below.
_IEC_TYPE_PATTERN = (
    r"^\s*(?:"
    + "|".join(
        "".join(f"[{character.lower()}{character.upper()}]" for character in type_name)
        for type_name in sorted(VALID_IEC_TYPES)
    )
    + r")\s*$"
)

_INTEGER_BOUNDS: dict[str, tuple[int, int]] = {
    "SINT": (-(2**7), 2**7 - 1),
    "INT": (-(2**15), 2**15 - 1),
    "DINT": (-(2**31), 2**31 - 1),
    "LINT": (-(2**63), 2**63 - 1),
    "USINT": (0, 2**8 - 1),
    "UINT": (0, 2**16 - 1),
    "UDINT": (0, 2**32 - 1),
    "ULINT": (0, 2**64 - 1),
    "BYTE": (0, 2**8 - 1),
    "WORD": (0, 2**16 - 1),
    "DWORD": (0, 2**32 - 1),
    "LWORD": (0, 2**64 - 1),
}


def _initial_is_compatible(type_name: str, value: Any) -> bool:
    """Return whether ``value`` can be represented by the declared IEC type."""

    if type_name == "BOOL":
        return isinstance(value, bool)
    if type_name in _INTEGER_BOUNDS:
        if isinstance(value, bool) or not isinstance(value, int):
            return False
        lower, upper = _INTEGER_BOUNDS[type_name]
        return lower <= value <= upper
    if type_name in {"REAL", "LREAL"}:
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if type_name == "TIME":
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if type_name in {"STRING", "WSTRING"}:
        return isinstance(value, str)
    return False


class _StrictModel(BaseModel):
    """Base model: unknown YAML keys are rejected everywhere."""

    model_config = ConfigDict(extra="forbid")


class EnvironmentSpec(_StrictModel):
    """Execution environment constraints for a scenario."""

    simulation_only: Literal[True] = True
    scan_interval_ms: int = Field(default=10, ge=1, le=10000)
    supported_scan_intervals: list[Annotated[int, Field(ge=1, le=10000)]] | None = Field(
        default=None, min_length=1
    )
    duration_ms: int = Field(default=1000, ge=1, le=60000)
    max_scans: int | None = Field(default=None, ge=1, le=1000)
    dialect: str = "iec61131-3-ed2"

    @field_validator("simulation_only", mode="before")
    @classmethod
    def _require_simulation_only(cls, value: Any) -> Any:
        if value is not True:
            raise ValueError(
                "simulation_only must be true: only isolated in-memory simulation "
                "environments are supported"
            )
        return True

    @field_validator("supported_scan_intervals")
    @classmethod
    def _validate_unique_supported_intervals(
        cls, value: list[int] | None
    ) -> list[int] | None:
        if value is not None and len(set(value)) != len(value):
            raise ValueError("supported_scan_intervals must not contain duplicates")
        return value

    @model_validator(mode="after")
    def _validate_default_interval_is_supported(self) -> Self:
        if (
            self.supported_scan_intervals is not None
            and self.scan_interval_ms not in self.supported_scan_intervals
        ):
            raise ValueError(
                "supported_scan_intervals must include the scenario's default "
                f"scan_interval_ms ({self.scan_interval_ms})"
            )
        return self

    @property
    def effective_max_scans(self) -> int:
        if self.max_scans is not None:
            return self.max_scans
        return min(1000, max(1, self.duration_ms // self.scan_interval_ms))


class ScenarioIOSpec(_StrictModel):
    """One PLC input or output variable exposed by a scenario."""

    type: str = Field(json_schema_extra={"pattern": _IEC_TYPE_PATTERN})
    initial: bool | int | float | str | None = None
    tolerance: float | None = Field(default=None, ge=0.0)
    description: str = ""
    description_en: str = ""

    @field_validator("type", mode="after")
    @classmethod
    def _validate_iec_type(cls, value: str) -> str:
        normalized = value.strip().upper()
        if normalized not in VALID_IEC_TYPES:
            raise ValueError(
                f"unsupported IEC 61131-3 type {value!r}; "
                f"expected one of: {', '.join(sorted(VALID_IEC_TYPES))}"
            )
        return normalized

    @model_validator(mode="after")
    def _validate_initial_matches_type(self) -> Self:
        if self.initial is not None and not _initial_is_compatible(self.type, self.initial):
            raise ValueError(
                f"initial value {self.initial!r} is not compatible with declared "
                f"IEC type {self.type}"
            )
        return self


class RequirementSpec(_StrictModel):
    """A natural-language functional requirement a program must satisfy."""

    id: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1)
    description_en: str = ""


class ScenarioSpec(_StrictModel):
    """Root model for ``scenario.yaml``."""

    schema_version: Literal["1.0"] = "1.0"
    id: str = Field(pattern=_ID_PATTERN)
    name: str = Field(min_length=1)
    name_en: str = ""
    description: str = ""
    description_en: str = ""
    category: str = Field(min_length=1)
    difficulty: Literal["beginner", "intermediate", "advanced"] = "beginner"
    environment: EnvironmentSpec = Field(default_factory=EnvironmentSpec)
    inputs: dict[str, ScenarioIOSpec] = Field(min_length=1)
    outputs: dict[str, ScenarioIOSpec] = Field(min_length=1)
    requirements: list[RequirementSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_requirement_ids(self) -> Self:
        seen: set[str] = set()
        for requirement in self.requirements:
            if requirement.id in seen:
                raise ValueError(f"duplicate requirement id: {requirement.id!r}")
            seen.add(requirement.id)
        return self


class TestStepSpec(_StrictModel):
    """A single stimulus / expectation point inside a test case."""

    scan: int = Field(ge=0)
    set: dict[str, Any] = Field(default_factory=dict)
    expect: dict[str, Any] = Field(default_factory=dict)
    tolerance: (
        dict[str, Annotated[float, Field(ge=0.0)]]
        | Annotated[float, Field(ge=0.0)]
        | None
    ) = None


class TestCaseSpec(_StrictModel):
    """One deterministic test case executed by the scenario runner."""

    id: str = Field(pattern=_ID_PATTERN)
    name: str = ""
    name_en: str = ""
    category: Literal["normal", "fault", "boundary", "recovery", "initialization"] = "normal"
    requirement_ids: list[str] = Field(default_factory=list)
    scan_interval_ms: int | None = Field(default=None, ge=1, le=10000)
    total_scans: int | None = Field(default=None, ge=1, le=1000)
    steps: list[TestStepSpec] = Field(min_length=1)

    def effective_total_scans(self) -> int:
        max_scan = max(step.scan for step in self.steps)
        required = max_scan + 1
        if self.total_scans is None:
            return required
        return max(self.total_scans, required)


class ScenarioTestSuite(_StrictModel):
    """Root model for ``tests.yaml``."""

    schema_version: Literal["1.0"] = "1.0"
    scenario_id: str | None = None
    test_cases: list[TestCaseSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _validate_unique_case_ids(self) -> Self:
        seen: set[str] = set()
        for test_case in self.test_cases:
            if test_case.id in seen:
                raise ValueError(f"duplicate test case id: {test_case.id!r}")
            seen.add(test_case.id)
        return self


class DefectSampleSpec(_StrictModel):
    """One defective (non-equivalent) program example shipped with a scenario."""

    id: str = Field(pattern=_ID_PATTERN)
    file: str = Field(min_length=1, max_length=256)
    name: str = Field(min_length=1)
    name_en: str = ""
    description: str = ""
    description_en: str = ""
    category: Literal[
        "valid_non_equivalent", "compile_error", "equivalent_mutant", "inconclusive"
    ] = "valid_non_equivalent"
    defect_type: str = "logic"
    target_requirement_ids: list[str] = Field(default_factory=list)
    reviewed_by: str = "human_curated"


class DefectsManifest(_StrictModel):
    """Root model for ``defective_examples/manifest.yaml``."""

    schema_version: Literal["1.0"] = "1.0"
    defects: list[DefectSampleSpec] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_defect_ids(self) -> Self:
        seen: set[str] = set()
        for defect in self.defects:
            if defect.id in seen:
                raise ValueError(f"duplicate defect id: {defect.id!r}")
            seen.add(defect.id)
        return self


class ScenarioSummary(_StrictModel):
    """Lightweight scenario description returned by ``ScenarioLoader.list_scenarios``."""

    id: str
    name: str
    name_en: str
    category: str
    difficulty: str
    scan_interval_ms: int
    duration_ms: int
    test_case_count: int
    defect_sample_count: int
    scenario_sha256: str


class ScenarioBundle(_StrictModel):
    """Fully loaded and validated scenario directory."""

    spec: ScenarioSpec
    tests: ScenarioTestSuite
    scenario_dir: str
    scenario_sha256: str
    reference_source: str | None = None
    defects_manifest: DefectsManifest | None = None
    defective_sources: dict[str, str] = Field(default_factory=dict)


__all__ = [
    "VALID_IEC_TYPES",
    "EnvironmentSpec",
    "ScenarioIOSpec",
    "RequirementSpec",
    "ScenarioSpec",
    "TestStepSpec",
    "TestCaseSpec",
    "ScenarioTestSuite",
    "DefectSampleSpec",
    "DefectsManifest",
    "ScenarioSummary",
    "ScenarioBundle",
]
