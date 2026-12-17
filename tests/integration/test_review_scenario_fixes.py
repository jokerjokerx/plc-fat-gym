"""Real-IronPLC regression tests for the scenario review fixes (task-7)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from plc_fat_gym.core import AcceptanceEngine, AcceptanceOutcome

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"


def _copy_scenario(tmp_path: Path, scenario_id: str) -> Path:
    target_root = tmp_path / "scenarios"
    shutil.copytree(SCENARIOS_DIR / scenario_id, target_root / scenario_id)
    return target_root / scenario_id


def _engine(tmp_path: Path, scenarios_dir: Path | None = None) -> AcceptanceEngine:
    return AcceptanceEngine(
        scenarios_dir=scenarios_dir or SCENARIOS_DIR,
        artifacts_dir=tmp_path / "artifacts",
    )


def _replace_once(path: Path, old: str, new: str) -> None:
    source = path.read_text(encoding="utf-8")
    assert source.count(old) == 1, f"mutation anchor must be unique: {old!r}"
    path.write_text(source.replace(old, new), encoding="utf-8", newline="\n")


CONVEYOR_REFERENCE = SCENARIOS_DIR / "conveyor_sorting_001" / "reference.st"
MULTI_REFERENCE = SCENARIOS_DIR / "multi_conveyor_005" / "reference.st"

MUTANTS = {
    "H-01 conveyor reset auto-restart": (
        "conveyor_sorting_001",
        "tc06_fault_recovery",
        [
            (
                "    ELSIF FaultReset THEN\n"
                "        (* 仅 SensorFault=FALSE 时 FaultReset 才清除报警锁存 *)\n"
                "        FaultAlarm := FALSE;\n",
                "    ELSIF FaultReset THEN\n"
                "        (* 仅 SensorFault=FALSE 时 FaultReset 才清除报警锁存 *)\n"
                "        FaultAlarm := FALSE;\n"
                "        Run := TRUE;\n",
            )
        ],
    ),
    "H-02 conveyor Start overrides Stop": (
        "conveyor_sorting_001",
        "tc01_normal_start",
        [
            (
                "    IF Stop THEN\n        Run := FALSE;",
                "    IF Stop AND NOT Start THEN\n        Run := FALSE;",
            ),
            (
                "    ELSIF Start AND NOT Stop AND NOT FaultAlarm AND NOT SensorFault THEN",
                "    ELSIF Start AND NOT FaultAlarm AND NOT SensorFault THEN",
            ),
        ],
    ),
    "H-03 multi Start+Stop in standby starts line": (
        "multi_conveyor_005",
        "tc01_initial_state",
        [
            (
                "        IF (State = 0) AND Start AND NOT Stop THEN",
                "        IF (State = 0) AND Start THEN",
            )
        ],
    ),
    "M-01 multi Start during drain restarts line": (
        "multi_conveyor_005",
        "tc04_sequential_stop_drain",
        [
            (
                "        IF (State = 0) AND Start AND NOT Stop THEN",
                "        IF ((State = 0) OR (State = 4)) AND Start AND NOT Stop THEN",
            )
        ],
    ),
}


@pytest.mark.parametrize(
    ("scenario_id", "expected_failing_case", "mutations"),
    [pytest.param(*spec, id=name) for name, spec in MUTANTS.items()],
)
def test_review_regressions_are_killed_by_the_updated_suites(
    tmp_path: Path,
    scenario_id: str,
    expected_failing_case: str,
    mutations: list[tuple[str, str]],
) -> None:
    scenario_dir = _copy_scenario(tmp_path, scenario_id)
    reference = scenario_dir / "reference.st"
    for old, new in mutations:
        _replace_once(reference, old, new)

    engine = _engine(tmp_path, tmp_path / "scenarios")
    try:
        bundle = engine.get_scenario(scenario_id)
        report = engine.run_scenario(
            scenario_id,
            reference.read_text(encoding="utf-8"),
            program_id="review_mutant",
            backend="ironplc",
            scan_interval_ms=10,
            seed=42,
        )
    finally:
        engine.close()

    assert report.compilation_passed is True
    assert report.outcome == AcceptanceOutcome.REJECTED
    failing = {
        result.test_case_id
        for result in report.test_results
        if result.verdict.value == "FAIL"
    }
    assert expected_failing_case in failing
    assert report.first_failure is not None
    assert report.first_failure.test_case_id in failing


def test_supported_scan_interval_rejections(tmp_path: Path) -> None:
    """H-05: only declared intervals are accepted; 20 ms is explicitly rejected."""

    traffic_dir = SCENARIOS_DIR / "traffic_light_003"
    source = (traffic_dir / "reference.st").read_text(encoding="utf-8")
    engine = _engine(tmp_path)
    try:
        with pytest.raises(ValueError, match="20"):
            engine.run_scenario(
                "traffic_light_003",
                source,
                program_id="interval_20",
                backend="ironplc",
                scan_interval_ms=20,
                seed=42,
            )
    finally:
        engine.close()

    # A case-level interval outside the declared list is rejected as well.
    case_dir = _copy_scenario(tmp_path, "traffic_light_003")
    tests_path = case_dir / "tests.yaml"
    suite = yaml.safe_load(tests_path.read_text(encoding="utf-8"))
    suite["test_cases"][0]["scan_interval_ms"] = 20
    tests_path.write_text(
        yaml.safe_dump(suite, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
        newline="\n",
    )

    engine = _engine(tmp_path, tmp_path / "scenarios")
    try:
        copied_source = (case_dir / "reference.st").read_text(encoding="utf-8")
        with pytest.raises(ValueError, match="20"):
            engine.run_scenario(
                "traffic_light_003",
                copied_source,
                program_id="case_interval_20",
                backend="ironplc",
                seed=42,
            )
    finally:
        engine.close()


def test_supported_default_interval_still_runs(tmp_path: Path) -> None:
    traffic_dir = SCENARIOS_DIR / "traffic_light_003"
    source = (traffic_dir / "reference.st").read_text(encoding="utf-8")
    engine = _engine(tmp_path)
    try:
        report = engine.run_scenario(
            "traffic_light_003",
            source,
            program_id="interval_10",
            backend="ironplc",
            scan_interval_ms=10,
            seed=42,
        )
    finally:
        engine.close()

    assert report.compilation_passed is True
    assert report.outcome == AcceptanceOutcome.ACCEPTED
    assert report.total_cases == 8
