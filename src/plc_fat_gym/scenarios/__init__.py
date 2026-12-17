"""Open YAML scenario format (``schema_version: "1.0"``) for PLC-FAT-Gym.

Public surface::

    from plc_fat_gym.scenarios import ScenarioLoader, ScenarioValidator

    loader = ScenarioLoader()
    for summary in loader.list_scenarios():
        print(summary.id, summary.test_case_count)
    bundle = loader.load_scenario(summary.id)
"""

from __future__ import annotations

from .loader import ScenarioLoader
from .schema import (
    VALID_IEC_TYPES,
    DefectSampleSpec,
    DefectsManifest,
    EnvironmentSpec,
    RequirementSpec,
    ScenarioBundle,
    ScenarioIOSpec,
    ScenarioSpec,
    ScenarioSummary,
    ScenarioTestSuite,
    TestCaseSpec,
    TestStepSpec,
)
from .validator import (
    DRAFT_2020_12_URI,
    SCHEMA_FILENAMES,
    ScenarioValidationError,
    ScenarioValidator,
    is_safe_filename,
    safe_load_yaml_no_duplicates,
)

__all__ = [
    # schema models / constants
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
    # validation
    "DRAFT_2020_12_URI",
    "SCHEMA_FILENAMES",
    "ScenarioValidationError",
    "ScenarioValidator",
    "is_safe_filename",
    "safe_load_yaml_no_duplicates",
    # loading
    "ScenarioLoader",
]
