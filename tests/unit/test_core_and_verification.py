"""Unit and real-backend tests for PLC-FAT-Gym core + verification layers."""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Any

import pytest

import plc_fat_gym
from plc_fat_gym.backends.base import (
    BackendExecutionResult,
    Diagnostic,
    IOVarSpec,
    ScanTraceRow,
    StimulusEvent,
)
from plc_fat_gym.core import (
    AcceptanceEngine,
    AcceptanceOutcome,
    AssertionFailure,
    ExecutionLimits,
    IOMapper,
    RunSession,
    SandboxViolationError,
    ScenarioRunReport,
    SuiteRunItem,
    SuiteRunReport,
    TestCaseResult,
    Verdict,
    VirtualClock,
    compute_sha256,
    resolve_within_root,
    validate_safe_filename,
    validate_safe_identifier,
    validate_source_size,
)
from plc_fat_gym.scenarios import (
    DefectSampleSpec,
    DefectsManifest,
    ScenarioBundle,
    ScenarioLoader,
    ScenarioSpec,
    ScenarioTestSuite,
    ScenarioValidationError,
    ScenarioValidator,
    is_safe_filename,
    safe_load_yaml_no_duplicates,
)
from plc_fat_gym.trace import (
    TraceLimitExceededError,
    TraceRecorder,
    TraceReplay,
    TraceDiffResult,
    diff_traces,
)
from plc_fat_gym.verification import (
    AssertionEngine,
    CaseComparison,
    DefectCategory,
    DefectEvaluationItem,
    RegressionEngine,
    RegressionReport,
    TestQualityEngine,
    TestQualityReport,
)


# =============================================================================
# Shared fixtures / helpers
# =============================================================================


LAMP_SCENARIO_YAML = """schema_version: "1.0"
id: lamp_latch
name: 灯锁存控制
name_en: Lamp Latch Control
description: Start 置位并锁存 Motor，Stop 立即复位。
category: motor_control
difficulty: beginner
environment:
  simulation_only: true
  scan_interval_ms: 10
  duration_ms: 1000
  max_scans: 100
  dialect: iec61131-3-ed2
inputs:
  Start:
    type: BOOL
    initial: false
  Stop:
    type: BOOL
    initial: false
outputs:
  Motor:
    type: BOOL
    initial: false
requirements:
  - id: R001
    description: Motor 在 Start 置位后锁存，直到 Stop 复位。
"""

LAMP_TESTS_YAML = """schema_version: "1.0"
scenario_id: lamp_latch
test_cases:
  - id: tc01_latch
    name: 置位锁存与停止复位
    name_en: Latch on start and reset on stop
    category: normal
    requirement_ids: [R001]
    steps:
      - scan: 0
        set: { Start: false, Stop: false }
        expect: { Motor: false }
      - scan: 1
        set: { Start: true, Stop: false }
        expect: { Motor: true }
      - scan: 2
        set: { Start: false, Stop: false }
        expect: { Motor: true }
      - scan: 3
        set: { Start: false, Stop: true }
        expect: { Motor: false }
  - id: tc02_initial_idle
    name: 初始空闲
    name_en: Initial idle
    category: initialization
    requirement_ids: [R001]
    steps:
      - scan: 0
        set: { Start: false, Stop: false }
        expect: { Motor: false }
"""

LAMP_MANIFEST_YAML = """schema_version: "1.0"
defects:
  - id: ignores_stop
    file: ignores_stop.st
    name: 忽略停止按钮
    name_en: Ignores stop button
    category: valid_non_equivalent
    defect_type: reset_logic
    target_requirement_ids: [R001]
  - id: never_latches
    file: never_latches.st
    name: 永不置位
    name_en: Never latches
    category: valid_non_equivalent
    defect_type: latch_logic
    target_requirement_ids: [R001]
  - id: syntax_broken
    file: syntax_broken.st
    name: 语法错误样本
    name_en: Broken syntax sample
    category: compile_error
    defect_type: syntax
  - id: refactor_equivalent
    file: refactor_equivalent.st
    name: 等价重构
    name_en: Equivalent refactor
    category: equivalent_mutant
    defect_type: equivalent
"""

LAMP_REFERENCE_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    VAR
        Run : BOOL;
    END_VAR
    IF Stop THEN
        Run := FALSE;
    ELSIF Start THEN
        Run := TRUE;
    END_IF;
    Motor := Run;
END_PROGRAM
"""

LAMP_DEFECT_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    VAR
        Run : BOOL;
    END_VAR
    IF Start THEN
        Run := TRUE;
    END_IF;
    Motor := Run;
END_PROGRAM
"""

LAMP_NEVER_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    Motor := FALSE;
END_PROGRAM
"""

LAMP_SYNTAX_ST = """PROGRAM Main
    VAR
        x : INT;
    END_VAR
    x := ;
END_PROGRAM
"""

LAMP_EQUIV_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    VAR
        Latched : BOOL;
    END_VAR
    IF Stop THEN
        Latched := FALSE;
    ELSIF Start THEN
        Latched := TRUE;
    END_IF;
    Motor := Latched;
END_PROGRAM
"""


def write_lamp_scenario(scenarios_root: Path) -> Path:
    scenario_dir = scenarios_root / "lamp_latch"
    defects_dir = scenario_dir / "defective_examples"
    defects_dir.mkdir(parents=True, exist_ok=True)
    (scenario_dir / "scenario.yaml").write_text(
        LAMP_SCENARIO_YAML, encoding="utf-8", newline="\n"
    )
    (scenario_dir / "tests.yaml").write_text(
        LAMP_TESTS_YAML, encoding="utf-8", newline="\n"
    )
    (scenario_dir / "reference.st").write_text(
        LAMP_REFERENCE_ST, encoding="utf-8", newline="\n"
    )
    (defects_dir / "manifest.yaml").write_text(
        LAMP_MANIFEST_YAML, encoding="utf-8", newline="\n"
    )
    (defects_dir / "ignores_stop.st").write_text(
        LAMP_DEFECT_ST, encoding="utf-8", newline="\n"
    )
    (defects_dir / "never_latches.st").write_text(
        LAMP_NEVER_ST, encoding="utf-8", newline="\n"
    )
    (defects_dir / "syntax_broken.st").write_text(
        LAMP_SYNTAX_ST, encoding="utf-8", newline="\n"
    )
    (defects_dir / "refactor_equivalent.st").write_text(
        LAMP_EQUIV_ST, encoding="utf-8", newline="\n"
    )
    return scenarios_root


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


def make_spec() -> ScenarioSpec:
    return ScenarioValidator.validate_scenario(scenario_data())


def make_tests_data(
    steps: list[dict[str, Any]],
    case_id: str = "tc01_latch",
    scenario_id: str = "lamp_latch",
) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "scenario_id": scenario_id,
        "test_cases": [
            {
                "id": case_id,
                "name": "case",
                "name_en": "case_en",
                "category": "normal",
                "requirement_ids": ["R001"],
                "steps": steps,
            }
        ],
    }


def make_test_case(steps: list[dict[str, Any]]):
    suite = ScenarioValidator.validate_tests(make_tests_data(steps), make_spec())
    return suite.test_cases[0]


def float_spec(outputs: dict[str, Any] | None = None) -> ScenarioSpec:
    outputs = outputs or {
        "Level": {"type": "REAL", "tolerance": 0.05},
        "Ratio": {"type": "REAL"},
        "Elapsed": {"type": "TIME"},
        "Flag": {"type": "BOOL"},
        "Count": {"type": "INT"},
    }
    data = {
        "schema_version": "1.0",
        "id": "float_demo",
        "name": "浮点样例",
        "category": "math",
        "environment": {
            "simulation_only": True,
            "scan_interval_ms": 10,
            "duration_ms": 1000,
            "max_scans": 100,
        },
        "inputs": {"X": {"type": "BOOL", "initial": False}},
        "outputs": outputs,
    }
    return ScenarioValidator.validate_scenario(data)


def trace_row(scan: int, outputs: dict[str, Any], inputs: dict[str, Any] | None = None,
              interval: int = 10) -> ScanTraceRow:
    return ScanTraceRow(
        scan=scan,
        timestamp_ms=scan * interval,
        inputs=dict(inputs or {}),
        outputs=dict(outputs),
        internals={},
    )


