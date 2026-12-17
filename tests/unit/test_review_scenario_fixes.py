"""Regression tests for the scenario/schema review fixes (task-7).

These tests are intentionally backend-free; the real-IronPLC behavioural
regressions live in ``tests/integration/test_review_scenario_fixes.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest
import yaml
from pydantic import ValidationError

from plc_fat_gym.scenarios import (
    EnvironmentSpec,
    ScenarioLoader,
    ScenarioValidationError,
    ScenarioValidator,
)
from plc_fat_gym.scenarios import loader as loader_module

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios"
SCHEMAS = ROOT / "schemas"

EXPECTED_INTERVALS = {
    "auto_counter_004": None,
    "conveyor_sorting_001": [10],
    "motor_start_stop_001": None,
    "multi_conveyor_005": [10],
    "traffic_light_003": [10],
}


def scenario_data() -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "id": "lamp_latch",
        "name": "灯锁存控制",
        "name_en": "Lamp Latch Control",
        "category": "motor_control",
        "difficulty": "beginner",
        "environment": {
            "simulation_only": True,
            "scan_interval_ms": 10,
            "duration_ms": 1000,
            "max_scans": 100,
        },
        "inputs": {
            "Start": {"type": "BOOL", "initial": False},
            "Stop": {"type": "BOOL", "initial": False},
        },
        "outputs": {"Motor": {"type": "BOOL", "initial": False}},
        "requirements": [{"id": "R001", "description": "Motor 在 Start 置位后锁存。"}],
    }


def make_tests_data(
    steps: list[dict[str, Any]], *, scenario_id: str = "lamp_latch"
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "scenario_id": scenario_id,
        "test_cases": [
            {
                "id": "tc01_latch",
                "name": "case",
                "name_en": "case_en",
                "category": "normal",
                "requirement_ids": ["R001"],
                "steps": steps,
            }
        ],
    }


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _steps_by_scan(path: Path, case_id: str) -> dict[int, dict[str, Any]]:
    suite = _load_yaml(path)
    case = next(case for case in suite["test_cases"] if case["id"] == case_id)
    return {step["scan"]: step for step in case["steps"]}


# --------------------------------------------------------------------------- schema


def test_environment_supported_scan_intervals_model() -> None:
    env = EnvironmentSpec(scan_interval_ms=10, supported_scan_intervals=[10])
    assert env.supported_scan_intervals == [10]
    assert EnvironmentSpec(scan_interval_ms=20).supported_scan_intervals is None

    invalid = [
        {"scan_interval_ms": 10, "supported_scan_intervals": []},
        {"scan_interval_ms": 10, "supported_scan_intervals": [10, 10]},
        {"scan_interval_ms": 10, "supported_scan_intervals": [20]},
        {"scan_interval_ms": 10, "supported_scan_intervals": [0]},
        {"scan_interval_ms": 10, "supported_scan_intervals": [10001]},
    ]
    for kwargs in invalid:
        with pytest.raises(ValidationError):
            EnvironmentSpec(**kwargs)


def test_supported_scan_intervals_validate_through_public_scenario_validator() -> None:
    data = scenario_data()
    data["environment"]["supported_scan_intervals"] = [10]
    spec = ScenarioValidator.validate_scenario(data)
    assert spec.environment.supported_scan_intervals == [10]

    bad = scenario_data()
    bad["environment"]["supported_scan_intervals"] = [20]  # default 10 not allowed
    with pytest.raises(ScenarioValidationError, match="supported_scan_intervals"):
        ScenarioValidator.validate_scenario(bad)


def test_on_disk_json_schemas_match_generated_schemas() -> None:
    generated = ScenarioValidator.build_json_schemas()
    for filename in (
        "scenario.schema.json",
        "tests.schema.json",
        "defects_manifest.schema.json",
    ):
        on_disk = json.loads((SCHEMAS / filename).read_text(encoding="utf-8"))
        assert on_disk == generated[filename], filename


def test_io_type_is_constrained_in_the_json_schema_itself() -> None:
    schema = ScenarioValidator.build_json_schemas()["scenario.schema.json"]
    data = scenario_data()
    data["inputs"]["Start"]["type"] = "BOGUS"

    errors = list(jsonschema.Draft202012Validator(schema).iter_errors(data))
    assert errors, "JSON Schema must reject unsupported IEC types without relying on Pydantic"
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_scenario(data)

    data = scenario_data()
    data["inputs"]["Start"]["type"] = "bool"
    spec = ScenarioValidator.validate_scenario(data)
    assert spec.inputs["Start"].type == "BOOL"

    data = scenario_data()
    data["inputs"]["Start"]["type"] = " int "
    data["inputs"]["Start"]["initial"] = 5
    spec = ScenarioValidator.validate_scenario(data)
    assert spec.inputs["Start"].type == "INT"


@pytest.mark.parametrize(
    ("type_name", "initial"),
    [
        ("BOOL", 1),
        ("BOOL", 0),
        ("SINT", True),
        ("SINT", 128),
        ("USINT", -1),
        ("INT", "5"),
        ("TIME", -1),
        ("REAL", True),
        ("STRING", 5),
    ],
)
def test_initial_value_must_be_compatible_with_declared_type(type_name: str, initial: Any) -> None:
    data = scenario_data()
    data["outputs"]["Motor"]["type"] = type_name
    data["outputs"]["Motor"]["initial"] = initial
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_scenario(data)


def test_valid_initial_values_are_accepted_for_supported_types() -> None:
    for type_name, initial in [
        ("SINT", -128),
        ("SINT", 127),
        ("ULINT", 2**64 - 1),
        ("REAL", 1),
        ("REAL", 1.5),
        ("TIME", 0),
        ("STRING", "idle"),
    ]:
        data = scenario_data()
        data["outputs"]["Motor"]["type"] = type_name
        data["outputs"]["Motor"]["initial"] = initial
        spec = ScenarioValidator.validate_scenario(data)
        assert spec.outputs["Motor"].initial == initial


def test_duplicate_requirement_ids_are_rejected() -> None:
    data = scenario_data()
    data["requirements"].append({"id": "R001", "description": "重复的需求。"})
    with pytest.raises(ScenarioValidationError, match="duplicate requirement id"):
        ScenarioValidator.validate_scenario(data)


def test_test_suite_scenario_id_mismatch_and_tolerance_keys() -> None:
    spec = ScenarioValidator.validate_scenario(scenario_data())

    suite = make_tests_data(
        [{"scan": 0, "set": {"Start": False}, "expect": {"Motor": False}}],
        scenario_id="other_scenario",
    )
    with pytest.raises(ScenarioValidationError, match="scenario_id"):
        ScenarioValidator.validate_tests(suite, spec)

    good_steps = [
        {
            "scan": 0,
            "set": {"Start": False},
            "expect": {"Motor": False},
            "tolerance": {"Motor": 0.1},
        }
    ]
    parsed = ScenarioValidator.validate_tests(make_tests_data(good_steps), spec)
    assert parsed.test_cases[0].steps[0].tolerance == {"Motor": 0.1}

    scalar = make_tests_data(
        [{"scan": 0, "set": {"Start": False}, "expect": {"Motor": False}, "tolerance": 0.25}]
    )
    parsed = ScenarioValidator.validate_tests(scalar, spec)
    assert parsed.test_cases[0].steps[0].tolerance == 0.25

    unknown_key = make_tests_data(
        [
            {
                "scan": 0,
                "set": {"Start": False},
                "expect": {"Motor": False},
                "tolerance": {"NotAnOutput": 0.1},
            }
        ]
    )
    with pytest.raises(ScenarioValidationError, match="NotAnOutput"):
        ScenarioValidator.validate_tests(unknown_key, spec)

    negative_scalar = make_tests_data(
        [{"scan": 0, "set": {"Start": False}, "expect": {"Motor": False}, "tolerance": -0.1}]
    )
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_tests(negative_scalar, spec)

    negative_map = make_tests_data(
        [
            {
                "scan": 0,
                "set": {"Start": False},
                "expect": {"Motor": False},
                "tolerance": {"Motor": -0.1},
            }
        ]
    )
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_tests(negative_map, spec)


# --------------------------------------------------------------------------- loader


def test_default_scenarios_dir_uses_packaged_data_when_no_checkout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_root = tmp_path / "installed" / "plc_fat_gym"
    packaged = package_root / "_data" / "scenarios"
    packaged.mkdir(parents=True)
    empty_cwd = tmp_path / "empty-cwd"
    empty_cwd.mkdir()
    monkeypatch.chdir(empty_cwd)
    monkeypatch.setattr(
        loader_module,
        "__file__",
        str(tmp_path / "installed" / "plc_fat_gym" / "scenarios" / "loader.py"),
    )
    monkeypatch.setattr(loader_module.resources, "files", lambda package: package_root)

    assert loader_module._default_scenarios_dir() == packaged


def test_source_checkout_wins_over_packaged_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_root = tmp_path / "installed" / "plc_fat_gym"
    (package_root / "_data" / "scenarios").mkdir(parents=True)

    checkout = tmp_path / "checkout"
    (checkout / "scenarios").mkdir(parents=True)
    (checkout / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    monkeypatch.chdir(checkout)
    monkeypatch.setattr(
        loader_module,
        "__file__",
        str(tmp_path / "elsewhere" / "plc_fat_gym" / "scenarios" / "loader.py"),
    )
    monkeypatch.setattr(loader_module.resources, "files", lambda package: package_root)

    assert loader_module._default_scenarios_dir() == checkout / "scenarios"


# --------------------------------------------------------------------------- data regressions


def test_loaded_scenarios_keep_the_40_26_inventory_and_declare_intervals() -> None:
    loader = ScenarioLoader()
    summaries = loader.list_scenarios()
    assert len(summaries) == 5
    assert sum(s.test_case_count for s in summaries) == 40
    assert sum(s.defect_sample_count for s in summaries) == 26

    total_defects = 0
    for summary in summaries:
        bundle = loader.load_scenario(summary.id)
        assert bundle.spec.environment.supported_scan_intervals == EXPECTED_INTERVALS[summary.id]
        assert bundle.defects_manifest is not None
        total_defects += len(bundle.defects_manifest.defects)
        for case in bundle.tests.test_cases:
            for step in case.steps:
                assert step.expect, f"{summary.id}/{case.id}/scan {step.scan} has no expectation"
    assert total_defects == 26


def test_conveyor_regression_steps_cover_reset_restart_and_start_stop_priority() -> None:
    tests_path = SCENARIOS / "conveyor_sorting_001" / "tests.yaml"

    tc06 = _steps_by_scan(tests_path, "tc06_fault_recovery")
    assert tc06[5]["expect"]["FaultAlarm"] is True
    assert tc06[6]["expect"]["FaultAlarm"] is True
    assert tc06[7]["expect"]["Conveyor"] is False
    assert tc06[7]["expect"]["FaultAlarm"] is False
    assert tc06[8]["expect"]["Conveyor"] is False

    tc01 = _steps_by_scan(tests_path, "tc01_normal_start")
    for scan in (5, 6):
        assert tc01[scan]["set"]["Start"] is True
        assert tc01[scan]["set"]["Stop"] is True
        assert tc01[scan]["expect"]["Conveyor"] is False

    tc02 = _steps_by_scan(tests_path, "tc02_normal_stop")
    assert tc02[8]["set"]["Start"] is True and tc02[8]["set"]["Stop"] is True
    assert tc02[8]["expect"]["Conveyor"] is False
    assert tc02[9]["set"]["Start"] is True and tc02[9]["set"]["Stop"] is False
    assert tc02[9]["expect"]["Conveyor"] is True
    assert tc02[9]["expect"]["CountA"] == 1


def test_multi_conveyor_regression_steps_and_wrong_start_order_scope() -> None:
    tests_path = SCENARIOS / "multi_conveyor_005" / "tests.yaml"

    tc01 = _steps_by_scan(tests_path, "tc01_initial_state")
    for scan in (3, 4):
        assert tc01[scan]["set"]["Start"] is True
        assert tc01[scan]["set"]["Stop"] is True
        assert tc01[scan]["expect"] == {
            "Belt3": False,
            "Belt2": False,
            "Belt1": False,
            "Alarm": False,
            "Running": False,
        }

    tc04 = _steps_by_scan(tests_path, "tc04_sequential_stop_drain")
    assert tc04[12]["set"] == {"Start": True, "Stop": True, "JamSensor": False, "Reset": False}
    for scan in (13, 14):
        assert tc04[scan]["set"]["Start"] is True
        assert tc04[scan]["set"]["Stop"] is False
        assert tc04[scan]["expect"]["Belt2"] is True
    assert tc04[15]["set"]["Start"] is False

    sample = (
        SCENARIOS
        / "multi_conveyor_005"
        / "defective_examples"
        / "wrong_start_order.st"
    ).read_text(encoding="utf-8")
    # M-02: the extra partial-start Stop shortcut was removed; only start order differs.
    assert "IF Stop AND ((State = 1) OR (State = 2)) THEN" not in sample
    assert "IF Stop AND ((State = 1) OR (State = 2) OR (State = 3)) THEN" in sample
    assert "IF State = 1 THEN\n                State := 5;" in sample


def test_multi_conveyor_r006_wording_is_unambiguous() -> None:
    scenario = _load_yaml(SCENARIOS / "multi_conveyor_005" / "scenario.yaml")
    requirement = next(r for r in scenario["requirements"] if r["id"] == "R006")
    assert "Alarm=TRUE 或 JamSensor=TRUE 期间按 Reset 不生效" not in requirement["description"]
    assert "JamSensor=TRUE 期间按 Reset 不生效" in requirement["description"]
    assert "Alarm=TRUE 期间按 Start 不得启动任何皮带" in requirement["description"]
    assert "Reset is ignored while JamSensor=TRUE" in requirement["description_en"]


def test_traffic_reference_avoids_duplicate_ton_calls_on_state_one_entry() -> None:
    source = (SCENARIOS / "traffic_light_003" / "reference.st").read_text(encoding="utf-8")
    assert "IF OldState = 4 THEN\n                t1(IN := TRUE, PT := T#60ms);" in source
