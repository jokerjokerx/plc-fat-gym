#!/usr/bin/env python3
"""PLC-FAT-Gym minimal closed-loop acceptance demo on the real IronPLC backend.

Flow:
  1. Submit the defective program ``missing_sensor_fault_handler.st`` for
     scenario ``conveyor_sorting_001`` -> all test cases run on IronPLC ->
     5/7 PASS, Result: REJECTED, with the first failing scan/signal shown.
  2. Submit the fixed ``reference.st`` -> all test cases run on IronPLC ->
     7/7 PASS, Result: ACCEPTED.

Run from the project root:
    uv run python examples/minimal_fat_demo.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from plc_fat_gym.backends import get_backend  # noqa: E402
from plc_fat_gym.backends.base import (  # noqa: E402
    BackendAdapter,
    CompiledProgram,
    ExecutionRequest,
    IOVarSpec,
    StimulusEvent,
)
from plc_fat_gym.scenarios.loader import ScenarioLoader  # noqa: E402
from plc_fat_gym.scenarios.schema import ScenarioBundle, ScenarioSpec, TestCaseSpec  # noqa: E402

SCENARIO_ID = "conveyor_sorting_001"
DEFECT_ID = "missing_sensor_fault_handler"


@dataclass
class CaseOutcome:
    case_id: str
    passed: bool
    first_fail: str | None = None


@dataclass
class EvaluationReport:
    program: Path
    compiled: bool
    compile_message: str
    cases: list[CaseOutcome]
    passed: int
    total: int
    first_failure: str | None

    @property
    def accepted(self) -> bool:
        return self.compiled and self.total > 0 and self.passed == self.total

    @property
    def verdict(self) -> str:
        return "ACCEPTED" if self.accepted else "REJECTED"


def _io_specs(items: dict[str, Any]) -> dict[str, IOVarSpec]:
    return {
        name: IOVarSpec(name=name, var_type=item.type, initial=item.initial)
        for name, item in items.items()
    }


def _configure_stdio() -> None:
    """Make console output printable on legacy Windows consoles and CI pipes."""

    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not encoding or not callable(reconfigure):
            continue
        normalised = encoding.lower().replace("-", "").replace("_", "")
        if normalised == "utf8":
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            # Capture objects and replaced streams may not support reconfiguration.
            pass


def _run_case(
    backend: BackendAdapter,
    compiled: CompiledProgram,
    spec: ScenarioSpec,
    case: TestCaseSpec,
    inputs: dict[str, IOVarSpec],
    outputs: dict[str, IOVarSpec],
) -> CaseOutcome:
    request = ExecutionRequest(
        scan_interval_ms=case.scan_interval_ms or spec.environment.scan_interval_ms,
        total_scans=case.effective_total_scans(),
        inputs=inputs,
        outputs=outputs,
        stimulus=[
            StimulusEvent(scan=step.scan, set_values=dict(step.set))
            for step in case.steps
            if step.set
        ],
        seed=42,
        timeout_seconds=15.0,
    )
    backend.reset()
    result = backend.execute(compiled, request)
    if result.status != "OK":
        detail = "; ".join(d.message for d in result.diagnostics) or result.termination_reason
        return CaseOutcome(case.id, False, f"execution {result.status}: {detail}")
    if result.completed_scans != request.total_scans or len(result.trace) != request.total_scans:
        return CaseOutcome(
            case.id,
            False,
            f"expected {request.total_scans} scans, completed {result.completed_scans}, trace {len(result.trace)}",
        )

    rows = {row.scan: row for row in result.trace}
    for step in case.steps:
        if not step.expect:
            continue
        row = rows.get(step.scan)
        if row is None:
            return CaseOutcome(case.id, False, f"scan {step.scan}: trace row missing")
        for signal, expected in step.expect.items():
            actual = row.outputs.get(signal)
            same_type = type(actual) is type(expected)
            if not same_type or actual != expected:
                return CaseOutcome(
                    case.id,
                    False,
                    f"scan {step.scan}: {signal} expected {expected!r}, got {actual!r}",
                )
    return CaseOutcome(case.id, True)


def evaluate_program(
    backend: BackendAdapter,
    bundle: ScenarioBundle,
    source_path: Path,
) -> EvaluationReport:
    spec = bundle.spec
    tests = bundle.tests
    source = source_path.read_text(encoding="utf-8")
    inputs = _io_specs(spec.inputs)
    outputs = _io_specs(spec.outputs)

    compiled = backend.compile(source, f"{spec.id}_demo", inputs=inputs, outputs=outputs)
    if not compiled.ok:
        diag = "; ".join(
            f"{d.code or 'ERROR'} line {d.line}: {d.message}" for d in compiled.diagnostics
        )
        return EvaluationReport(source_path, False, diag, [], 0, len(tests.test_cases), diag)

    outcomes: list[CaseOutcome] = []
    for case in tests.test_cases:
        outcomes.append(_run_case(backend, compiled, spec, case, inputs, outputs))

    passed = sum(1 for outcome in outcomes if outcome.passed)
    first_failure = next(
        (
            f"{outcome.case_id} @ {outcome.first_fail}"
            for outcome in outcomes
            if not outcome.passed and outcome.first_fail
        ),
        None,
    )
    return EvaluationReport(
        program=source_path,
        compiled=True,
        compile_message="OK",
        cases=outcomes,
        passed=passed,
        total=len(outcomes),
        first_failure=first_failure,
    )


def print_section(title: str, report: EvaluationReport) -> None:
    rel_path = report.program.relative_to(ROOT).as_posix()
    print(f"\n=== {title} ===")
    print(f"Program: {rel_path}")
    if not report.compiled:
        print(f"Compile: FAILED ({report.compile_message})")
    for outcome in report.cases:
        mark = "PASS" if outcome.passed else "FAIL"
        suffix = f"  <- {outcome.first_fail}" if not outcome.passed else ""
        print(f"  [{mark}] {outcome.case_id}{suffix}")
    if report.compiled:
        print(f"{report.passed}/{report.total} PASS")
    print(f"Result: {report.verdict}")
    if not report.accepted and report.first_failure:
        print(f"First failure: {report.first_failure}")


def main() -> int:
    _configure_stdio()
    scenario_dir = ROOT / "scenarios" / SCENARIO_ID
    loader = ScenarioLoader(ROOT / "scenarios")
    bundle = loader.load_scenario(SCENARIO_ID)
    defect_path = scenario_dir / "defective_examples" / f"{DEFECT_ID}.st"
    reference_path = scenario_dir / "reference.st"

    print("PLC-FAT-Gym minimal closed-loop FAT demo")
    print(f"Scenario: {bundle.spec.id} - {bundle.spec.name}")
    print(f"Suite   : {len(bundle.tests.test_cases)} acceptance test cases")

    with get_backend("ironplc") as backend:
        caps = backend.capabilities()
        print(f"Backend : real {caps.backend_name} {caps.backend_version} ({caps.dialect})")
        defective = evaluate_program(backend, bundle, defect_path)
        print_section("Step 1: defective candidate (missing_sensor_fault_handler)", defective)
        reference = evaluate_program(backend, bundle, reference_path)
        print_section("Step 2: fixed reference implementation", reference)

    closed_loop_ok = defective.verdict == "REJECTED" and reference.verdict == "ACCEPTED"
    print("\nClosed-loop check: REJECTED -> ACCEPTED" if closed_loop_ok else "\nClosed-loop check: UNEXPECTED RESULT")
    return 0 if closed_loop_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