def exec_result(
    trace: list[ScanTraceRow],
    status: str = "OK",
    *,
    interval: int = 10,
    completed_scans: int | None = None,
    diagnostics: list[Diagnostic] | None = None,
    termination_reason: str | None = None,
) -> BackendExecutionResult:
    return BackendExecutionResult(
        status=status,  # type: ignore[arg-type]
        termination_reason=termination_reason or ("completed" if status == "OK" else status.lower()),
        backend_name="fake",
        backend_version="0.0.0",
        scan_interval_ms=interval,
        completed_scans=len(trace) if completed_scans is None else completed_scans,
        trace=list(trace),
        diagnostics=list(diagnostics or []),
    )


def make_report(
    run_id: str = "run_a",
    outcome: AcceptanceOutcome = AcceptanceOutcome.ACCEPTED,
    *,
    results: list[TestCaseResult] | None = None,
    compilation_passed: bool = True,
    compile_diagnostics: list[Diagnostic] | None = None,
    program_id: str = "candidate",
    scenario_id: str = "lamp_latch",
) -> ScenarioRunReport:
    results = list(results or [])
    passed = sum(1 for r in results if r.verdict == Verdict.PASS)
    failed = sum(1 for r in results if r.verdict == Verdict.FAIL)
    errors = sum(1 for r in results if r.verdict == Verdict.ERROR)
    unsupported = sum(1 for r in results if r.verdict == Verdict.UNSUPPORTED)
    inconclusive = sum(1 for r in results if r.verdict == Verdict.INCONCLUSIVE)
    first_failure = next((r.first_failure for r in results if r.first_failure), None)
    return ScenarioRunReport(
        run_id=run_id,
        created_at="2026-01-01T00:00:00Z",
        scenario_id=scenario_id,
        scenario_name="Lamp Latch",
        scenario_version="1.0",
        scenario_sha256="a" * 64,
        program_id=program_id,
        program_sha256=hashlib.sha256(program_id.encode()).hexdigest(),
        backend_name="ironplc",
        backend_version="0.241.0",
        scan_interval_ms=10,
        seed=42,
        compilation_passed=compilation_passed,
        compile_diagnostics=list(compile_diagnostics or []),
        total_cases=len(results),
        passed_cases=passed,
        failed_cases=failed,
        error_cases=errors,
        unsupported_cases=unsupported,
        inconclusive_cases=inconclusive,
        outcome=outcome,
        termination_reason="completed",
        first_failure=first_failure,
        test_results=results,
    )


def make_failure(test_case_id: str, scan: int, variable: str = "Motor") -> AssertionFailure:
    return AssertionFailure(
        test_case_id=test_case_id,
        scan=scan,
        timestamp_ms=scan * 10,
        variable=variable,
        expected=True,
        actual=False,
        var_type="BOOL",
        tolerance=1e-4,
        message="BOOL mismatch: expected True, got False",
    )


@pytest.fixture()
def lamp_engine(tmp_path: Path):
    scenarios_root = write_lamp_scenario(tmp_path / "scenarios")
    engine = AcceptanceEngine(
        scenarios_dir=scenarios_root, artifacts_dir=tmp_path / "artifacts"
    )
    try:
        yield engine
    finally:
        engine.close()


# =============================================================================
# VirtualClock
# =============================================================================


def test_virtual_clock_progression_timestamps_and_reset():
    clock = VirtualClock(scan_interval_ms=10, total_scans=5)
    assert clock.scan == 0
    assert clock.current_time_ms == 0
    assert clock.duration_ms == 50
    assert clock.timestamp_ms(3) == 30
    assert clock.advance(2) == 20
    assert clock.current_scan == 2
    assert clock.scan_timestamps() == [(0, 0), (1, 10), (2, 20), (3, 30), (4, 40)]
    clock.reset()
    assert clock.current_scan == 0 and clock.current_time_ms == 0


def test_virtual_clock_rejects_invalid_arguments_and_limits():
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=0, total_scans=1)
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=True, total_scans=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=10, total_scans=-1)
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=10, total_scans=10, limits=ExecutionLimits(hard_max_scans=5))
    with pytest.raises(ValueError):
        VirtualClock(
            scan_interval_ms=100,
            total_scans=10,
            limits=ExecutionLimits(hard_max_duration_ms=500),
        )
    clock = VirtualClock(scan_interval_ms=10, total_scans=2)
    with pytest.raises(ValueError):
        clock.advance(3)
    with pytest.raises(ValueError):
        clock.timestamp_ms(-1)
    with pytest.raises(ValueError):
        clock.timestamp_ms(True)  # type: ignore[arg-type]


# =============================================================================
# IOMapper
# =============================================================================


def test_io_mapper_default_values_and_time_literals():
    assert IOMapper.default_value_for_type("BOOL") is False
    assert IOMapper.default_value_for_type("INT") == 0
    assert IOMapper.default_value_for_type("REAL") == 0.0
    assert IOMapper.default_value_for_type("TIME") == 0
    assert IOMapper.default_value_for_type("STRING") == ""
    with pytest.raises(ValueError):
        IOMapper.default_value_for_type("FLOAT")

    assert IOMapper.parse_time_ms(150) == 150
    assert IOMapper.parse_time_ms(12.9) == 12
    assert IOMapper.parse_time_ms("T#50ms") == 50
    assert IOMapper.parse_time_ms("TIME#1s500ms") == 1500
    assert IOMapper.parse_time_ms("t#1.5s") == 1500
    assert IOMapper.parse_time_ms("T#2m") == 120000
    assert IOMapper.parse_time_ms("T#1h30m") == 5400000
    assert IOMapper.parse_time_ms("T#1_000ms") == 1000
    for bad in ["", "50ms", "T#", "T#-5ms", "T#abc", -1, -1.5, float("nan"), True]:
        with pytest.raises(ValueError):
            IOMapper.parse_time_ms(bad)


def test_io_mapper_bool_and_int_are_strictly_isolated():
    assert IOMapper.compare_value(True, False, "BOOL")[0] is False
    assert IOMapper.compare_value(True, 1, "BOOL")[0] is False
    assert IOMapper.compare_value(1, True, "INT")[0] is False
    assert IOMapper.compare_value(True, 1, "INT")[0] is False
    assert IOMapper.compare_value(3, 3, "INT")[0] is True
    assert IOMapper.compare_value(3, 4, "INT")[0] is False
    ok, message = IOMapper.compare_value(True, 1, "INT")
    assert ok is False and "type mismatch" in message


def test_io_mapper_float_tolerance_and_nonfinite_values():
    assert IOMapper.compare_value(1.0, 1.00005, "REAL")[0] is True
    assert IOMapper.compare_value(1.0, 1.001, "REAL")[0] is False
    assert IOMapper.compare_value(1.0, 1.001, "REAL", abs_tol=0.01)[0] is True
    assert IOMapper.compare_value(10, 10.0, "LREAL")[0] is True
    assert IOMapper.compare_value(1.0, True, "REAL")[0] is False
    for bad in (float("nan"), float("inf"), float("-inf")):
        ok, message = IOMapper.compare_value(1.0, bad, "REAL")
        assert ok is False
        assert "Non-finite" in message
    ok_time, _ = IOMapper.compare_value("T#50ms", 50, "TIME")
    assert ok_time is True
    ok_time2, message2 = IOMapper.compare_value("T#50ms", 60, "TIME")
    assert ok_time2 is False and "TIME mismatch" in message2


def test_io_mapper_expand_inputs_is_sticky_and_copies_snapshots():
    inputs = {
        "A": IOVarSpec(name="A", var_type="BOOL"),
        "N": IOVarSpec(name="N", var_type="INT", initial=7),
    }
    stimulus = [
        StimulusEvent(scan=1, set_values={"A": True}),
        StimulusEvent(scan=3, set_values={"A": False, "N": 9}),
    ]
    timeline = IOMapper.expand_inputs_timeline(5, inputs, stimulus)
    assert [row["A"] for row in timeline] == [False, True, True, False, False]
    assert [row["N"] for row in timeline] == [7, 7, 7, 9, 9]
    assert timeline[1] is not timeline[2]
    with pytest.raises(ValueError):
        IOMapper.expand_inputs_timeline(-1, inputs, stimulus)
    late = IOMapper.expand_inputs_timeline(
        2, inputs, [StimulusEvent(scan=5, set_values={"A": True})]
    )
    assert [row["A"] for row in late] == [False, False]
    with pytest.raises(ValueError):
        IOMapper.expand_inputs_timeline(
            2, inputs, [StimulusEvent(scan=-1, set_values={"A": True})]
        )


