"""Regression tests for the core review fixes (concurrency, truncation, quality, evidence)."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from plc_fat_gym.backends.base import (
    BackendAdapter,
    BackendExecutionResult,
    CompiledProgram,
    ExecutionRequest,
    ScanTraceRow,
    StimulusEvent,
)
from plc_fat_gym.backends.capabilities import BackendCapabilities
from plc_fat_gym.core.engine import AcceptanceEngine
from plc_fat_gym.core.session import ExecutionLimits
from plc_fat_gym.scenarios import (
    DefectsManifest,
    DefectSampleSpec,
    ScenarioBundle,
    ScenarioLoader,
)
from plc_fat_gym.scenarios.schema import ScenarioSpec, ScenarioTestSuite
from plc_fat_gym.verification.assertions import (
    AcceptanceOutcome,
    AssertionEngine,
    ScenarioRunReport,
    TestCaseResult,
    Verdict,
)
from plc_fat_gym.verification.test_quality import (
    DefectCategory,
    TestQualityEngine,
)

SOURCE = "PROGRAM Candidate\nVAR\nEND_VAR\nEND_PROGRAM\n"


class FakeBackend(BackendAdapter):
    """Thread-unsafe-by-design adapter used to detect interleaved use."""

    def __init__(
        self,
        rows: list[ScanTraceRow] | None = None,
        *,
        sleep: float = 0.0,
        fail_compile: bool = False,
        compile_error: Exception | None = None,
    ) -> None:
        self.rows = list(rows or [])
        self.sleep = sleep
        self.fail_compile = fail_compile
        self.compile_error = compile_error
        self.compile_calls = 0
        self.execute_calls = 0
        self._busy = False
        self._lock = threading.Lock()

    # -- overlap detection -------------------------------------------------
    def _enter(self) -> None:
        with self._lock:
            if self._busy:
                raise RuntimeError("concurrent use of the fake backend detected")
            self._busy = True
        if self.sleep:
            time.sleep(self.sleep)

    def _exit(self) -> None:
        with self._lock:
            self._busy = False

    def capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            backend_name="fake",
            backend_version="0.0.0",
            available=True,
            dialect="fake",
        )

    def validate(self, source_code, inputs=None, outputs=None):
        from plc_fat_gym.backends.base import ValidationResult

        return ValidationResult(
            ok=True, backend_name="fake", backend_version="0.0.0", diagnostics=[]
        )

    def compile(self, source_code, program_id="candidate", inputs=None, outputs=None):
        self._enter()
        try:
            self.compile_calls += 1
            if self.compile_error is not None:
                raise self.compile_error
            if self.fail_compile:
                return CompiledProgram(
                    ok=False,
                    program_id=program_id,
                    source_code=source_code,
                    source_sha256="0" * 64,
                    backend_name="fake",
                    backend_version="0.0.0",
                    diagnostics=[],
                )
            return CompiledProgram(
                ok=True,
                program_id=program_id,
                source_code=source_code,
                source_sha256="0" * 64,
                backend_name="fake",
                backend_version="0.0.0",
                diagnostics=[],
            )
        finally:
            self._exit()

    def reset(self) -> None:
        self._enter()
        try:
            pass
        finally:
            self._exit()

    def execute(self, compiled, request: ExecutionRequest) -> BackendExecutionResult:
        self._enter()
        try:
            self.execute_calls += 1
            return BackendExecutionResult(
                status="OK",
                termination_reason="completed",
                backend_name="fake",
                backend_version="0.0.0",
                scan_interval_ms=request.scan_interval_ms,
                completed_scans=request.total_scans,
                trace=list(self.rows),
                diagnostics=[],
            )
        finally:
            self._exit()

    def read_trace(self, start_scan=0, end_scan=None):
        return []

    def close(self) -> None:
        pass


def make_engine(tmp_path: Path, backend: BackendAdapter, limits=None) -> AcceptanceEngine:
    engine = AcceptanceEngine(artifacts_dir=tmp_path, limits=limits)
    engine._backends["fake"] = backend
    return engine


def _trace_row(scan: int, *, blob_size: int = 0) -> ScanTraceRow:
    internals: dict[str, Any] = {}
    if blob_size:
        internals["blob"] = "x" * blob_size
    return ScanTraceRow(
        scan=scan,
        timestamp_ms=scan * 10,
        inputs={},
        outputs={},
        internals=internals,
    )


# ---------------------------------------------------------------- H-1 concurrency


def test_concurrent_runs_do_not_interleave_backend_operations(tmp_path: Path) -> None:
    backend = FakeBackend(sleep=0.01)
    engine = make_engine(tmp_path, backend)
    barriers = [threading.Barrier(2) for _ in range(6)]
    errors: list[BaseException] = []

    def worker(round_index: int) -> None:
        barrier = barriers[round_index]
        barrier.wait()
        try:
            engine.run_scenario(
                "motor_start_stop_001",
                SOURCE,
                backend="fake",
                test_case_ids=["tc01_initial_state"],
                save_artifacts=False,
            )
        except BaseException as exc:  # noqa: BLE001 - collected for the assertion
            errors.append(exc)

    for round_index in range(len(barriers)):
        threads = [
            threading.Thread(target=worker, args=(round_index,)),
            threading.Thread(target=worker, args=(round_index,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    assert errors == [], f"concurrent run raised: {errors!r}"
    # 6 rounds x 2 threads, each run compiles once and executes one case.
    assert backend.compile_calls == 12
    assert backend.execute_calls == 12


# -------------------------------------------------------------- H-2 trace limits


def test_trace_limit_produces_structured_report_and_no_partial_files(tmp_path: Path) -> None:
    backend = FakeBackend(rows=[_trace_row(0, blob_size=700), _trace_row(1, blob_size=700)])
    limits = ExecutionLimits(max_trace_bytes=1024)
    engine = make_engine(tmp_path, backend, limits=limits)

    report = engine.run_scenario(
        "motor_start_stop_001",
        SOURCE,
        backend="fake",
        test_case_ids=["tc01_initial_state"],
        save_artifacts=True,
    )

    assert report.outcome == AcceptanceOutcome.ERROR
    assert report.termination_reason == "trace_limit_exceeded"
    assert report.trace_path is None
    assert report.artifact_dir is not None
    assert any(d.code == "FAT_TRACE_LIMIT" for d in report.run_diagnostics)
    for result in report.test_results:
        assert result.trace_path is None
        assert any(d.code == "FAT_TRACE_LIMIT" for d in result.diagnostics)

    run_dir = Path(report.artifact_dir)
    assert (run_dir / "result.json").is_file()
    assert not (run_dir / "trace.jsonl").exists()
    traces_dir = run_dir / "traces"
    assert not traces_dir.exists() or list(traces_dir.iterdir()) == []
    assert list(run_dir.glob("**/*.tmp")) == []

    reloaded = engine.get_test_results(report.run_id)
    assert reloaded.outcome == AcceptanceOutcome.ERROR
    assert reloaded.termination_reason == "trace_limit_exceeded"


def test_combined_trace_limit_rolls_back_per_case_files(tmp_path: Path) -> None:
    # Each case alone fits (one row), but the two cases together exceed the budget.
    backend = FakeBackend(rows=[_trace_row(0, blob_size=500)])
    limits = ExecutionLimits(max_trace_bytes=1024)
    engine = make_engine(tmp_path, backend, limits=limits)

    report = engine.run_scenario(
        "motor_start_stop_001",
        SOURCE,
        backend="fake",
        test_case_ids=["tc01_initial_state", "tc02_start_latch_hold"],
        save_artifacts=True,
    )

    assert report.outcome == AcceptanceOutcome.ERROR
    assert report.termination_reason == "trace_limit_exceeded"
    assert len(report.test_results) == 2
    run_dir = Path(report.artifact_dir or "")
    traces_dir = run_dir / "traces"
    assert not traces_dir.exists() or list(traces_dir.iterdir()) == []
    assert not (run_dir / "trace.jsonl").exists()
    assert (run_dir / "result.json").is_file()


# -------------------------------------------------------------- H-3 truncation


@pytest.fixture(scope="module")
def motor_bundle() -> ScenarioBundle:
    return ScenarioLoader().load_scenario("motor_start_stop_001")


def _rows_for_first_case(bundle: ScenarioBundle) -> list[ScanTraceRow]:
    case = bundle.tests.test_cases[0]
    interval = bundle.spec.environment.scan_interval_ms
    rows: list[ScanTraceRow] = []
    for step in case.steps:
        if step.expect:
            rows.append(
                ScanTraceRow(
                    scan=step.scan,
                    timestamp_ms=step.scan * interval,
                    inputs={},
                    outputs=dict(step.expect),
                    internals={},
                )
            )
    return rows


def test_truncated_trace_cannot_be_accepted(motor_bundle: ScenarioBundle) -> None:
    case = motor_bundle.tests.test_cases[0]
    rows = _rows_for_first_case(motor_bundle)
    exec_result = BackendExecutionResult(
        status="OK",
        termination_reason="completed",
        backend_name="fake",
        backend_version="0.0.0",
        scan_interval_ms=10,
        completed_scans=len(rows),
        trace=rows,
        diagnostics=[],
        truncated=True,
    )
    result = AssertionEngine.evaluate_case(motor_bundle.spec, case, exec_result)
    assert result.verdict == Verdict.ERROR
    assert result.truncated is True
    assert result.first_failure is not None
    assert result.first_failure.var_type == "TRACE"
    assert AssertionEngine.aggregate_outcome(True, [result]) == AcceptanceOutcome.ERROR

    # Even a clean-looking PASS case must not hide a truncated sibling.
    passing = TestCaseResult(test_case_id="tc_pass", verdict=Verdict.PASS)
    assert (
        AssertionEngine.aggregate_outcome(True, [passing, result])
        == AcceptanceOutcome.ERROR
    )


def test_untruncated_matching_trace_still_passes(motor_bundle: ScenarioBundle) -> None:
    case = motor_bundle.tests.test_cases[0]
    rows = _rows_for_first_case(motor_bundle)
    exec_result = BackendExecutionResult(
        status="OK",
        termination_reason="completed",
        backend_name="fake",
        backend_version="0.0.0",
        scan_interval_ms=10,
        completed_scans=len(rows),
        trace=rows,
        diagnostics=[],
    )
    result = AssertionEngine.evaluate_case(motor_bundle.spec, case, exec_result)
    assert result.verdict == Verdict.PASS
    assert result.truncated is False


# ------------------------------------------------------------- test_quality fixes


def _make_report(
    program_id: str,
    outcome: AcceptanceOutcome,
    *,
    compilation_passed: bool = True,
    results: list[TestCaseResult] | None = None,
) -> ScenarioRunReport:
    results = results or []
    return ScenarioRunReport(
        run_id=f"run_{program_id}",
        created_at="2026-01-01T00:00:00Z",
        scenario_id="motor_start_stop_001",
        scenario_name="Motor",
        scenario_version="1.0",
        scenario_sha256="a" * 64,
        program_id=program_id,
        program_sha256="b" * 64,
        backend_name="fake",
        backend_version="1.0.0",
        scan_interval_ms=10,
        seed=42,
        compilation_passed=compilation_passed,
        compile_diagnostics=[],
        total_cases=len(results),
        passed_cases=sum(1 for r in results if r.verdict == Verdict.PASS),
        failed_cases=sum(1 for r in results if r.verdict == Verdict.FAIL),
        error_cases=sum(1 for r in results if r.verdict == Verdict.ERROR),
        unsupported_cases=sum(1 for r in results if r.verdict == Verdict.UNSUPPORTED),
        inconclusive_cases=sum(
            1 for r in results if r.verdict == Verdict.INCONCLUSIVE
        ),
        outcome=outcome,
        termination_reason="completed",
        first_failure=None,
        test_results=results,
    )


class FakeQualityEngine:
    def __init__(self, bundle: ScenarioBundle, reports: dict[str, ScenarioRunReport]):
        self.bundle = bundle
        self.reports = reports
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_scenario(self, scenario_id: str) -> ScenarioBundle:
        assert scenario_id == "motor_start_stop_001"
        return self.bundle

    def run_scenario(self, scenario_id: str, source_code: str, **kwargs: Any):
        program_id = kwargs.get("program_id", "candidate")
        self.calls.append((program_id, kwargs))
        return self.reports[program_id]

    def list_backends(self):
        return []


def _bundle_with_defects(base: ScenarioBundle, ids_and_categories) -> ScenarioBundle:
    defects = [
        DefectSampleSpec(id=defect_id, file=f"{defect_id}.st", name=defect_id, category=category)
        for defect_id, category in ids_and_categories
    ]
    return ScenarioBundle(
        spec=base.spec,
        tests=base.tests,
        scenario_dir="in-memory",
        scenario_sha256=base.scenario_sha256,
        reference_source="reference source",
        defects_manifest=DefectsManifest(defects=defects),
        defective_sources={d.id: f"source for {d.id}" for d in defects},
    )


def test_test_quality_observes_candidates_instead_of_trusting_declarations(
    motor_bundle: ScenarioBundle,
) -> None:
    bundle = _bundle_with_defects(
        motor_bundle,
        [
            ("eq_rej", "equivalent_mutant"),
            ("eq_acc", "equivalent_mutant"),
            ("comp_ok_rej", "compile_error"),
            ("compile_fail", "valid_non_equivalent"),
        ],
    )
    failing = TestCaseResult(test_case_id="tc01_initial_state", verdict=Verdict.FAIL)
    passing = TestCaseResult(test_case_id="tc01_initial_state", verdict=Verdict.PASS)
    engine = FakeQualityEngine(
        bundle,
        {
            "reference": _make_report("reference", AcceptanceOutcome.ACCEPTED, results=[passing]),
            "eq_rej": _make_report("eq_rej", AcceptanceOutcome.REJECTED, results=[failing]),
            "eq_acc": _make_report("eq_acc", AcceptanceOutcome.ACCEPTED, results=[passing]),
            "comp_ok_rej": _make_report(
                "comp_ok_rej", AcceptanceOutcome.REJECTED, results=[failing]
            ),
            "compile_fail": _make_report(
                "compile_fail",
                AcceptanceOutcome.REJECTED,
                compilation_passed=False,
                results=[],
            ),
        },
    )

    report = TestQualityEngine.evaluate(engine, "motor_start_stop_001", backend="fake", seed=7)

    items = {item.sample_id: item for item in report.items}
    assert items["eq_rej"].declared_category == DefectCategory.EQUIVALENT_MUTANT
    assert items["eq_rej"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert items["eq_rej"].detected is True
    assert items["eq_rej"].declaration_matches_observation is False
    assert items["eq_rej"].failing_test_cases == ["tc01_initial_state"]
    assert items["eq_rej"].observed_case_ids == ["tc01_initial_state"]
    assert items["eq_rej"].outcome == AcceptanceOutcome.REJECTED

    assert items["eq_acc"].observed_category == DefectCategory.EQUIVALENT_MUTANT
    assert items["eq_acc"].detected is False
    assert items["eq_acc"].declaration_matches_observation is True

    assert items["comp_ok_rej"].observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert items["comp_ok_rej"].detected is True

    assert items["compile_fail"].observed_category == DefectCategory.COMPILE_ERROR
    assert items["compile_fail"].detected is False

    assert report.valid_non_equivalent_count == 2
    assert report.detected_count == 2
    assert report.missed_count == 0
    assert report.missed_sample_ids == []
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 1
    assert report.detection_rate == 1.0
    assert report.detection_rate_pct == 100.0
    assert report.backend_version == "1.0.0"
    # reference + four defects, all with artifacts disabled.
    assert [call[0] for call in engine.calls] == [
        "reference",
        "eq_rej",
        "eq_acc",
        "comp_ok_rej",
        "compile_fail",
    ]
    assert all(call[1]["save_artifacts"] is False for call in engine.calls)


def test_test_quality_without_reference_or_defects_works(
    motor_bundle: ScenarioBundle,
) -> None:
    bundle = ScenarioBundle(
        spec=motor_bundle.spec,
        tests=motor_bundle.tests,
        scenario_dir="in-memory",
        scenario_sha256=motor_bundle.scenario_sha256,
        reference_source=None,
        defects_manifest=DefectsManifest(defects=[]),
        defective_sources={},
    )
    engine = FakeQualityEngine(bundle, {})

    report = TestQualityEngine.evaluate(engine, "motor_start_stop_001", backend="fake")

    assert report.total_samples == 0
    assert report.reference_outcome is None
    assert report.detection_rate is None
    assert report.items == []
    assert engine.calls == []


# ---------------------------------------------------- evidence integrity (get_trace)


def _run_with_rows(tmp_path: Path, scenario_id: str = "motor_start_stop_001"):
    backend = FakeBackend(rows=[_trace_row(0, blob_size=20)])
    engine = make_engine(tmp_path, backend)
    report = engine.run_scenario(
        scenario_id, SOURCE, backend="fake", save_artifacts=True
    )
    return engine, report


def test_get_trace_reports_sha256_mismatch(tmp_path: Path) -> None:
    engine, report = _run_with_rows(tmp_path)
    case_id = report.test_results[0].test_case_id
    case_path = Path(report.artifact_dir or "") / "traces" / f"{case_id}.jsonl"
    assert case_path.is_file()
    case_path.write_text(
        case_path.read_text(encoding="utf-8")
        + case_path.read_text(encoding="utf-8").splitlines()[0]
        + "\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="trace_sha256 mismatch"):
        engine.get_trace(report.run_id, test_case_id=case_id)
    with pytest.raises(ValueError, match="trace_sha256 mismatch"):
        engine.get_trace(report.run_id)


def test_get_trace_reports_known_case_rows_missing_from_aggregate(tmp_path: Path) -> None:
    engine, report = _run_with_rows(tmp_path)
    run_dir = Path(report.artifact_dir or "")
    case_id = report.test_results[0].test_case_id
    aggregate = run_dir / "trace.jsonl"
    assert aggregate.is_file()
    kept = [
        line
        for line in aggregate.read_text(encoding="utf-8").splitlines()
        if json.loads(line).get("test_case_id") != case_id
    ]
    aggregate.write_text("\n".join(kept) + ("\n" if kept else ""), encoding="utf-8")
    (run_dir / "traces" / f"{case_id}.jsonl").unlink()

    with pytest.raises(ValueError, match="has no rows"):
        engine.get_trace(report.run_id, test_case_id=case_id)


def test_compare_runs_rejects_different_scenarios(tmp_path: Path) -> None:
    engine = make_engine(tmp_path, FakeBackend(rows=[_trace_row(0, blob_size=10)]))
    motor = engine.run_scenario(
        "motor_start_stop_001", SOURCE, backend="fake", save_artifacts=True
    )
    traffic = engine.run_scenario(
        "traffic_light_003", SOURCE, backend="fake", save_artifacts=True
    )

    with pytest.raises(ValueError, match="different scenarios"):
        engine.compare_runs(motor.run_id, traffic.run_id)


# ------------------------------------------------------- scan-interval contract


def test_unsupported_scan_interval_is_rejected_before_compile(tmp_path: Path) -> None:
    backend = FakeBackend()
    engine = make_engine(tmp_path, backend)

    ok_report = engine.run_scenario(
        "traffic_light_003", SOURCE, backend="fake", save_artifacts=False
    )
    assert ok_report.scenario_id == "traffic_light_003"
    compile_calls = backend.compile_calls

    with pytest.raises(ValueError, match="not supported by scenario"):
        engine.run_scenario(
            "traffic_light_003",
            SOURCE,
            backend="fake",
            scan_interval_ms=20,
            save_artifacts=False,
        )
    assert backend.compile_calls == compile_calls


# --------------------------------------------------------- compile/validate guards


def test_compile_program_converts_backend_exception_to_result(tmp_path: Path) -> None:
    backend = FakeBackend()
    backend.compile_error = RuntimeError("compiler exploded")
    engine = make_engine(tmp_path, backend)

    compiled = engine.compile_program(SOURCE, backend="fake")
    assert compiled.ok is False
    assert compiled.backend_version == "unavailable"
    assert any(d.code == "BACKEND_EXCEPTION" for d in compiled.diagnostics)

    validated = engine.validate_program(SOURCE, backend="fake")
    assert validated.ok is True  # validate() itself is healthy; only compile explodes
