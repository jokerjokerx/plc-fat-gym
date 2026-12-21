"""End-to-end FAT closed-loop tests across all five real industrial scenarios.

Covers:
  * every ``reference.st`` accepted on the real IronPLC v0.241.0 backend (40/40);
  * strict test-quality denominators for every scenario (with explicit
    compile-error / equivalent-mutant exclusion assertions);
  * static architecture/security guards (MCP import confinement and zero real
    PLC / fieldbus / network-scanning library imports);
  * the runnable ``examples/minimal_fat_demo.py`` closed-loop demonstration.
"""

from __future__ import annotations

import ast
import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from typer.testing import CliRunner

from plc_fat_gym.backends.ironplc import find_ironplc_binaries
from plc_fat_gym.cli import app
from plc_fat_gym.core import AcceptanceEngine
from plc_fat_gym.verification import AcceptanceOutcome, DefectCategory

ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = ROOT / "src" / "plc_fat_gym"
SCENARIOS_DIR = ROOT / "scenarios"
EXAMPLE_SCRIPT = ROOT / "examples" / "minimal_fat_demo.py"

SCENARIO_CASE_COUNTS: dict[str, int] = {
    "auto_counter_004": 9,
    "conveyor_sorting_001": 7,
    "motor_start_stop_001": 8,
    "multi_conveyor_005": 8,
    "traffic_light_003": 8,
}
SCENARIO_IDS = sorted(SCENARIO_CASE_COUNTS)

FORBIDDEN_HARDWARE_LIBRARIES = {
    "pymodbus",
    "opcua",
    "asyncua",
    "snap7",
    "pycomm3",
    "scapy",
    "paramiko",
    "pymcprotocol",
    "pyads",
    "pysnmp",
    "nmap",
    "requests",
    "httpx",
    "aiohttp",
    "urllib3",
    "websockets",
    "socket",
    "telnetlib",
    "ftplib",
    "smtplib",
    "xmlrpc",
}


def _make_engine(tmp_path: Path) -> AcceptanceEngine:
    return AcceptanceEngine(
        scenarios_dir=SCENARIOS_DIR, artifacts_dir=tmp_path / "artifacts"
    )


def _python_files(root: Path) -> list[Path]:
    return sorted(
        path
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts
    )


def _absolute_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                modules.add(node.module)
    return modules


# =============================================================================
# 1. All five reference programs accepted on real IronPLC (40/40)
# =============================================================================


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
def test_reference_program_is_accepted_on_real_ironplc(
    scenario_id: str, tmp_path: Path
) -> None:
    engine = _make_engine(tmp_path)
    try:
        bundle = engine.get_scenario(scenario_id)
        assert bundle.reference_source is not None
        report = engine.run_scenario(
            scenario_id, bundle.reference_source, program_id="reference"
        )
        expected_cases = SCENARIO_CASE_COUNTS[scenario_id]

        assert report.compilation_passed is True
        assert report.compile_diagnostics == []
        assert report.outcome == AcceptanceOutcome.ACCEPTED
        assert report.total_cases == expected_cases
        assert report.passed_cases == expected_cases
        assert report.failed_cases == 0
        assert report.error_cases == 0
        assert report.unsupported_cases == 0
        assert report.inconclusive_cases == 0
        assert report.first_failure is None
        assert report.backend_name == "ironplc"
        assert report.backend_version == "0.241.0"
        assert report.termination_reason == "completed"
        assert len(report.test_results) == expected_cases
        assert {result.verdict.value for result in report.test_results} == {"PASS"}

        # persisted evidence under tmp_path must be complete and reloadable
        assert report.artifact_dir is not None
        artifact_dir = Path(report.artifact_dir)
        assert artifact_dir.is_dir() and artifact_dir.is_relative_to(tmp_path)
        assert report.result_json_path is not None and Path(report.result_json_path).is_file()
        assert report.trace_path is not None and Path(report.trace_path).is_file()
        reloaded = engine.get_test_results(report.run_id)
        assert reloaded.outcome == AcceptanceOutcome.ACCEPTED
        assert reloaded.total_cases == expected_cases
        assert reloaded.passed_cases == expected_cases
    finally:
        engine.close()