def test_io_mapper_steps_to_stimulus_filters_and_sorts():
    from plc_fat_gym.scenarios import TestStepSpec

    steps = [
        TestStepSpec(scan=3, set={"A": True}),
        TestStepSpec(scan=1, expect={"B": True}),
        TestStepSpec(scan=1, set={"A": False}),
    ]
    events = IOMapper.steps_to_stimulus(steps)
    assert [(event.scan, event.set_values) for event in events] == [
        (1, {"A": False}),
        (3, {"A": True}),
    ]


# =============================================================================
# Scenario validation & loading
# =============================================================================


def test_scenario_validator_rejects_simulation_only_false():
    data = scenario_data()
    data["environment"]["simulation_only"] = False
    with pytest.raises(ScenarioValidationError) as excinfo:
        ScenarioValidator.validate_scenario(data)
    assert "simulation_only" in str(excinfo.value)


def test_scenario_validator_rejects_unknown_fields():
    data = scenario_data()
    data["unexpected_top_level"] = 1
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_scenario(data)
    data2 = scenario_data()
    data2["inputs"]["Start"]["bogus"] = True
    with pytest.raises(ScenarioValidationError):
        ScenarioValidator.validate_scenario(data2)


def test_safe_load_yaml_rejects_duplicate_keys_and_syntax_errors():
    with pytest.raises(ScenarioValidationError) as excinfo:
        safe_load_yaml_no_duplicates("a: 1\na: 2\n")
    assert "duplicate key" in str(excinfo.value)
    with pytest.raises(ScenarioValidationError):
        safe_load_yaml_no_duplicates("a: [1, 2\n")


def test_scenario_validator_rejects_out_of_order_and_out_of_range_scans():
    steps = [
        {"scan": 5, "set": {"Start": True}},
        {"scan": 3, "set": {"Start": False}},
    ]
    with pytest.raises(ScenarioValidationError) as excinfo:
        ScenarioValidator.validate_tests(make_tests_data(steps), make_spec())
    assert "strictly increasing" in str(excinfo.value)

    steps2 = [{"scan": 100, "expect": {"Motor": False}}]
    with pytest.raises(ScenarioValidationError) as excinfo2:
        ScenarioValidator.validate_tests(make_tests_data(steps2), make_spec())
    assert "effective_max_scans" in str(excinfo2.value)


def test_scenario_validator_rejects_unknown_io_and_requirement_references():
    bad_set = [{"scan": 0, "set": {"Ghost": True}}]
    with pytest.raises(ScenarioValidationError) as exc1:
        ScenarioValidator.validate_tests(make_tests_data(bad_set), make_spec())
    assert "unknown input" in str(exc1.value)

    bad_expect = [{"scan": 0, "expect": {"Ghost": True}}]
    with pytest.raises(ScenarioValidationError) as exc2:
        ScenarioValidator.validate_tests(make_tests_data(bad_expect), make_spec())
    assert "unknown output" in str(exc2.value)

    data = make_tests_data([{"scan": 0, "expect": {"Motor": False}}])
    data["test_cases"][0]["requirement_ids"] = ["R999"]
    with pytest.raises(ScenarioValidationError) as exc3:
        ScenarioValidator.validate_tests(data, make_spec())
    assert "unknown requirement id" in str(exc3.value)


def test_scenario_validator_rejects_unsafe_defect_file_names():
    assert is_safe_filename("missing_latch.st") is True
    for bad in ["../escape.st", "sub/dir.st", "..\\escape.st", "C:/x.st", "CON.st", ".."]:
        assert is_safe_filename(bad) is False
        data = {
            "schema_version": "1.0",
            "defects": [{"id": "bad_one", "file": bad, "name": "bad"}],
        }
        with pytest.raises(ScenarioValidationError):
            ScenarioValidator.validate_defects_manifest(data)


def test_scenario_loader_rejects_path_traversal_scenario_ids(tmp_path: Path):
    scenarios_root = write_lamp_scenario(tmp_path / "scenarios")
    loader = ScenarioLoader(scenarios_root)
    for bad in ["../lamp_latch", "lamp_latch/..", "a/b", "..", "", "C:\\windows", "lamp latch"]:
        with pytest.raises(ScenarioValidationError):
            loader.load_scenario(bad)
    bundle = loader.load_scenario("lamp_latch")
    assert bundle.spec.id == "lamp_latch"


def test_scenario_loader_rejects_missing_tests_yaml(tmp_path: Path):
    scenario_dir = tmp_path / "scenarios" / "lamp_latch"
    scenario_dir.mkdir(parents=True)
    (scenario_dir / "scenario.yaml").write_text(LAMP_SCENARIO_YAML, encoding="utf-8")
    loader = ScenarioLoader(tmp_path / "scenarios")
    with pytest.raises(ScenarioValidationError) as excinfo:
        loader.load_scenario("lamp_latch")
    assert "tests.yaml" in str(excinfo.value)


def test_scenario_loader_loads_bundle_and_sha_is_line_ending_stable(tmp_path: Path):
    scenarios_root = write_lamp_scenario(tmp_path / "scenarios")
    loader = ScenarioLoader(scenarios_root)
    summaries = loader.list_scenarios()
    assert [summary.id for summary in summaries] == ["lamp_latch"]
    summary = summaries[0]
    assert summary.test_case_count == 2
    assert summary.defect_sample_count == 4
    assert summary.scan_interval_ms == 10
    assert len(summary.scenario_sha256) == 64

    bundle = loader.load_scenario("lamp_latch")
    assert bundle.reference_source == LAMP_REFERENCE_ST
    assert set(bundle.defective_sources) == {
        "ignores_stop",
        "never_latches",
        "syntax_broken",
        "refactor_equivalent",
    }
    assert bundle.scenario_sha256 == summary.scenario_sha256

    (tmp_path / "scenarios" / "lamp_latch" / "scenario.yaml").write_text(
        LAMP_SCENARIO_YAML.replace("\n", "\r\n"), encoding="utf-8", newline=""
    )
    bundle_crlf = loader.load_scenario("lamp_latch")
    assert bundle_crlf.scenario_sha256 == bundle.scenario_sha256


# =============================================================================
# RunSession sandbox & path safety
# =============================================================================


def test_run_session_rejects_path_traversal_and_absolute_paths():
    with RunSession() as session:
        for bad in [
            "../escape.txt",
            "..\\escape.txt",
            "/abs.txt",
            "C:/Windows/evil.txt",
            "sub/dir.txt",
            "sub\\dir.txt",
            "",
        ]:
            with pytest.raises(SandboxViolationError):
                session.write_isolated_file(bad, "x")
        written = session.write_isolated_file("ok.txt", "hello")
        assert written.is_file()
        assert written.parent == session.root
        assert written.read_text(encoding="utf-8") == "hello"


def test_run_session_rejects_reserved_names_and_control_characters():
    with RunSession() as session:
        for bad in ["CON", "NUL", "con.txt", "com1", "LPT1.st", "a\x00b", "a\x01b", ""]:
            with pytest.raises(SandboxViolationError):
                session.write_isolated_file(bad, "x")
    for bad_id in ["CON", "nul", "../x", "a/b", "a b", "", ".."]:
        with pytest.raises(SandboxViolationError):
            validate_safe_identifier(bad_id)
    assert validate_safe_identifier("safe_id-1.0") == "safe_id-1.0"
    assert validate_safe_filename("safe_file.st") == "safe_file.st"


def test_resolve_within_root_rejects_escapes(tmp_path: Path):
    root = tmp_path / "root"
    root.mkdir()
    for bad in [
        "../outside.txt",
        "a/../../outside.txt",
        "..\\outside.txt",
        str(tmp_path / "outside.txt"),
        "C:\\Windows\\win.ini",
        ".",
        "..",
        "",
        "a\x00b.txt",
    ]:
        with pytest.raises(SandboxViolationError):
            resolve_within_root(root, bad)
    resolved = resolve_within_root(root, "sub/inside.txt")
    assert resolved == (root.resolve() / "sub" / "inside.txt")
    assert resolved.is_relative_to(root.resolve())


