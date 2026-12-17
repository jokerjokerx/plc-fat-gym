"""Acceptance engine: scenario loading, real backend execution, artifacts and reports.

The engine is the fully decoupled core facade used by the CLI and MCP layers.
It never imports any MCP protocol code; execution goes through the
:class:`plc_fat_gym.backends.base.BackendAdapter` contract only.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ..backends import (
    BackendCapabilities,
    get_backend,
    list_backends as _list_backends,
)
from ..backends.base import (
    BackendAdapter,
    BackendExecutionResult,
    CompiledProgram,
    Diagnostic,
    ExecutionRequest,
    ScanTraceRow,
    ValidationResult,
)
from ..scenarios import (
    ScenarioBundle,
    ScenarioLoader,
    ScenarioSummary,
)
from ..trace import (
    TraceLimitExceededError,
    TraceRecorder,
    TraceReplay,
)
from ..verification.assertions import (
    AcceptanceOutcome,
    AssertionEngine,
    AssertionFailure,
    ScenarioRunReport,
    TestCaseResult,
    Verdict,
)
from ..verification.regression import RegressionEngine, RegressionReport
from ..verification.test_quality import TestQualityEngine, TestQualityReport
from .clock import VirtualClock
from .io_mapping import IOMapper
from .session import (
    ExecutionLimits,
    RunSession,
    SandboxViolationError,
    compute_sha256,
    resolve_within_root,
    validate_safe_filename,
    validate_safe_identifier,
    validate_source_size,
)


class SuiteRunItem(BaseModel):
    """One candidate program to run against a scenario inside a suite."""

    scenario_id: str
    source_code: str
    program_id: str = "candidate"


class SuiteRunReport(BaseModel):
    """Aggregated report for a multi-scenario suite run."""

    suite_id: str
    backend_name: str
    total_scenarios: int
    accepted_scenarios: int
    rejected_scenarios: int
    results: list[ScenarioRunReport] = Field(default_factory=list)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _new_identifier(prefix: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    token = uuid.uuid4().hex[:8]
    value = f"{prefix}_{stamp}_{token}"
    validate_safe_identifier(value, "identifier")
    return value


class AcceptanceEngine:
    """Scenario acceptance facade built on the real backend adapter."""

    def __init__(
        self,
        scenarios_dir: Path | str | None = None,
        artifacts_dir: Path | str | None = None,
        limits: ExecutionLimits | None = None,
    ) -> None:
        self._loader = ScenarioLoader(scenarios_dir)
        self._artifacts_dir = (
            Path(artifacts_dir) if artifacts_dir is not None else Path("artifacts")
        )
        self._limits = limits if limits is not None else ExecutionLimits()
        self._backends: dict[str, BackendAdapter] = {}

    # --------------------------------------------------------------- properties

    @property
    def scenarios_dir(self) -> Path:
        return self._loader.scenarios_dir

    @property
    def artifacts_dir(self) -> Path:
        return self._artifacts_dir

    @property
    def limits(self) -> ExecutionLimits:
        return self._limits

    # ---------------------------------------------------------------- lifecycle

    def close(self) -> None:
        """Close every cached backend adapter (idempotent)."""

        for backend in list(self._backends.values()):
            try:
                backend.close()
            except Exception:  # pragma: no cover - best-effort cleanup
                pass
        self._backends.clear()

    def __enter__(self) -> "AcceptanceEngine":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def __del__(self) -> None:  # pragma: no cover - GC-dependent cleanup
        try:
            self.close()
        except Exception:
            pass

    # ------------------------------------------------------------ scenario info

    def list_scenarios(self) -> list[ScenarioSummary]:
        """Return summaries of all scenarios under ``scenarios_dir``."""

        return self._loader.list_scenarios()

    def get_scenario(self, scenario_id: str) -> ScenarioBundle:
        """Load and validate one scenario bundle by id."""

        return self._loader.load_scenario(scenario_id)

    def get_io_schema(self, scenario_id: str) -> dict[str, Any]:
        """Return the scenario's I/O schema as JSON-serialisable plain data."""

        bundle = self.get_scenario(scenario_id)
        spec = bundle.spec
        return {
            "scenario_id": spec.id,
            "scan_interval_ms": spec.environment.scan_interval_ms,
            "duration_ms": spec.environment.duration_ms,
            "inputs": {
                name: io_spec.model_dump() for name, io_spec in spec.inputs.items()
            },
            "outputs": {
                name: io_spec.model_dump() for name, io_spec in spec.outputs.items()
            },
        }

    def list_backends(self) -> list[BackendCapabilities]:
        """Probe every registered backend and return capability descriptors."""

        return _list_backends()

    # ------------------------------------------------------------- backend glue

    def _get_backend(self, name: str = "ironplc") -> BackendAdapter:
        key = (name or "ironplc").strip().lower() or "ironplc"
        backend = self._backends.get(key)
        if backend is None:
            backend = get_backend(key)
            self._backends[key] = backend
        return backend

    @staticmethod
    def _validate_scan_interval(value: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("scan_interval_ms must be an integer")
        if value < 1 or value > 10000:
            raise ValueError("scan_interval_ms must be between 1 and 10000")
        return value

    # --------------------------------------------------------------- validation

    def validate_program(
        self,
        source_code: str,
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> ValidationResult:
        """Validate candidate ST source (optionally against a scenario's I/O)."""

        validate_source_size(source_code, self._limits)
        inputs = None
        outputs = None
        if scenario_id is not None:
            bundle = self._loader.load_scenario(scenario_id)
            inputs, outputs = IOMapper.to_backend_io(bundle.spec)

        adapter = self._get_backend(backend)
        try:
            return adapter.validate(source_code, inputs=inputs, outputs=outputs)
        except Exception as exc:  # pragma: no cover - backend crash fallback
            return ValidationResult(
                ok=False,
                backend_name=(backend or "ironplc").strip().lower() or "ironplc",
                backend_version="unavailable",
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        code="BACKEND_EXCEPTION",
                        message=f"backend validate failed: {exc}",
                    )
                ],
            )

    def compile_program(
        self,
        source_code: str,
        program_id: str = "candidate",
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> CompiledProgram:
        """Compile candidate ST source into a backend artifact."""

        validate_source_size(source_code, self._limits)
        validate_safe_identifier(program_id, "program_id")
        inputs = None
        outputs = None
        if scenario_id is not None:
            bundle = self._loader.load_scenario(scenario_id)
            inputs, outputs = IOMapper.to_backend_io(bundle.spec)

        adapter = self._get_backend(backend)
        return adapter.compile(
            source_code, program_id, inputs=inputs, outputs=outputs
        )

    # --------------------------------------------------------------- run_scenario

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
        """Compile and execute ``source_code`` against every test case of a scenario."""

        validate_source_size(source_code, self._limits)
        validate_safe_identifier(program_id, "program_id")
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("seed must be an integer")

        # Stage the candidate source inside an isolated per-run session first.
        with RunSession() as session:
            session.write_isolated_file("candidate.st", source_code)

        override_interval = (
            self._validate_scan_interval(scan_interval_ms)
            if scan_interval_ms is not None
            else None
        )

        bundle = self._loader.load_scenario(scenario_id)
        spec = bundle.spec
        default_interval = (
            override_interval
            if override_interval is not None
            else spec.environment.scan_interval_ms
        )
        program_sha256 = compute_sha256(source_code)
        run_id = _new_identifier(spec.id)
        created_at = _utc_now_iso()

        backend_key = (backend or "ironplc").strip().lower() or "ironplc"
        adapter = self._get_backend(backend)
        inputs, outputs = IOMapper.to_backend_io(spec)

        compiled: CompiledProgram | None = None
        compile_exception: Exception | None = None
        try:
            compiled = adapter.compile(
                source_code, program_id, inputs=inputs, outputs=outputs
            )
        except Exception as exc:  # pragma: no cover - backend crash fallback
            compile_exception = exc

        if compiled is None:
            backend_name = backend_key
            backend_version = "unavailable"
            compile_diagnostics = [
                Diagnostic(
                    severity="error",
                    code="BACKEND_EXCEPTION",
                    message=f"backend compile failed: {compile_exception}",
                )
            ]
        else:
            backend_name = compiled.backend_name or backend_key
            backend_version = compiled.backend_version or "unavailable"
            compile_diagnostics = list(compiled.diagnostics)

        compilation_passed = compiled is not None and compiled.ok

        run_dir: Path | None = (
            Path(self._artifacts_dir) / run_id if save_artifacts else None
        )
        result_json_path: Path | None = (
            run_dir / "result.json" if run_dir is not None else None
        )

        # ------------------------------------------------------ compile failed
        if not compilation_passed:
            report = ScenarioRunReport(
                run_id=run_id,
                created_at=created_at,
                scenario_id=spec.id,
                scenario_name=spec.name,
                scenario_version=spec.schema_version,
                scenario_sha256=bundle.scenario_sha256,
                program_id=program_id,
                program_sha256=program_sha256,
                backend_name=backend_name,
                backend_version=backend_version,
                scan_interval_ms=default_interval,
                seed=seed,
                compilation_passed=False,
                compile_diagnostics=compile_diagnostics,
                total_cases=0,
                passed_cases=0,
                failed_cases=0,
                error_cases=0,
                unsupported_cases=0,
                inconclusive_cases=0,
                outcome=AcceptanceOutcome.REJECTED,
                termination_reason="compile_failed",
                first_failure=None,
                test_results=[],
                artifact_dir=str(run_dir) if run_dir is not None else None,
                trace_path=None,
                result_json_path=(
                    str(result_json_path) if result_json_path is not None else None
                ),
            )
            if result_json_path is not None:
                self._write_result_json(report, result_json_path)
            return report

        assert compiled is not None

        # --------------------------------------------------------- test cases
        all_cases = list(bundle.tests.test_cases)
        if test_case_ids is not None:
            known_ids = {case.id for case in all_cases}
            unknown_ids = [cid for cid in test_case_ids if cid not in known_ids]
            if unknown_ids:
                raise ValueError(
                    "unknown test_case_id(s): " + ", ".join(str(cid) for cid in unknown_ids)
                )
            requested = set(test_case_ids)
            selected_cases = [case for case in all_cases if case.id in requested]
        else:
            selected_cases = all_cases

        recorder = TraceRecorder(max_trace_bytes=self._limits.max_trace_bytes)
        combined_rows: list[tuple[ScanTraceRow, str]] = []
        test_results: list[TestCaseResult] = []

        for case in selected_cases:
            validate_safe_identifier(case.id, "test_case_id")
            if override_interval is not None:
                case_interval = override_interval
            elif case.scan_interval_ms is not None:
                case_interval = self._validate_scan_interval(case.scan_interval_ms)
            else:
                case_interval = spec.environment.scan_interval_ms

            total_scans = case.effective_total_scans()

            limit_error: str | None = None
            try:
                VirtualClock(
                    scan_interval_ms=case_interval,
                    total_scans=total_scans,
                    limits=self._limits,
                )
            except ValueError as exc:
                limit_error = str(exc)

            if limit_error is not None:
                exec_result = BackendExecutionResult(
                    status="UNSUPPORTED",
                    termination_reason="limit_exceeded",
                    backend_name=backend_name,
                    backend_version=backend_version,
                    scan_interval_ms=case_interval,
                    completed_scans=0,
                    trace=[],
                    diagnostics=[
                        Diagnostic(
                            severity="error",
                            code="FAT_LIMIT",
                            message=limit_error,
                        )
                    ],
                )
            else:
                stimulus = IOMapper.steps_to_stimulus(case.steps)
                request = ExecutionRequest(
                    scan_interval_ms=case_interval,
                    total_scans=total_scans,
                    inputs=inputs,
                    outputs=outputs,
                    stimulus=stimulus,
                    seed=seed,
                    timeout_seconds=self._limits.wall_clock_timeout_s,
                )
                try:
                    adapter.reset()
                    exec_result = adapter.execute(compiled, request)
                except Exception as exc:  # pragma: no cover - backend crash fallback
                    exec_result = BackendExecutionResult(
                        status="RUNTIME_ERROR",
                        termination_reason="backend_exception",
                        backend_name=backend_name,
                        backend_version=backend_version,
                        scan_interval_ms=case_interval,
                        completed_scans=0,
                        trace=[],
                        diagnostics=[
                            Diagnostic(
                                severity="error",
                                code="BACKEND_EXCEPTION",
                                message=f"backend execute failed: {exc}",
                            )
                        ],
                    )

            rows = list(exec_result.trace)
            combined_rows.extend((row, case.id) for row in rows)

            case_trace_path: Path | None = None
            if run_dir is not None:
                filename = validate_safe_filename(f"{case.id}.jsonl")
                case_trace_path = run_dir / "traces" / filename
                trace_sha256, _ = recorder.write_jsonl(
                    case_trace_path, rows, test_case_id=case.id
                )
            else:
                trace_sha256 = self._canonical_trace_sha256(rows, case.id)

            test_results.append(
                AssertionEngine.evaluate_case(
                    spec,
                    case,
                    exec_result,
                    trace_path=str(case_trace_path) if case_trace_path is not None else None,
                    trace_sha256=trace_sha256,
                )
            )

        trace_path: Path | None = None
        if run_dir is not None:
            trace_path = run_dir / "trace.jsonl"
            self._write_combined_trace(
                trace_path, combined_rows, self._limits.max_trace_bytes
            )

        passed_cases = sum(1 for r in test_results if r.verdict == Verdict.PASS)
        failed_cases = sum(1 for r in test_results if r.verdict == Verdict.FAIL)
        error_cases = sum(1 for r in test_results if r.verdict == Verdict.ERROR)
        unsupported_cases = sum(
            1 for r in test_results if r.verdict == Verdict.UNSUPPORTED
        )
        inconclusive_cases = sum(
            1 for r in test_results if r.verdict == Verdict.INCONCLUSIVE
        )

        outcome = AssertionEngine.aggregate_outcome(True, test_results)
        termination_reason = self._termination_reason(outcome, test_results)
        first_failure: AssertionFailure | None = next(
            (r.first_failure for r in test_results if r.first_failure is not None),
            None,
        )

        report = ScenarioRunReport(
            run_id=run_id,
            created_at=created_at,
            scenario_id=spec.id,
            scenario_name=spec.name,
            scenario_version=spec.schema_version,
            scenario_sha256=bundle.scenario_sha256,
            program_id=program_id,
            program_sha256=program_sha256,
            backend_name=backend_name,
            backend_version=backend_version,
            scan_interval_ms=default_interval,
            seed=seed,
            compilation_passed=True,
            compile_diagnostics=compile_diagnostics,
            total_cases=len(test_results),
            passed_cases=passed_cases,
            failed_cases=failed_cases,
            error_cases=error_cases,
            unsupported_cases=unsupported_cases,
            inconclusive_cases=inconclusive_cases,
            outcome=outcome,
            termination_reason=termination_reason,
            first_failure=first_failure,
            test_results=test_results,
            artifact_dir=str(run_dir) if run_dir is not None else None,
            trace_path=str(trace_path) if trace_path is not None else None,
            result_json_path=(
                str(result_json_path) if result_json_path is not None else None
            ),
        )

        if result_json_path is not None:
            self._write_result_json(report, result_json_path)
        return report

    # -------------------------------------------------------------------- suite

    def run_suite(
        self,
        items: list[SuiteRunItem],
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
        save_artifacts: bool = True,
    ) -> SuiteRunReport:
        """Run multiple (scenario, program) pairs and aggregate outcomes."""

        suite_id = _new_identifier("suite")
        results: list[ScenarioRunReport] = []
        for item in items:
            results.append(
                self.run_scenario(
                    item.scenario_id,
                    item.source_code,
                    program_id=item.program_id,
                    backend=backend,
                    scan_interval_ms=scan_interval_ms,
                    seed=seed,
                    save_artifacts=save_artifacts,
                )
            )

        accepted = sum(
            1 for r in results if r.outcome == AcceptanceOutcome.ACCEPTED
        )
        rejected = sum(
            1 for r in results if r.outcome == AcceptanceOutcome.REJECTED
        )
        backend_name = (
            results[0].backend_name
            if results
            else ((backend or "ironplc").strip().lower() or "ironplc")
        )
        return SuiteRunReport(
            suite_id=suite_id,
            backend_name=backend_name,
            total_scenarios=len(results),
            accepted_scenarios=accepted,
            rejected_scenarios=rejected,
            results=results,
        )

    # --------------------------------------------------------------- artifacts

    def get_test_results(self, run_id: str) -> ScenarioRunReport:
        """Reload a persisted ``result.json`` for one run (path-safe)."""

        validate_safe_identifier(run_id, "run_id")
        root = Path(self._artifacts_dir)
        run_dir = resolve_within_root(root, run_id)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"run {run_id!r} not found under {root}")
        result_path = resolve_within_root(run_dir, "result.json")
        if not result_path.is_file():
            raise FileNotFoundError(
                f"result.json for run {run_id!r} not found at {result_path}"
            )
        return ScenarioRunReport.model_validate_json(
            result_path.read_text(encoding="utf-8")
        )

    def get_trace(
        self,
        run_id: str,
        test_case_id: str | None = None,
        start_scan: int = 0,
        end_scan: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return trace rows (optionally one test case / scan range) as dicts."""

        validate_safe_identifier(run_id, "run_id")
        root = Path(self._artifacts_dir)
        run_dir = resolve_within_root(root, run_id)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"run {run_id!r} not found under {root}")

        if test_case_id is not None:
            validate_safe_identifier(test_case_id, "test_case_id")
            case_path = resolve_within_root(run_dir, f"traces/{test_case_id}.jsonl")
            if case_path.is_file():
                rows = TraceRecorder.read_jsonl(case_path)
            else:
                aggregate = resolve_within_root(run_dir, "trace.jsonl")
                if not aggregate.is_file():
                    raise FileNotFoundError(
                        f"trace for test case {test_case_id!r} not found in run {run_id!r}"
                    )
                rows = TraceRecorder.read_jsonl(aggregate, test_case_id=test_case_id)
        else:
            aggregate_path = resolve_within_root(run_dir, "trace.jsonl")
            if not aggregate_path.is_file():
                raise FileNotFoundError(
                    f"trace.jsonl not found for run {run_id!r}"
                )
            rows = TraceRecorder.read_jsonl(aggregate_path)

        sliced = TraceReplay.slice_trace(rows, start_scan, end_scan)
        return [row.model_dump() for row in sliced]

    def compare_runs(self, run_id_a: str, run_id_b: str) -> RegressionReport:
        """Compare two persisted runs (A = baseline, B = candidate)."""

        report_a = self.get_test_results(run_id_a)
        report_b = self.get_test_results(run_id_b)
        traces_a = self._load_run_traces(run_id_a, report_a)
        traces_b = self._load_run_traces(run_id_b, report_b)
        return RegressionEngine.compare(
            report_a, report_b, traces_a=traces_a, traces_b=traces_b
        )

    def evaluate_test_quality(
        self,
        scenario_id: str,
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> TestQualityReport:
        """Evaluate reference + defective samples with the strict detection rate."""

        return TestQualityEngine.evaluate(
            self,
            scenario_id,
            backend=backend,
            scan_interval_ms=scan_interval_ms,
            seed=seed,
        )

    # ------------------------------------------------------------ internal I/O

    def _load_run_traces(
        self, run_id: str, report: ScenarioRunReport
    ) -> dict[str, list[ScanTraceRow]]:
        root = Path(self._artifacts_dir)
        run_dir = resolve_within_root(root, run_id)
        traces: dict[str, list[ScanTraceRow]] = {}
        if not run_dir.is_dir():
            return traces

        aggregate_path: Path | None = None
        for result in report.test_results:
            case_id = result.test_case_id
            try:
                validate_safe_identifier(case_id, "test_case_id")
                case_path = resolve_within_root(run_dir, f"traces/{case_id}.jsonl")
            except SandboxViolationError:
                continue

            rows: list[ScanTraceRow] | None = None
            if case_path.is_file():
                try:
                    rows = TraceRecorder.read_jsonl(case_path, test_case_id=case_id)
                except Exception:
                    rows = None
            if rows is None:
                if aggregate_path is None:
                    try:
                        candidate = resolve_within_root(run_dir, "trace.jsonl")
                    except SandboxViolationError:
                        candidate = None
                    aggregate_path = candidate
                if aggregate_path is not None and aggregate_path.is_file():
                    try:
                        rows = TraceRecorder.read_jsonl(
                            aggregate_path, test_case_id=case_id
                        )
                    except Exception:
                        rows = None
            if rows is not None:
                traces[case_id] = rows
        return traces

    @staticmethod
    def _canonical_trace_sha256(rows: list[ScanTraceRow], test_case_id: str) -> str:
        """Hash the JSONL stream that would have been written for ``rows``."""

        digest = hashlib.sha256()
        for row in rows:
            line = TraceRecorder.serialize_row(row, test_case_id) + "\n"
            digest.update(line.encode("utf-8"))
        return digest.hexdigest()

    @staticmethod
    def _write_combined_trace(
        path: Path,
        entries: list[tuple[ScanTraceRow, str]],
        max_trace_bytes: int,
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        byte_count = 0
        try:
            with path.open("wb") as handle:
                for row, test_case_id in entries:
                    line = TraceRecorder.serialize_row(row, test_case_id) + "\n"
                    encoded = line.encode("utf-8")
                    if byte_count + len(encoded) > max_trace_bytes:
                        raise TraceLimitExceededError(
                            f"combined trace would need {byte_count + len(encoded)} bytes, "
                            f"exceeding max_trace_bytes={max_trace_bytes}"
                        )
                    handle.write(encoded)
                    byte_count += len(encoded)
        except BaseException:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    @staticmethod
    def _write_result_json(report: ScenarioRunReport, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = report.model_dump_json(indent=2) + "\n"
        path.write_text(payload, encoding="utf-8", newline="\n")

    @staticmethod
    def _termination_reason(
        outcome: AcceptanceOutcome, test_results: list[TestCaseResult]
    ) -> str:
        if outcome == AcceptanceOutcome.UNSUPPORTED:
            return "unsupported"
        if outcome == AcceptanceOutcome.REJECTED:
            return "assertion_failed"
        if outcome == AcceptanceOutcome.ERROR:
            return "runtime_error"
        if outcome == AcceptanceOutcome.INCONCLUSIVE:
            return "inconclusive" if test_results else "no_test_cases"
        return "completed"


__all__ = [
    "AcceptanceEngine",
    "SuiteRunItem",
    "SuiteRunReport",
]