def test_all_five_scenarios_reference_pass_40_of_40_cases(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    try:
        summaries = engine.list_scenarios()
        assert {summary.id for summary in summaries} == set(SCENARIO_IDS)
        assert len(summaries) == 5
        assert sum(SCENARIO_CASE_COUNTS.values()) == 40

        total_cases = 0
        total_passed = 0
        outcomes: dict[str, str] = {}
        for scenario_id in SCENARIO_IDS:
            bundle = engine.get_scenario(scenario_id)
            assert bundle.reference_source is not None
            report = engine.run_scenario(
                scenario_id,
                bundle.reference_source,
                program_id="reference",
                save_artifacts=False,
            )
            assert report.total_cases == SCENARIO_CASE_COUNTS[scenario_id]
            assert report.outcome == AcceptanceOutcome.ACCEPTED
            total_cases += report.total_cases
            total_passed += report.passed_cases
            outcomes[scenario_id] = report.outcome.value

        assert total_cases == 40
        assert total_passed == 40
        assert outcomes == {scenario_id: "ACCEPTED" for scenario_id in SCENARIO_IDS}
    finally:
        engine.close()


# =============================================================================
# 2. Test-quality strict denominator for every scenario
# =============================================================================


@pytest.mark.parametrize("scenario_id", SCENARIO_IDS)
def test_evaluate_test_quality_reaches_full_detection_for_every_scenario(
    scenario_id: str, tmp_path: Path
) -> None:
    engine = _make_engine(tmp_path)
    try:
        bundle = engine.get_scenario(scenario_id)
        assert bundle.defects_manifest is not None
        manifest_defects = bundle.defects_manifest.defects
        expected_counts: dict[str, int] = {}
        for defect in manifest_defects:
            expected_counts[defect.category] = expected_counts.get(defect.category, 0) + 1

        report = engine.evaluate_test_quality(scenario_id)

        assert report.scenario_id == scenario_id
        assert report.backend_name == "ironplc"
        assert report.backend_version == "0.241.0"
        assert report.reference_passed is True
        assert report.reference_outcome == AcceptanceOutcome.ACCEPTED
        assert report.detection_rate == 1.0
        assert report.detection_rate_pct == 100.0
        assert report.missed_count == 0
        assert report.missed_sample_ids == []
        assert report.total_samples == len(manifest_defects)

        # Strict denominator: only observed valid_non_equivalent samples count.
        valid_expected = expected_counts.get("valid_non_equivalent", 0)
        assert report.valid_non_equivalent_count == valid_expected
        assert report.detected_count == valid_expected
        assert report.compile_error_count == expected_counts.get("compile_error", 0)
        assert report.equivalent_mutant_count == expected_counts.get("equivalent_mutant", 0)
        assert report.inconclusive_count == expected_counts.get("inconclusive", 0)
        assert report.valid_non_equivalent_count == sum(
            1
            for item in report.items
            if item.observed_category == DefectCategory.VALID_NON_EQUIVALENT
        )
        assert report.total_samples == (
            report.valid_non_equivalent_count
            + report.compile_error_count
            + report.equivalent_mutant_count
            + report.inconclusive_count
        )
        assert report.detected_count / report.valid_non_equivalent_count == 1.0
        if expected_counts.get("compile_error", 0) or expected_counts.get("equivalent_mutant", 0):
            # A leaked excluded sample would make the detection rate 5/6 or 3/5.
            assert report.detection_rate != pytest.approx(0.8)
            assert report.detection_rate != pytest.approx(5 / 6)

        assert len(report.items) == len(manifest_defects)
        for item in report.items:
            assert item.observed_category == item.declared_category
            if item.observed_category == DefectCategory.VALID_NON_EQUIVALENT:
                assert item.detected is True
                assert item.outcome == AcceptanceOutcome.REJECTED
                assert item.failing_test_cases
                assert item.first_failure is not None
            else:
                assert item.detected is False
    finally:
        engine.close()


def test_quality_denominator_excludes_compile_error_and_equivalent_for_motor(
    tmp_path: Path,
) -> None:
    engine = _make_engine(tmp_path)
    try:
        report = engine.evaluate_test_quality("motor_start_stop_001")
    finally:
        engine.close()

    assert report.total_samples == 5
    assert report.valid_non_equivalent_count == 3
    assert report.detected_count == 3
    assert report.missed_count == 0
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 1
    assert report.inconclusive_count == 0
    assert report.detection_rate == 1.0
    assert report.detection_rate_pct == 100.0
    # Not diluted by compile_error / equivalent_mutant: 3/5 == 0.6, 3/4 == 0.75.
    assert report.detection_rate != pytest.approx(3 / 5)
    assert report.detection_rate != pytest.approx(3 / 4)

    by_id = {item.sample_id: item for item in report.items}
    assert by_id["syntax_error_sample"].declared_category == DefectCategory.COMPILE_ERROR
    assert by_id["syntax_error_sample"].observed_category == DefectCategory.COMPILE_ERROR
    assert by_id["syntax_error_sample"].detected is False
    assert by_id["syntax_error_sample"].diagnostics
    assert by_id["equivalent_refactor"].declared_category == DefectCategory.EQUIVALENT_MUTANT
    assert by_id["equivalent_refactor"].observed_category == DefectCategory.EQUIVALENT_MUTANT
    assert by_id["equivalent_refactor"].detected is False
    for sample_id in ("missing_latch", "start_overrides_stop", "missing_estop_latch"):
        assert by_id[sample_id].observed_category == DefectCategory.VALID_NON_EQUIVALENT
        assert by_id[sample_id].detected is True
        assert by_id[sample_id].failing_test_cases
    excluded_ids = {"syntax_error_sample", "equivalent_refactor"}
    assert excluded_ids.isdisjoint(set(report.missed_sample_ids))


def test_quality_denominator_excludes_compile_error_for_conveyor(tmp_path: Path) -> None:
    engine = _make_engine(tmp_path)
    try:
        report = engine.evaluate_test_quality("conveyor_sorting_001")
    finally:
        engine.close()

    assert report.reference_passed is True
    assert report.total_samples == 6
    assert report.valid_non_equivalent_count == 5
    assert report.detected_count == 5
    assert report.missed_count == 0
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 0
    assert report.inconclusive_count == 0
    assert report.detection_rate == 1.0
    # Not diluted by the compile-error sample: 5/6 == 0.8333..., 6/6 would be wrong too.
    assert report.detection_rate != pytest.approx(5 / 6)

    by_id = {item.sample_id: item for item in report.items}
    assert by_id["type_error_sample"].declared_category == DefectCategory.COMPILE_ERROR
    assert by_id["type_error_sample"].observed_category == DefectCategory.COMPILE_ERROR
    assert by_id["type_error_sample"].detected is False
    assert by_id["type_error_sample"].diagnostics
    assert by_id["missing_sensor_fault_handler"].detected is True
    assert "tc05_sensor_fault_alarm" in by_id["missing_sensor_fault_handler"].failing_test_cases
    valid_ids = {
        "missing_sensor_fault_handler",
        "swapped_diverters",
        "double_count_bug",
        "total_count_mismatch",
        "fault_auto_clears_without_reset",
    }
    assert all(by_id[sample_id].detected is True for sample_id in valid_ids)
    assert all(by_id[sample_id].observed_category == DefectCategory.VALID_NON_EQUIVALENT for sample_id in valid_ids)


# =============================================================================
# 3. Static architecture and security red-line guards
# =============================================================================


def test_static_mcp_imports_are_confined_to_mcp_server_package() -> None:
    mcp_package_dir = SRC_ROOT / "mcp_server"
    assert mcp_package_dir.is_dir()

    outside_violations: dict[str, list[str]] = {}
    inside_mcp_imports: dict[str, list[str]] = {}
    all_files = _python_files(SRC_ROOT)
    assert len(all_files) > 0

    for path in all_files:
        imports = _absolute_imports(path)
        mcp_modules = sorted(
            module for module in imports if module == "mcp" or module.startswith("mcp.")
        )
        relative = path.relative_to(SRC_ROOT)
        if mcp_package_dir in path.parents:
            if mcp_modules:
                inside_mcp_imports[relative.as_posix()] = mcp_modules
        elif mcp_modules:
            outside_violations[relative.as_posix()] = mcp_modules

    # Requirement: zero `import mcp` / `from mcp...` outside mcp_server/.
    assert outside_violations == {}, f"MCP SDK imported outside mcp_server/: {outside_violations}"
    # Guard against a vacuous pass: the MCP SDK must really be imported inside the server.
    assert "mcp_server/server.py" in inside_mcp_imports
    assert any(
        module.startswith("mcp.") for module in inside_mcp_imports["mcp_server/server.py"]
    )

    # Non-vacuity: cli.py defers import to the mcp-serve command body, never top-level mcp.
    cli_path = SRC_ROOT / "cli.py"
    assert cli_path.is_file()
    assert not any(
        module == "mcp" or module.startswith("mcp.")
        for module in _absolute_imports(cli_path)
    )


def test_static_no_real_plc_fieldbus_or_network_scanning_library_imports() -> None:
    found: dict[str, list[str]] = {}
    for path in _python_files(SRC_ROOT):
        imports = _absolute_imports(path)
        roots = {module.split(".", 1)[0].lower() for module in imports}
        bad = sorted(roots & FORBIDDEN_HARDWARE_LIBRARIES)
        if bad:
            found[path.relative_to(SRC_ROOT).as_posix()] = bad

    assert found == {}, (
        "Real PLC / fieldbus / network scanning library imports found in src/: "
        f"{found}"
    )

    # Guard against a vacuous pass: imports are actually parsed and recorded.
    server_imports = {
        module.split(".", 1)[0]
        for module in _absolute_imports(SRC_ROOT / "mcp_server" / "server.py")
    }
    engine_imports = {
        module.split(".", 1)[0] for module in _absolute_imports(SRC_ROOT / "core" / "engine.py")
    }
    assert "mcp" in server_imports
    assert {"pydantic", "pathlib", "uuid"}.issubset(engine_imports)
    assert "socket" not in engine_imports
    assert "requests" not in server_imports


# =============================================================================
# 4. examples/minimal_fat_demo.py subprocess closed-loop proof
# =============================================================================


def test_minimal_fat_demo_script_exits_zero_with_closed_loop_evidence(tmp_path: Path) -> None:
    env = os.environ.copy()
    # Emulate the cp1252 pipe of a Windows CI runner on every platform so the
    # demo's own stdio setup is exercised instead of an inherited UTF-8 mode.
    env.pop("PYTHONUTF8", None)
    env["PYTHONIOENCODING"] = "cp1252"

    completed = subprocess.run(
        [sys.executable, str(EXAMPLE_SCRIPT)],
        cwd=str(tmp_path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=240,
        env=env,
    )
    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    assert completed.returncode == 0, output[-4000:]
    assert "PLC-FAT-Gym minimal closed-loop FAT demo" in output
    assert "5/7 PASS" in output
    assert "REJECTED" in output
    assert "7/7 PASS" in output
    assert "ACCEPTED" in output
    assert "Closed-loop check: REJECTED -> ACCEPTED" in output
    assert "Closed-loop check: UNEXPECTED RESULT" not in output
    assert "ironplc 0.241.0" in output
    assert output.count("Compile: OK") == 2
    assert not list(tmp_path.iterdir())



def _demo_process(script, cwd, *args, env=None):
    return subprocess.run(
        [sys.executable, str(script), *map(str, args)], cwd=cwd, env=env,
        capture_output=True, encoding="utf-8", errors="replace", timeout=240,
    )


def _archive_snapshot(root):
    return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def test_demo_archives_pair_for_review_without_starting_backend(tmp_path, monkeypatch):
    archive = tmp_path / "virtual evidence"
    demo = _demo_process(EXAMPLE_SCRIPT, tmp_path, "--archive-dir", archive)
    assert demo.returncode == 0, demo.stdout + demo.stderr
    baseline = next(line.removeprefix("Baseline run ID: ") for line in demo.stdout.splitlines()
                    if line.startswith("Baseline run ID: "))
    candidate = next(line.removeprefix("Candidate run ID: ") for line in demo.stdout.splitlines()
                     if line.startswith("Candidate run ID: "))
    assert {p.name for p in archive.iterdir()} == {baseline, candidate}
    before = _archive_snapshot(archive)
    reader_copy = tmp_path / "archive transferred to reviewer"
    shutil.copytree(archive, reader_copy)
    # The report's original absolute storage paths are now unavailable.
    original = archive.rename(tmp_path / "original moved out of the way")
    copy_before = _archive_snapshot(reader_copy)

    def no_backend(*args, **kwargs):
        pytest.fail("offline comparison must not start the virtual backend")

    monkeypatch.setattr(AcceptanceEngine, "_get_backend", no_backend)
    result = CliRunner().invoke(app, [
        "--scenarios-dir", str(tmp_path / "unavailable"), "--artifacts-dir", str(reader_copy),
        "compare", baseline, candidate, "--summary-json",
    ])
    assert result.exit_code == 0, result.output
    pair = json.loads(result.stdout)
    assert pair["fix_count"] == 2 and pair["regression_count"] == 0
    assert pair["a"] == {"recorded_outcome": "REJECTED", "passed_cases": 5, "trace_cases_verified": 7}
    assert pair["b"] == {"recorded_outcome": "ACCEPTED", "passed_cases": 7, "trace_cases_verified": 7}
    assert _archive_snapshot(reader_copy) == copy_before
    assert _archive_snapshot(original) == before

    again = _demo_process(EXAMPLE_SCRIPT, tmp_path, "--archive-dir", original)
    assert again.returncode != 0
    assert "Archive destination already exists" in again.stderr
    assert "Baseline run ID:" not in again.stdout
    assert _archive_snapshot(original) == before


def _stage_demo(root):
    demo = root / "examples" / EXAMPLE_SCRIPT.name
    demo.parent.mkdir()
    shutil.copyfile(EXAMPLE_SCRIPT, demo)
    shutil.copytree(SRC_ROOT, root / "src" / "plc_fat_gym", ignore=shutil.ignore_patterns("__pycache__"))
    bundle = root / "scenarios" / "conveyor_sorting_001"
    shutil.copytree(SCENARIOS_DIR / bundle.name, bundle)
    return demo, bundle


def test_demo_stops_after_real_compile_rejection(tmp_path):
    demo, bundle = _stage_demo(tmp_path)
    (bundle / "defective_examples" / "missing_sensor_fault_handler.st").write_text(
        "Intentionally invalid synthetic classroom fixture.\n", encoding="utf-8",
    )
    # Locate the actual pinned toolchain from the original checkout, not the
    # stripped-down demo copy.
    cc = Path(find_ironplc_binaries()["ironplcc"])
    env = {**os.environ, "PLC_FAT_GYM_IRONPLC_DIR": str(cc.parent)}
    result = _demo_process(demo, tmp_path, env=env)
    assert result.returncode == 1
    assert "Compile: FAILED" in result.stdout
    assert "Closed-loop check: UNEXPECTED RESULT" in result.stdout
    assert "did not compile" in result.stderr
    assert "Step 2:" not in result.stdout
    assert "Candidate run ID:" not in result.stdout


def test_demo_without_virtual_toolchain_does_not_create_archive(tmp_path):
    demo, _ = _stage_demo(tmp_path)
    safe_keys = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
    env = {k: val for k, val in os.environ.items() if k.upper() in safe_keys}
    env["PATH"] = ""
    archive = tmp_path / "new-archive"
    result = _demo_process(demo, tmp_path, "--archive-dir", archive, env=env)
    assert result.returncode == 1
    assert "IronPLC is unavailable" in result.stderr
    assert "Step 1:" not in result.stdout
    assert not archive.exists()



@pytest.mark.parametrize("damage", ["missing", "malformed", "changed"])
def test_demo_never_announces_pair_with_bad_saved_result(tmp_path, monkeypatch, capsys, damage):
    original_write = AcceptanceEngine._write_result_json

    def damage_candidate(report, path):
        original_write(report, path)
        if report.program_id != "reference":
            return
        if damage == "missing":
            path.unlink()
        elif damage == "malformed":
            path.write_text("Not JSON", encoding="utf-8")
        else:
            # A readable but different verdict must not be accepted solely
            # because its trace bytes still match their stored fingerprints.
            result = json.loads(path.read_text(encoding="utf-8"))
            result["test_results"][0]["verdict"] = "FAIL"
            path.write_text(json.dumps(result), encoding="utf-8")

    monkeypatch.setattr(AcceptanceEngine, "_write_result_json", staticmethod(damage_candidate))
    main = runpy.run_path(str(EXAMPLE_SCRIPT))["main"]
    assert main(["--archive-dir", str(tmp_path / "new-archive")]) == 1
    out, err = capsys.readouterr()
    assert "7/7 PASS" in out                  # The reference really passed.
    assert "Closed-loop check: UNEXPECTED RESULT" in out
    assert "Candidate run ID:" not in out and "Baseline run ID:" not in out
    assert "could not verify the saved workshop pair" in err
    assert all(p.name not in out + err for p in (tmp_path / "new-archive").iterdir())