def test_validate_source_size_and_session_cleanup():
    small_limits = ExecutionLimits(max_source_bytes=1024)
    validate_source_size("a" * 1024, small_limits)
    with pytest.raises(SandboxViolationError):
        validate_source_size("a" * 1025, small_limits)
    with pytest.raises(SandboxViolationError):
        validate_source_size("a\x00b", small_limits)
    with pytest.raises(SandboxViolationError):
        validate_source_size("x" * (256 * 1024 + 1), ExecutionLimits())

    session = RunSession()
    root = session.root
    assert root.is_dir()
    session.write_isolated_file("data.bin", b"payload")
    assert (root / "data.bin").is_file()
    session.close()
    assert session.closed is True
    assert not root.exists()
    session.close()  # idempotent
    with pytest.raises(SandboxViolationError):
        session.write_isolated_file("after.txt", "x")


# =============================================================================
# Trace recorder / replay / diff
# =============================================================================


def test_trace_recorder_write_read_and_hash_verification(tmp_path: Path):
    recorder = TraceRecorder(max_trace_bytes=1_000_000)
    rows = [
        trace_row(0, {"Motor": False}),
        trace_row(1, {"Motor": True}),
    ]
    path = tmp_path / "trace.jsonl"
    sha, byte_count = recorder.write_jsonl(path, rows, test_case_id="tc01_latch")
    assert byte_count == path.stat().st_size
    assert hashlib.sha256(path.read_bytes()).hexdigest() == sha
    assert TraceReplay.verify_hash(path, sha) is True
    assert TraceReplay.verify_hash(path, "0" * 64) is False

    loaded = TraceReplay.load_trace(path, test_case_id="tc01_latch")
    assert [row.scan for row in loaded] == [0, 1]
    assert [row.outputs["Motor"] for row in loaded] == [False, True]
    assert TraceReplay.load_trace(path, test_case_id="other_case") == []
    raw_line = path.read_text(encoding="utf-8").splitlines()[0]
    assert '"test_case_id":"tc01_latch"' in raw_line


