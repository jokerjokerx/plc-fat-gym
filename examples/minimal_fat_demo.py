#!/usr/bin/env python3
"""Run the fictional conveyor teaching pair through the project's acceptance engine.

Run from the project root:
    uv run python examples/minimal_fat_demo.py

To save a new pair of virtual-run archives for offline review:
    uv run python examples/minimal_fat_demo.py --archive-dir demo-evidence
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from plc_fat_gym import AcceptanceEngine, AcceptanceOutcome, RegressionEngine, ScenarioRunReport  # noqa: E402
from plc_fat_gym.reports import ReportEvidenceError, load_persisted_traces  # noqa: E402
from plc_fat_gym.verification.assertions import AssertionFailure  # noqa: E402

SCENARIO_ID = "conveyor_sorting_001"
DEFECT_ID = "missing_sensor_fault_handler"


def _configure_stdio() -> None:
    """Make console output printable on legacy Windows consoles and CI pipes."""
    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not encoding or not callable(reconfigure):
            continue
        if encoding.lower().replace("-", "").replace("_", "") == "utf8":
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            pass


def _observation(failure: AssertionFailure) -> str:
    return f"scan {failure.scan}: {failure.variable} expected {failure.expected!r}, got {failure.actual!r}"


def _print_section(title: str, program_path: str, report: ScenarioRunReport) -> None:
    print(f"\n=== {title} ===")
    print(f"Program: {program_path}")
    if report.compilation_passed:
        print("Compile: OK")
    else:
        diagnostics = "; ".join(d.message for d in report.compile_diagnostics) or "no diagnostic"
        print(f"Compile: FAILED ({diagnostics})")
    for case in report.test_results:
        suffix = f"  <- {_observation(case.first_failure)}" if case.first_failure else ""
        print(f"  [{case.verdict.value}] {case.test_case_id}{suffix}")
    if report.compilation_passed:
        print(f"{report.passed_cases}/{report.total_cases} PASS")
    print(f"Result: {report.outcome.value}")
    if report.first_failure:
        first = report.first_failure
        print(f"First failure: {first.test_case_id} @ {_observation(first)}")


def _unexpected(reason: str) -> int:
    print("\nClosed-loop check: UNEXPECTED RESULT")
    print(reason, file=sys.stderr)
    return 1


def _verify_workshop_pair(engine: AcceptanceEngine, a: ScenarioRunReport, b: ScenarioRunReport) -> None:
    saved: list[ScenarioRunReport] = []
    for report in (a, b):
        recorded = engine.get_test_results(report.run_id)
        if recorded != report:
            raise ReportEvidenceError("saved result differs from the generated run")
        if len(load_persisted_traces(engine, recorded)) != 7:
            raise ReportEvidenceError("expected seven checked case traces on each side")
        saved.append(recorded)

    pair = RegressionEngine.compare(saved[0], saved[1])
    scope = pair.comparison_scope
    if (scope is None or scope.selection_relation != "same_full_suite" or scope.shared_result_count != 7
            or len(pair.fixes) != 2 or pair.regressions):
        raise ReportEvidenceError("expected two fixes and no regressions across seven shared cases")


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="Fictional conveyor demo (virtual IronPLC only).")
    parser.add_argument("--archive-dir", type=Path, metavar="NEW_DIR",
                        help="Save both virtual runs to a new directory. The default writes no archive.")
    args = parser.parse_args(argv)
    archive = args.archive_dir
    if archive is not None:
        archive = archive.expanduser().absolute()
    print("PLC-FAT-Gym minimal closed-loop FAT demo")

    try:
        with AcceptanceEngine(scenarios_dir=ROOT / "scenarios", artifacts_dir=archive) as engine:
            bundle = engine.get_scenario(SCENARIO_ID)
            caps = next((c for c in engine.list_backends() if c.backend_name == "ironplc"), None)
            print(f"Scenario: {bundle.spec.id} - {bundle.spec.name}")
            print(f"Suite   : {len(bundle.tests.test_cases)} acceptance test cases")
            if caps is None or not caps.available:
                return _unexpected("IronPLC is unavailable. Follow Quick Start and run plc-fat-gym doctor.")
            print(f"Backend : real {caps.backend_name} {caps.backend_version} ({caps.dialect})")
            reference_source = bundle.reference_source
            if reference_source is None:
                return _unexpected("The fictional conveyor fixture has no reference program.")
            defect_source = bundle.defective_sources[DEFECT_ID]
            if archive is not None:
                try:
                    archive.mkdir(mode=0o700)
                except FileExistsError:
                    return _unexpected(f"Archive destination already exists; choose a new directory: {archive}")

            prefix = f"scenarios/{SCENARIO_ID}"
            a = engine.run_scenario(SCENARIO_ID, defect_source, DEFECT_ID, save_artifacts=archive is not None)
            _print_section(
                f"Step 1: defective candidate ({DEFECT_ID})", f"{prefix}/defective_examples/{DEFECT_ID}.st", a,
            )
            if not a.compilation_passed:
                return _unexpected("The defective example did not compile; this is not a virtual assertion failure.")
            if not (a.outcome == AcceptanceOutcome.REJECTED and a.total_cases == 7
                    and a.passed_cases == 5 and a.failed_cases == 2 and a.first_failure is not None):
                return _unexpected("The defective example did not yield the expected 5/7 assertion result.")

            b = engine.run_scenario(SCENARIO_ID, reference_source, "reference", save_artifacts=archive is not None)
            _print_section("Step 2: fixed reference implementation", f"{prefix}/reference.st", b)
            if not (b.compilation_passed and b.outcome == AcceptanceOutcome.ACCEPTED
                    and b.total_cases == b.passed_cases == 7):
                return _unexpected("The reference example did not compile and pass all seven virtual cases.")
            if a.scenario_sha256 != b.scenario_sha256:
                return _unexpected("The scenario changed between runs; no comparable demonstration pair.")

            if archive is not None:
                try:
                    _verify_workshop_pair(engine, a, b)
                except (OSError, ValueError):
                    return _unexpected(
                        "could not verify the saved workshop pair; check the two result.json files and saved traces"
                    )
    except (OSError, ValueError, KeyError) as exc:
        if archive is not None:
            return _unexpected("Could not complete the demonstration; check the sample files and archive destination.")
        return _unexpected(f"Could not complete the demonstration: {exc}")

    print("\nClosed-loop check: REJECTED -> ACCEPTED")
    if archive is not None:
        print(f"Archive directory: {archive}")
        print(f"Baseline run ID: {a.run_id}")
        print(f"Candidate run ID: {b.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