def test_trace_recorder_enforces_byte_limit_and_removes_partial_file(tmp_path: Path):
    rows = [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": True})]
    first_line = TraceRecorder.serialize_row(rows[0], "tc01_latch") + "\n"
    max_bytes = len(first_line.encode("utf-8")) + 1
    recorder = TraceRecorder(max_trace_bytes=max_bytes)
    path = tmp_path / "too_big.jsonl"
    with pytest.raises(TraceLimitExceededError):
        recorder.write_jsonl(path, rows, test_case_id="tc01_latch")
    assert not path.exists()
    with pytest.raises(ValueError):
        TraceRecorder(max_trace_bytes=0)


def test_trace_replay_slice_semantics_and_validation():
    rows = [trace_row(scan, {"Motor": scan % 2 == 1}) for scan in range(5)]
    assert [row.scan for row in TraceReplay.slice_trace(rows, 1, 3)] == [1, 2]
    assert [row.scan for row in TraceReplay.slice_trace(rows, 2)] == [2, 3, 4]
    assert TraceReplay.slice_trace(rows, 3, 3) == []
    assert TraceReplay.slice_trace(rows, 4, 2) == []
    with pytest.raises(ValueError):
        TraceReplay.slice_trace(rows, -1)
    with pytest.raises(ValueError):
        TraceReplay.slice_trace(rows, 0, True)  # type: ignore[arg-type]


def test_trace_diff_locates_first_divergence_and_length_mismatch():
    trace_a = [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": True}), trace_row(2, {"Motor": True})]
    trace_b = [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": True}), trace_row(2, {"Motor": False})]
    identical = diff_traces(trace_a, trace_a)
    assert isinstance(identical, TraceDiffResult)
    assert identical.identical is True
    assert identical.first_divergence is None
    assert identical.total_scans_a == 3 and identical.total_scans_b == 3

    diff = diff_traces(trace_a, trace_b)
    assert diff.identical is False
    assert diff.first_divergence is not None
    assert diff.first_divergence.scan == 2
    assert diff.first_divergence.section == "outputs"
    assert diff.first_divergence.variable == "Motor"
    assert diff.first_divergence.value_a is True
    assert diff.first_divergence.value_b is False

    length_diff = diff_traces(trace_a, trace_a[:2])
    assert length_diff.identical is False
    assert length_diff.first_divergence is not None
    assert length_diff.first_divergence.section == "length"
    assert length_diff.first_divergence.scan == 2
    assert any(item.section == "length" for item in length_diff.differences)


# =============================================================================
# AssertionEngine
# =============================================================================


def test_assertion_engine_pass_and_first_failure_none():
    spec = make_spec()
    test_case = make_test_case(
        [
            {"scan": 0, "set": {"Start": False, "Stop": False}, "expect": {"Motor": False}},
            {"scan": 1, "set": {"Start": True}, "expect": {"Motor": True}},
        ]
    )
    rows = [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": True})]
    result = AssertionEngine.evaluate_case(
        spec, test_case, exec_result(rows), trace_path="traces/tc01.jsonl", trace_sha256="abc123"
    )
    assert result.verdict == Verdict.PASS
    assert result.failures == []
    assert result.first_failure is None
    assert result.test_case_id == "tc01_latch"
    assert result.name == "case"
    assert result.name_en == "case_en"
    assert result.category == "normal"
    assert result.requirement_ids == ["R001"]
    assert result.completed_scans == 2
    assert result.trace_path == "traces/tc01.jsonl"
    assert result.trace_sha256 == "abc123"
    assert result.diagnostics == []


def test_assertion_engine_failure_records_all_and_first_failure():
    spec = make_spec()
    test_case = make_test_case(
        [
            {"scan": 0, "expect": {"Motor": False}},
            {"scan": 1, "expect": {"Motor": True}},
            {"scan": 2, "expect": {"Motor": False}},
        ]
    )
    rows = [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": False}), trace_row(2, {"Motor": True})]
    result = AssertionEngine.evaluate_case(spec, test_case, exec_result(rows))
    assert result.verdict == Verdict.FAIL
    assert len(result.failures) == 2
    first = result.first_failure
    assert first is not None and first == result.failures[0]
    assert first.test_case_id == "tc01_latch"
    assert first.scan == 1
    assert first.timestamp_ms == 10
    assert first.variable == "Motor"
    assert first.expected is True and first.actual is False
    assert first.var_type == "BOOL"
    assert "BOOL mismatch" in first.message
    assert result.failures[1].scan == 2
    assert result.failures[1].expected is False and result.failures[1].actual is True


def test_assertion_engine_missing_trace_row_is_error_not_pass():
    spec = make_spec()
    test_case = make_test_case(
        [
            {"scan": 0, "expect": {"Motor": False}},
            {"scan": 5, "expect": {"Motor": True}},
        ]
    )
    rows = [trace_row(0, {"Motor": False})]
    result = AssertionEngine.evaluate_case(spec, test_case, exec_result(rows))
    assert result.verdict == Verdict.ERROR
    assert len(result.failures) == 1
    failure = result.failures[0]
    assert failure.scan == 5
    assert failure.variable == "*"
    assert failure.var_type == "TRACE"
    assert failure.timestamp_ms == 50
    assert "missing trace row" in failure.message
    assert result.first_failure == failure


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), float("-inf")])
def test_assertion_engine_nonfinite_float_output_is_error(bad_value: float):
    spec = float_spec()
    suite = ScenarioValidator.validate_tests(
        make_tests_data([{"scan": 0, "expect": {"Level": 1.0}}], scenario_id=spec.id), spec
    )
    rows = [trace_row(0, {"Level": bad_value})]
    result = AssertionEngine.evaluate_case(spec, suite.test_cases[0], exec_result(rows))
    assert result.verdict == Verdict.ERROR
    assert result.first_failure is not None
    assert result.first_failure.variable == "Level"
    assert result.first_failure.var_type == "REAL"
    assert "Non-finite" in result.first_failure.message


def test_assertion_engine_unsupported_status():
    spec = make_spec()
    test_case = make_test_case([{"scan": 0, "expect": {"Motor": False}}])
    result = AssertionEngine.evaluate_case(
        spec, test_case, exec_result([], status="UNSUPPORTED", termination_reason="too_many_scans")
    )
    assert result.verdict == Verdict.UNSUPPORTED
    assert result.failures == []
    assert result.termination_reason == "too_many_scans"
    assert result.completed_scans == 0


def test_assertion_engine_timeout_and_runtime_error_are_error():
    spec = make_spec()
    test_case = make_test_case([{"scan": 0, "expect": {"Motor": False}}])
    for status in ("TIMEOUT", "RUNTIME_ERROR"):
        result = AssertionEngine.evaluate_case(spec, test_case, exec_result([], status=status))
        assert result.verdict == Verdict.ERROR
        assert result.failures == []


def test_assertion_engine_compile_error_status_is_fail_with_diagnostics():
    spec = make_spec()
    test_case = make_test_case([{"scan": 0, "expect": {"Motor": False}}])
    diag = Diagnostic(severity="error", message="Syntax error near ';'", code="P0002", line=5, column=10)
    result = AssertionEngine.evaluate_case(
        spec,
        test_case,
        exec_result([], status="COMPILE_ERROR", diagnostics=[diag], termination_reason="compile_failed"),
    )
    assert result.verdict == Verdict.FAIL
    assert result.diagnostics == [diag]
    assert result.failures == []
    assert result.first_failure is None


def test_assertion_engine_without_expect_steps_is_inconclusive():
    spec = make_spec()
    test_case = make_test_case([{"scan": 0, "set": {"Start": True}}])
    rows = [trace_row(0, {"Motor": True})]
    result = AssertionEngine.evaluate_case(spec, test_case, exec_result(rows))
    assert result.verdict == Verdict.INCONCLUSIVE
    assert result.failures == []
    assert result.first_failure is None
    assert AssertionEngine.aggregate_outcome(True, [result]) == AcceptanceOutcome.INCONCLUSIVE


def test_assertion_engine_tolerance_precedence_and_recording():
    spec = float_spec()
    steps = [
        {"scan": 0, "expect": {"Level": 1.0}, "tolerance": 0.001},
        {"scan": 1, "expect": {"Level": 1.0}, "tolerance": {"Ratio": 0.001}},
        {"scan": 2, "expect": {"Ratio": 1.0}, "tolerance": {"Ratio": 0.001}},
        {"scan": 3, "expect": {"Ratio": 1.0}},
    ]
    suite = ScenarioValidator.validate_tests(
        make_tests_data(steps, scenario_id=spec.id), spec
    )
    rows = [
        trace_row(0, {"Level": 1.005}),  # scalar step tolerance 0.001 -> fail
        trace_row(1, {"Level": 1.03}),   # falls back to output tolerance 0.05 -> pass
        trace_row(2, {"Ratio": 1.00005}),  # dict step tolerance 0.001 -> pass
        trace_row(3, {"Ratio": 1.001}),  # default 1e-4 -> fail
    ]
    result = AssertionEngine.evaluate_case(spec, suite.test_cases[0], exec_result(rows))
    assert result.verdict == Verdict.FAIL
    assert len(result.failures) == 2
    fail_scalar = result.failures[0]
    assert fail_scalar.scan == 0
    assert fail_scalar.tolerance == 0.001
    fail_default = result.failures[1]
    assert fail_default.scan == 3
    assert fail_default.tolerance == pytest.approx(1e-4)


def test_assertion_engine_aggregate_outcome_priority_and_compile_pass_not_acceptance():
    assert AssertionEngine.aggregate_outcome(False, []) == AcceptanceOutcome.REJECTED
    assert AssertionEngine.aggregate_outcome(True, []) == AcceptanceOutcome.INCONCLUSIVE

    pass_case = TestCaseResult(test_case_id="a", verdict=Verdict.PASS)
    fail_case = TestCaseResult(test_case_id="b", verdict=Verdict.FAIL)
    error_case = TestCaseResult(test_case_id="c", verdict=Verdict.ERROR)
    unsupported_case = TestCaseResult(test_case_id="d", verdict=Verdict.UNSUPPORTED)
    inconclusive_case = TestCaseResult(test_case_id="e", verdict=Verdict.INCONCLUSIVE)

    assert AssertionEngine.aggregate_outcome(True, [pass_case]) == AcceptanceOutcome.ACCEPTED
    assert AssertionEngine.aggregate_outcome(True, [pass_case, fail_case]) == AcceptanceOutcome.REJECTED
    assert AssertionEngine.aggregate_outcome(True, [fail_case, error_case]) == AcceptanceOutcome.REJECTED
    assert AssertionEngine.aggregate_outcome(True, [error_case, inconclusive_case]) == AcceptanceOutcome.ERROR
    assert AssertionEngine.aggregate_outcome(True, [pass_case, inconclusive_case]) == AcceptanceOutcome.INCONCLUSIVE
    assert AssertionEngine.aggregate_outcome(True, [pass_case, unsupported_case, fail_case]) == AcceptanceOutcome.UNSUPPORTED
    assert AssertionEngine.aggregate_outcome(False, [pass_case]) == AcceptanceOutcome.REJECTED


# =============================================================================
# RegressionEngine
# =============================================================================


def test_regression_engine_classifies_transitions_and_trace_divergence():
    failure = make_failure("tc1", 2)
    results_a = [
        TestCaseResult(test_case_id="tc1", verdict=Verdict.PASS),
        TestCaseResult(test_case_id="tc2", verdict=Verdict.FAIL, failures=[failure], first_failure=failure),
        TestCaseResult(test_case_id="tc3", verdict=Verdict.PASS),
        TestCaseResult(test_case_id="tc4", verdict=Verdict.FAIL),
        TestCaseResult(test_case_id="tc5", verdict=Verdict.PASS),
        TestCaseResult(test_case_id="tc6", verdict=Verdict.FAIL),
        TestCaseResult(test_case_id="tc_only_a", verdict=Verdict.PASS),
    ]
    results_b = [
        TestCaseResult(test_case_id="tc1", verdict=Verdict.FAIL),
        TestCaseResult(test_case_id="tc2", verdict=Verdict.PASS),
        TestCaseResult(test_case_id="tc3", verdict=Verdict.PASS),
        TestCaseResult(test_case_id="tc4", verdict=Verdict.FAIL),
        TestCaseResult(test_case_id="tc5", verdict=Verdict.ERROR),
        TestCaseResult(test_case_id="tc6", verdict=Verdict.ERROR),
        TestCaseResult(test_case_id="tc_only_b", verdict=Verdict.PASS),
    ]
    report_a = make_report("run_a", AcceptanceOutcome.REJECTED, results=results_a)
    report_b = make_report("run_b", AcceptanceOutcome.ERROR, results=results_b, program_id="candidate2")

    traces_a = {"tc1": [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": True})]}
    traces_b = {"tc1": [trace_row(0, {"Motor": False}), trace_row(1, {"Motor": False})]}
    report = RegressionEngine.compare(report_a, report_b, traces_a=traces_a, traces_b=traces_b)

    assert isinstance(report, RegressionReport)
    assert report.run_id_a == "run_a" and report.run_id_b == "run_b"
    assert report.outcome_a == AcceptanceOutcome.REJECTED
    assert report.outcome_b == AcceptanceOutcome.ERROR
    assert report.program_sha256_a == report_a.program_sha256
    assert report.program_sha256_b == report_b.program_sha256
    assert report.passed_delta == 3 - 4
    assert report.regressions == ["tc1", "tc5"]
    assert report.fixes == ["tc2"]

    by_id = {cmp.test_case_id: cmp for cmp in report.case_comparisons}
    assert by_id["tc1"].status == "regressed"
    assert by_id["tc1"].verdict_a == Verdict.PASS and by_id["tc1"].verdict_b == Verdict.FAIL
    assert by_id["tc1"].trace_diff is not None
    assert by_id["tc1"].trace_diff.identical is False
    assert by_id["tc1"].trace_diff.first_divergence is not None
    assert by_id["tc1"].trace_diff.first_divergence.scan == 1
    assert by_id["tc2"].status == "fixed"
    assert by_id["tc3"].status == "unchanged_pass"
    assert by_id["tc4"].status == "unchanged_fail"
    assert by_id["tc5"].status == "regressed"
    assert by_id["tc6"].status == "changed"
    assert by_id["tc_only_a"].status == "only_in_a"
    assert by_id["tc_only_a"].verdict_b is None
    assert by_id["tc_only_b"].status == "only_in_b"
    assert by_id["tc_only_b"].verdict_a is None


def test_regression_engine_without_traces_marks_no_diff():
    report_a = make_report("ra", AcceptanceOutcome.ACCEPTED, results=[TestCaseResult(test_case_id="tc1", verdict=Verdict.PASS)])
    report_b = make_report("rb", AcceptanceOutcome.ACCEPTED, results=[TestCaseResult(test_case_id="tc1", verdict=Verdict.PASS)])
    report = RegressionEngine.compare(report_a, report_b)
    assert report.regressions == [] and report.fixes == []
    comparison = report.case_comparisons[0]
    assert isinstance(comparison, CaseComparison)
    assert comparison.status == "unchanged_pass"
    assert comparison.trace_diff is None


# =============================================================================
# TestQualityEngine (strict denominator)
# =============================================================================


class FakeAcceptanceEngine:
    def __init__(self, bundle: ScenarioBundle, reports: dict[str, ScenarioRunReport]):
        self.bundle = bundle
        self.reports = reports
        self.calls: list[dict[str, Any]] = []

    def get_scenario(self, scenario_id: str) -> ScenarioBundle:
        if scenario_id != self.bundle.spec.id:
            raise KeyError(scenario_id)
        return self.bundle

    def run_scenario(
        self,
        scenario_id: str,
        source_code: str,
        program_id: str = "candidate",
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
        test_case_ids: list[str] | None = None,
        save_artifacts: bool = True,
    ) -> ScenarioRunReport:
        self.calls.append(
            {
                "scenario_id": scenario_id,
                "program_id": program_id,
                "backend": backend,
                "scan_interval_ms": scan_interval_ms,
                "seed": seed,
                "save_artifacts": save_artifacts,
                "source_code": source_code,
            }
        )
        return self.reports[program_id]


def quality_bundle(defect_specs: list[tuple[str, str]]) -> ScenarioBundle:
    defects = [
        DefectSampleSpec(id=defect_id, file=f"{defect_id}.st", name=f"sample {defect_id}", category=category)
        for defect_id, category in defect_specs
    ]
    return ScenarioBundle(
        spec=make_spec(),
        tests=ScenarioTestSuite(
            schema_version="1.0",
            scenario_id="lamp_latch",
            test_cases=[make_test_case([{"scan": 0, "expect": {"Motor": False}}])],
        ),
        scenario_dir="memory",
        scenario_sha256="c" * 64,
        reference_source="reference source",
        defects_manifest=DefectsManifest(schema_version="1.0", defects=defects),
        defective_sources={
            defect_id: f"source for {defect_id}" for defect_id, _ in defect_specs
        },
    )


def test_test_quality_engine_strict_denominator():
    defect_specs = [
        ("detect_one", "valid_non_equivalent"),
        ("detect_two", "valid_non_equivalent"),
        ("missed_one", "valid_non_equivalent"),
        ("compile_one", "compile_error"),
        ("equiv_one", "equivalent_mutant"),
        ("inconcl_one", "inconclusive"),
    ]
    bundle = quality_bundle(defect_specs)

    fail_failure = make_failure("tc01_latch", 1)
    detect_result = TestCaseResult(
        test_case_id="tc01_latch",
        verdict=Verdict.FAIL,
        failures=[fail_failure],
        first_failure=fail_failure,
    )
    reports = {
        "reference": make_report(
            "ref",
            AcceptanceOutcome.ACCEPTED,
            results=[TestCaseResult(test_case_id="tc01_latch", verdict=Verdict.PASS)],
            program_id="reference",
        ),
        "detect_one": make_report("d1", AcceptanceOutcome.REJECTED, results=[detect_result], program_id="detect_one"),
        "detect_two": make_report("d2", AcceptanceOutcome.REJECTED, results=[detect_result], program_id="detect_two"),
        "missed_one": make_report(
            "d3",
            AcceptanceOutcome.ACCEPTED,
            results=[TestCaseResult(test_case_id="tc01_latch", verdict=Verdict.PASS)],
            program_id="missed_one",
        ),
        "compile_one": make_report(
            "d4",
            AcceptanceOutcome.REJECTED,
            compilation_passed=False,
            compile_diagnostics=[Diagnostic(message="syntax error", code="P0002", line=4)],
            program_id="compile_one",
        ),
        "equiv_one": make_report(
            "d5",
            AcceptanceOutcome.ACCEPTED,
            results=[TestCaseResult(test_case_id="tc01_latch", verdict=Verdict.PASS)],
            program_id="equiv_one",
        ),
        "inconcl_one": make_report(
            "d6",
            AcceptanceOutcome.INCONCLUSIVE,
            results=[TestCaseResult(test_case_id="tc01_latch", verdict=Verdict.INCONCLUSIVE)],
            program_id="inconcl_one",
        ),
    }
    fake = FakeAcceptanceEngine(bundle, reports)
    report = TestQualityEngine().evaluate(fake, "lamp_latch", backend="ironplc", seed=7)

    assert isinstance(report, TestQualityReport)
    assert report.scenario_id == "lamp_latch"
    assert report.backend_name == "ironplc"
    assert report.backend_version == "0.241.0"
    assert report.reference_passed is True
    assert report.reference_outcome == AcceptanceOutcome.ACCEPTED
    assert report.total_samples == 6
    assert report.valid_non_equivalent_count == 3
    assert report.detected_count == 2
    assert report.missed_count == 1
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 1
    assert report.inconclusive_count == 1
    # STRICT denominator: 2/3, never 3/6 or 2/6
    assert report.detection_rate == pytest.approx(2 / 3)
    assert report.detection_rate_pct == 66.67
    assert report.detection_rate != pytest.approx(0.5)
    assert report.missed_sample_ids == ["missed_one"]

    by_id = {item.sample_id: item for item in report.items}
    assert by_id["detect_one"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert by_id["detect_one"].detected is True
    assert by_id["detect_one"].failing_test_cases == ["tc01_latch"]
    assert by_id["detect_one"].first_failure is not None
    assert by_id["detect_two"].detected is True
    assert by_id["missed_one"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert by_id["missed_one"].detected is False
    assert by_id["compile_one"].declared_category == DefectCategory.COMPILE_ERROR
    assert by_id["compile_one"].observed_category == DefectCategory.COMPILE_ERROR
    assert by_id["compile_one"].detected is False
    assert by_id["compile_one"].diagnostics and by_id["compile_one"].diagnostics[0].code == "P0002"
    assert by_id["equiv_one"].observed_category == DefectCategory.EQUIVALENT_MUTANT
    assert by_id["equiv_one"].detected is False
    assert by_id["inconcl_one"].observed_category == DefectCategory.INCONCLUSIVE
    assert by_id["inconcl_one"].detected is False
    assert by_id["detect_one"].source_sha256 == compute_sha256("source for detect_one")
    assert isinstance(by_id["detect_one"], DefectEvaluationItem)

    # all sample runs requested save_artifacts=False, seed passed through
    assert len(fake.calls) == 7
    assert all(call["save_artifacts"] is False for call in fake.calls)
    assert all(call["seed"] == 7 for call in fake.calls)
    assert fake.calls[0]["program_id"] == "reference"


def test_test_quality_engine_zero_valid_samples_returns_none_rate():
    defect_specs = [
        ("compile_zero", "compile_error"),
        ("equiv_zero", "equivalent_mutant"),
        ("inconcl_zero", "valid_non_equivalent"),
    ]
    bundle = quality_bundle(defect_specs)
    reports = {
        "reference": make_report("ref", AcceptanceOutcome.ACCEPTED, program_id="reference"),
        "compile_zero": make_report(
            "z1",
            AcceptanceOutcome.REJECTED,
            compilation_passed=False,
            compile_diagnostics=[Diagnostic(message="bad syntax")],
            program_id="compile_zero",
        ),
        "equiv_zero": make_report("z2", AcceptanceOutcome.ACCEPTED, program_id="equiv_zero"),
        "inconcl_zero": make_report("z3", AcceptanceOutcome.INCONCLUSIVE, program_id="inconcl_zero"),
    }
    fake = FakeAcceptanceEngine(bundle, reports)
    report = TestQualityEngine().evaluate(fake, "lamp_latch")
    assert report.total_samples == 3
    assert report.valid_non_equivalent_count == 0
    assert report.detected_count == 0
    assert report.missed_count == 0
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 1
    assert report.inconclusive_count == 1
    assert report.detection_rate is None
    assert report.detection_rate_pct is None
    assert report.missed_sample_ids == []


# =============================================================================
# Public exports
# =============================================================================


def test_public_exports_include_engine_and_verification_models():
    assert plc_fat_gym.__version__ == "0.1.1"
    for name in [
        "AcceptanceEngine",
        "SuiteRunItem",
        "SuiteRunReport",
        "ScenarioRunReport",
        "TestCaseResult",
        "AssertionFailure",
        "Verdict",
        "AcceptanceOutcome",
        "RegressionEngine",
        "RegressionReport",
        "TestQualityEngine",
        "TestQualityReport",
        "DefectCategory",
        "get_backend",
        "list_backends",
    ]:
        assert hasattr(plc_fat_gym, name), name
    assert plc_fat_gym.AcceptanceEngine is AcceptanceEngine
    assert SuiteRunItem(scenario_id="lamp_latch", source_code="x").program_id == "candidate"
    suite_report = SuiteRunReport(
        suite_id="s1", backend_name="ironplc", total_scenarios=0,
        accepted_scenarios=0, rejected_scenarios=0, results=[],
    )
    assert suite_report.results == []


# =============================================================================
# Real IronPLC backend integration through AcceptanceEngine (tmp_path scenarios)
# =============================================================================


def test_acceptance_engine_real_backend_reference_accepted_with_artifacts(lamp_engine: AcceptanceEngine):
    report = lamp_engine.run_scenario(
        "lamp_latch", LAMP_REFERENCE_ST, program_id="reference"
    )
    assert report.compilation_passed is True
    assert report.outcome == AcceptanceOutcome.ACCEPTED
    assert report.total_cases == 2
    assert report.passed_cases == 2
    assert report.failed_cases == 0
    assert report.error_cases == 0
    assert report.unsupported_cases == 0
    assert report.inconclusive_cases == 0
    assert report.scenario_id == "lamp_latch"
    assert report.scenario_name == "灯锁存控制"
    assert report.scenario_version == "1.0"
    assert len(report.scenario_sha256) == 64
    assert report.program_id == "reference"
    assert report.program_sha256 == compute_sha256(LAMP_REFERENCE_ST)
    assert report.backend_name == "ironplc"
    assert report.backend_version and report.backend_version != "unavailable"
    assert report.scan_interval_ms == 10
    assert report.seed == 42
    assert report.created_at.endswith("Z")
    assert report.termination_reason == "completed"
    assert report.first_failure is None
    assert report.compile_diagnostics == []

    assert report.artifact_dir is not None and Path(report.artifact_dir).is_dir()
    assert report.result_json_path is not None and Path(report.result_json_path).is_file()
    assert report.trace_path is not None and Path(report.trace_path).is_file()

    assert [r.test_case_id for r in report.test_results] == ["tc01_latch", "tc02_initial_idle"]
    for result in report.test_results:
        assert result.verdict == Verdict.PASS
        assert result.trace_path is not None and Path(result.trace_path).is_file()
        assert result.trace_sha256 is not None
        assert TraceReplay.verify_hash(Path(result.trace_path), result.trace_sha256) is True

    reloaded = lamp_engine.get_test_results(report.run_id)
    assert reloaded == report

    tc01_rows = lamp_engine.get_trace(report.run_id, test_case_id="tc01_latch")
    assert [row["scan"] for row in tc01_rows] == [0, 1, 2, 3]
    assert [row["outputs"]["Motor"] for row in tc01_rows] == [False, True, True, False]
    assert [row["timestamp_ms"] for row in tc01_rows] == [0, 10, 20, 30]
    sliced = lamp_engine.get_trace(report.run_id, test_case_id="tc01_latch", start_scan=1, end_scan=3)
    assert [row["scan"] for row in sliced] == [1, 2]
    all_rows = lamp_engine.get_trace(report.run_id)
    assert len(all_rows) == 5  # 4 scans tc01 + 1 scan tc02
    assert len(lamp_engine.get_trace(report.run_id, test_case_id="tc02_initial_idle")) == 1


def test_acceptance_engine_real_backend_defect_rejected(lamp_engine: AcceptanceEngine):
    report = lamp_engine.run_scenario(
        "lamp_latch", LAMP_DEFECT_ST, program_id="ignores_stop"
    )
    assert report.compilation_passed is True
    assert report.outcome == AcceptanceOutcome.REJECTED
    assert report.total_cases == 2
    assert report.passed_cases == 1
    assert report.failed_cases == 1
    assert report.termination_reason == "assertion_failed"
    assert report.first_failure is not None
    first = report.first_failure
    assert first.test_case_id == "tc01_latch"
    assert first.scan == 3
    assert first.variable == "Motor"
    assert first.expected is False and first.actual is True
    verdicts = {r.test_case_id: r.verdict for r in report.test_results}
    assert verdicts == {"tc01_latch": Verdict.FAIL, "tc02_initial_idle": Verdict.PASS}


def test_acceptance_engine_real_backend_compile_error_rejected(lamp_engine: AcceptanceEngine):
    report = lamp_engine.run_scenario(
        "lamp_latch", LAMP_SYNTAX_ST, program_id="syntax_broken"
    )
    assert report.compilation_passed is False
    assert report.outcome == AcceptanceOutcome.REJECTED
    assert report.termination_reason == "compile_failed"
    assert report.test_results == []
    assert report.total_cases == 0
    assert report.passed_cases == 0
    assert report.compile_diagnostics
    assert all(d.severity == "error" for d in report.compile_diagnostics)
    assert report.artifact_dir is not None and Path(report.artifact_dir).is_dir()
    assert report.result_json_path is not None and Path(report.result_json_path).is_file()
    assert report.trace_path is None
    reloaded = lamp_engine.get_test_results(report.run_id)
    assert reloaded.compilation_passed is False
    assert reloaded.outcome == AcceptanceOutcome.REJECTED


def test_acceptance_engine_real_backend_compare_runs_regression_and_fix(lamp_engine: AcceptanceEngine):
    reference = lamp_engine.run_scenario("lamp_latch", LAMP_REFERENCE_ST, program_id="reference")
    defect = lamp_engine.run_scenario("lamp_latch", LAMP_DEFECT_ST, program_id="ignores_stop")

    comparison = lamp_engine.compare_runs(reference.run_id, defect.run_id)
    assert isinstance(comparison, RegressionReport)
    assert comparison.outcome_a == AcceptanceOutcome.ACCEPTED
    assert comparison.outcome_b == AcceptanceOutcome.REJECTED
    assert comparison.passed_delta == 1 - 2
    assert comparison.regressions == ["tc01_latch"]
    assert comparison.fixes == []
    by_id = {item.test_case_id: item for item in comparison.case_comparisons}
    assert by_id["tc01_latch"].status == "regressed"
    assert by_id["tc01_latch"].verdict_a == Verdict.PASS
    assert by_id["tc01_latch"].verdict_b == Verdict.FAIL
    diff = by_id["tc01_latch"].trace_diff
    assert diff is not None
    assert diff.identical is False
    assert diff.first_divergence is not None
    assert diff.first_divergence.scan == 3
    assert diff.first_divergence.section == "outputs"
    assert diff.first_divergence.variable == "Motor"
    assert by_id["tc02_initial_idle"].status == "unchanged_pass"

    reverse = lamp_engine.compare_runs(defect.run_id, reference.run_id)
    assert reverse.fixes == ["tc01_latch"]
    assert reverse.regressions == []
    assert reverse.passed_delta == 2 - 1


def test_acceptance_engine_real_backend_evaluate_test_quality(lamp_engine: AcceptanceEngine):
    quality = lamp_engine.evaluate_test_quality("lamp_latch")
    assert isinstance(quality, TestQualityReport)
    assert quality.scenario_id == "lamp_latch"
    assert quality.backend_name == "ironplc"
    assert quality.backend_version and quality.backend_version != "unavailable"
    assert quality.reference_passed is True
    assert quality.reference_outcome == AcceptanceOutcome.ACCEPTED
    assert quality.total_samples == 4
    assert quality.valid_non_equivalent_count == 2
    assert quality.detected_count == 2
    assert quality.missed_count == 0
    assert quality.compile_error_count == 1
    assert quality.equivalent_mutant_count == 1
    assert quality.inconclusive_count == 0
    assert quality.detection_rate == 1.0
    assert quality.detection_rate_pct == 100.0
    assert quality.missed_sample_ids == []

    by_id = {item.sample_id: item for item in quality.items}
    assert by_id["ignores_stop"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert by_id["ignores_stop"].detected is True
    assert by_id["ignores_stop"].failing_test_cases == ["tc01_latch"]
    assert by_id["ignores_stop"].first_failure is not None
    assert by_id["ignores_stop"].source_sha256 == compute_sha256(LAMP_DEFECT_ST)
    assert by_id["never_latches"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert by_id["never_latches"].detected is True
    assert by_id["never_latches"].failing_test_cases == ["tc01_latch"]
    assert by_id["syntax_broken"].observed_category == DefectCategory.COMPILE_ERROR
    assert by_id["syntax_broken"].detected is False
    assert by_id["syntax_broken"].diagnostics
    assert by_id["refactor_equivalent"].observed_category == DefectCategory.EQUIVALENT_MUTANT
    assert by_id["refactor_equivalent"].detected is False


def test_acceptance_engine_real_backend_save_artifacts_false_and_core_methods(lamp_engine: AcceptanceEngine):
    schema = lamp_engine.get_io_schema("lamp_latch")
    assert set(schema) == {"scenario_id", "scan_interval_ms", "duration_ms", "inputs", "outputs"}
    assert schema["scenario_id"] == "lamp_latch"
    assert schema["scan_interval_ms"] == 10
    assert schema["duration_ms"] == 1000
    assert schema["inputs"]["Start"]["type"] == "BOOL"
    assert schema["outputs"]["Motor"]["type"] == "BOOL"

    report = lamp_engine.run_scenario(
        "lamp_latch", LAMP_REFERENCE_ST, save_artifacts=False, seed=7
    )
    assert report.outcome == AcceptanceOutcome.ACCEPTED
    assert report.seed == 7
    assert report.artifact_dir is None
    assert report.trace_path is None
    assert report.result_json_path is None
    for result in report.test_results:
        assert result.trace_path is None
        assert result.trace_sha256 is not None

    summaries = lamp_engine.list_scenarios()
    assert [summary.id for summary in summaries] == ["lamp_latch"]
    bundle = lamp_engine.get_scenario("lamp_latch")
    assert bundle.spec.id == "lamp_latch"

    valid = lamp_engine.validate_program(LAMP_REFERENCE_ST, "lamp_latch")
    assert valid.ok is True
    assert valid.backend_name == "ironplc"
    invalid = lamp_engine.validate_program(LAMP_SYNTAX_ST, "lamp_latch")
    assert invalid.ok is False
    assert invalid.diagnostics

    compiled = lamp_engine.compile_program(LAMP_REFERENCE_ST, "candidate", "lamp_latch")
    assert compiled.ok is True
    assert compiled.program_id == "candidate"
    assert compiled.source_sha256 == compute_sha256(LAMP_REFERENCE_ST)
    assert compiled.artifact_path is not None and Path(compiled.artifact_path).is_file()

    capabilities = lamp_engine.list_backends()
    assert any(caps.backend_name == "ironplc" and caps.available for caps in capabilities)


def test_acceptance_engine_real_backend_run_suite_and_case_filter(lamp_engine: AcceptanceEngine):
    suite = lamp_engine.run_suite(
        [
            SuiteRunItem(scenario_id="lamp_latch", source_code=LAMP_REFERENCE_ST, program_id="ref_suite"),
            SuiteRunItem(scenario_id="lamp_latch", source_code=LAMP_DEFECT_ST, program_id="bad_suite"),
            SuiteRunItem(scenario_id="lamp_latch", source_code=LAMP_SYNTAX_ST, program_id="syntax_suite"),
        ],
        save_artifacts=False,
    )
    assert isinstance(suite, SuiteRunReport)
    assert suite.suite_id.startswith("suite_")
    assert suite.backend_name == "ironplc"
    assert suite.total_scenarios == 3
    assert suite.accepted_scenarios == 1
    assert suite.rejected_scenarios == 2
    assert [r.outcome for r in suite.results] == [
        AcceptanceOutcome.ACCEPTED,
        AcceptanceOutcome.REJECTED,
        AcceptanceOutcome.REJECTED,
    ]

    filtered = lamp_engine.run_scenario(
        "lamp_latch",
        LAMP_DEFECT_ST,
        test_case_ids=["tc02_initial_idle"],
        save_artifacts=False,
    )
    assert filtered.total_cases == 1
    assert filtered.outcome == AcceptanceOutcome.ACCEPTED
    assert [r.test_case_id for r in filtered.test_results] == ["tc02_initial_idle"]

    only_tc01 = lamp_engine.run_scenario(
        "lamp_latch",
        LAMP_DEFECT_ST,
        test_case_ids=["tc01_latch"],
        save_artifacts=False,
    )
    assert only_tc01.outcome == AcceptanceOutcome.REJECTED

    with pytest.raises(ValueError):
        lamp_engine.run_scenario(
            "lamp_latch", LAMP_REFERENCE_ST, test_case_ids=["does_not_exist"],
            save_artifacts=False,
        )

    with pytest.raises(ValueError):
        lamp_engine.run_scenario(
            "lamp_latch", LAMP_REFERENCE_ST, scan_interval_ms=0, save_artifacts=False
        )
    with pytest.raises(ValueError):
        lamp_engine.run_scenario(
            "lamp_latch", LAMP_REFERENCE_ST, scan_interval_ms=True, save_artifacts=False  # type: ignore[arg-type]
        )


def test_acceptance_engine_real_backend_scan_interval_override_and_seed(lamp_engine: AcceptanceEngine):
    report = lamp_engine.run_scenario(
        "lamp_latch",
        LAMP_REFERENCE_ST,
        scan_interval_ms=20,
        seed=99,
        test_case_ids=["tc01_latch"],
    )
    assert report.scan_interval_ms == 20
    assert report.seed == 99
    rows = lamp_engine.get_trace(report.run_id, test_case_id="tc01_latch")
    assert [row["timestamp_ms"] for row in rows] == [0, 20, 40, 60]
    assert report.outcome == AcceptanceOutcome.ACCEPTED


def test_acceptance_engine_rejects_unsafe_program_id_and_oversized_source(lamp_engine: AcceptanceEngine):
    for bad_id in ["../escape", "a/b", "CON", "bad id", ""]:
        with pytest.raises(SandboxViolationError):
            lamp_engine.run_scenario("lamp_latch", LAMP_REFERENCE_ST, program_id=bad_id)
        with pytest.raises(SandboxViolationError):
            lamp_engine.compile_program(LAMP_REFERENCE_ST, program_id=bad_id, scenario_id="lamp_latch")

    oversized = "x" * (lamp_engine.limits.max_source_bytes + 1)
    with pytest.raises(SandboxViolationError):
        lamp_engine.run_scenario("lamp_latch", oversized, save_artifacts=False)
    with pytest.raises(SandboxViolationError):
        lamp_engine.validate_program(oversized, "lamp_latch")


def test_acceptance_engine_result_and_trace_paths_reject_traversal(lamp_engine: AcceptanceEngine):
    saved = lamp_engine.run_scenario("lamp_latch", LAMP_REFERENCE_ST, program_id="reference")
    for bad in ["../escape", "a/b", "..", "CON", ""]:
        with pytest.raises(SandboxViolationError):
            lamp_engine.get_test_results(bad)
        with pytest.raises(SandboxViolationError):
            lamp_engine.get_trace(bad)
    with pytest.raises(FileNotFoundError):
        lamp_engine.get_test_results("no_such_run_123")
    with pytest.raises(FileNotFoundError):
        lamp_engine.get_trace("no_such_run_123")
    with pytest.raises(SandboxViolationError):
        lamp_engine.get_trace(saved.run_id, test_case_id="../tc01_latch")
    with pytest.raises(ValueError):
        lamp_engine.get_trace(saved.run_id, start_scan=-1)
    assert lamp_engine.get_trace(saved.run_id, test_case_id="no_such_case") == []


def test_acceptance_engine_scan_limit_violation_yields_unsupported(tmp_path: Path):
    scenarios_root = write_lamp_scenario(tmp_path / "scenarios")
    engine = AcceptanceEngine(
        scenarios_dir=scenarios_root,
        artifacts_dir=tmp_path / "artifacts",
        limits=ExecutionLimits(hard_max_scans=2),
    )
    try:
        report = engine.run_scenario(
            "lamp_latch", LAMP_REFERENCE_ST, test_case_ids=["tc01_latch"], save_artifacts=False
        )
        assert report.compilation_passed is True
        assert report.outcome == AcceptanceOutcome.UNSUPPORTED
        assert report.unsupported_cases == 1
        assert report.test_results[0].verdict == Verdict.UNSUPPORTED
        assert report.termination_reason == "unsupported"
        assert report.test_results[0].diagnostics
    finally:
        engine.close()
