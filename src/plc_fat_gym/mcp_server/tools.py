"""Strongly typed MCP tool service layer backed by ``AcceptanceEngine``.

Every tool:

* delegates all acceptance logic to :class:`plc_fat_gym.core.engine.AcceptanceEngine`
  and the report exporters (never hard-codes verdicts or invents outputs);
* accepts only managed local identifiers and candidate source text — there is
  no ``host`` / ``ip`` / ``port`` / ``url`` / ``endpoint`` parameter anywhere;
* validates paths through :mod:`plc_fat_gym.core.session` so ``..`` traversal
  and absolute-path escapes are rejected with ``SandboxViolationError``;
* never raises to the protocol layer: invalid arguments, unknown scenarios,
  sandbox violations and runtime failures are normalised into
  ``{"ok": False, "error_type": ..., "message": ...}`` with host paths scrubbed.

This module deliberately does not import ``mcp``; the protocol decorators live
in :mod:`plc_fat_gym.mcp_server.server`.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path
from typing import Any, Callable, Literal, TypeVar

from ..backends.base import ScanTraceRow
from ..core.engine import AcceptanceEngine, SuiteRunItem
from ..core.session import (
    SandboxViolationError,
    compute_sha256,
    resolve_within_root,
    validate_safe_identifier,
)
from ..reports.json_report import format_console_report
from ..reports.html_report import export_html_report
from ..reports.json_report import export_json_report
from ..reports.evidence import (
    ReportEvidenceError,
    build_quality_provenance,
    load_persisted_traces,
    new_quality_run_id,
    quality_failure_reasons,
    quality_status,
    utc_now_iso,
)
from ..scenarios import ScenarioValidationError
from ..verification.assertions import ScenarioRunReport

SAFETY_NOTE: str = "Simulation-only virtual PLC environment — no physical hardware access."
MAX_TRACE_ROWS: int = 1000
DEFAULT_TRACE_ROWS: int = 200
MAX_SUITE_ITEMS: int = 50
MAX_ERROR_MESSAGE_CHARS: int = 600

F = TypeVar("F", bound=Callable[..., dict[str, Any]])

# Redact Windows drive / UNC paths and POSIX absolute paths from error text.
# Relative paths and URLs without a leading slash are left alone.
_PATH_TOKEN_RE = re.compile(
    r"(?<![\w:/])(?:[A-Za-z]:[\\/]|\\\\)[^\s:'\"<>|]+"
    r"|(?<![\w:/])/(?!/)[^\s:'\"<>|]+"
)
_TRUNCATION_MARKER = "…(truncated)"
_METADATA_SKIP_KEYS = frozenset(
    {"composed_source", "composedSource", "source_code", "raw_source", "candidate_source"}
)


def _guarded(method: F) -> F:
    """Convert any exception raised by a tool body into a structured error dict."""

    @functools.wraps(method)
    def wrapper(self: "PlcFatGymTools", *args: Any, **kwargs: Any) -> dict[str, Any]:
        try:
            return method(self, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - protocol boundary must not crash
            return self._error_payload(exc)

    return wrapper  # type: ignore[return-value]


def _sanitize_metadata(value: Any, *, depth: int = 0) -> Any:
    """Bound untrusted backend metadata so responses stay small and JSON-safe."""

    if isinstance(value, str):
        if len(value) > 300:
            return value[:297] + _TRUNCATION_MARKER
        return value
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if depth >= 4:
        return str(value)[:200]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 50:
                break
            key_text = str(key)
            if key_text in _METADATA_SKIP_KEYS:
                continue
            out[key_text] = _sanitize_metadata(item, depth=depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_metadata(item, depth=depth + 1) for item in list(value)[:50]]
    return str(value)[:200]


class PlcFatGymTools:
    """The 13 MCP tool service functions, bound to one engine / artifact root."""

    def __init__(self, engine: AcceptanceEngine) -> None:
        if not isinstance(engine, AcceptanceEngine):
            raise TypeError("PlcFatGymTools requires an AcceptanceEngine instance")
        self._engine = engine

    # ------------------------------------------------------------------ context

    @property
    def engine(self) -> AcceptanceEngine:
        return self._engine

    @property
    def scenarios_dir(self) -> Path:
        return self._engine.scenarios_dir

    @property
    def artifacts_dir(self) -> Path:
        return self._engine.artifacts_dir

    # ------------------------------------------------------------ error handling

    def _scrub(self, message: str) -> str:
        text = str(message).replace("\r", " ").replace("\n", " ").strip()
        for root in (self._engine.artifacts_dir, self._engine.scenarios_dir):
            try:
                resolved = str(Path(root).resolve())
            except Exception:  # pragma: no cover - defensive
                resolved = ""
            for needle in (resolved, str(root)):
                if needle and needle not in {".", ""}:
                    text = text.replace(needle, "<managed-root>")
        text = _PATH_TOKEN_RE.sub("<path>", text)
        if len(text) > MAX_ERROR_MESSAGE_CHARS:
            text = text[: MAX_ERROR_MESSAGE_CHARS - 3] + "..."
        return text or "unknown error"

    @staticmethod
    def _classify(exc: BaseException) -> str:
        if isinstance(exc, SandboxViolationError):
            return "sandbox_violation"
        if isinstance(exc, ScenarioValidationError):
            return "scenario_validation_error"
        if isinstance(exc, (FileNotFoundError, KeyError)):
            return "not_found"
        if isinstance(exc, (ValueError, TypeError)):
            return "invalid_argument"
        return "internal_error"

    def _error_payload(self, exc: BaseException) -> dict[str, Any]:
        return {
            "ok": False,
            "error_type": self._classify(exc),
            "message": self._scrub(str(exc) or type(exc).__name__),
        }

    # ------------------------------------------------------------ argument guards

    @staticmethod
    def _require_str(value: Any, label: str) -> str:
        if not isinstance(value, str):
            raise TypeError(f"{label} must be a string, got {type(value).__name__}")
        if not value.strip():
            raise ValueError(f"{label} must not be empty")
        return value

    @staticmethod
    def _require_int(value: Any, label: str, minimum: int | None = None, maximum: int | None = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"{label} must be an integer, got {type(value).__name__}")
        if minimum is not None and value < minimum:
            raise ValueError(f"{label} must be >= {minimum}")
        if maximum is not None and value > maximum:
            raise ValueError(f"{label} must be <= {maximum}")
        return value

    @staticmethod
    def _require_source(value: Any) -> str:
        if not isinstance(value, str):
            raise TypeError(f"source_code must be a string, got {type(value).__name__}")
        return value

    # -------------------------------------------------------------- evidence glue

    def _load_traces(self, report: ScenarioRunReport) -> dict[str, list[ScanTraceRow]]:
        """Reload and strictly verify persisted trace evidence for ``report``."""

        return load_persisted_traces(self._engine, report)

    def _export_run_evidence(
        self, report: ScenarioRunReport, formats: set[str]
    ) -> dict[str, Any]:
        evidence: dict[str, Any] = {
            "artifact_dir": report.artifact_dir,
            "trace_path": report.trace_path,
            "result_json_path": report.result_json_path,
            "report_html_path": None,
            "report_json_path": None,
        }
        if not report.artifact_dir:
            raise ReportEvidenceError(
                f"run {report.run_id!r} has no artifact_dir; cannot export verified evidence"
            )
        try:
            run_dir = resolve_within_root(self._engine.artifacts_dir, report.run_id)
        except SandboxViolationError:
            raise
        if not run_dir.is_dir():
            raise FileNotFoundError(
                f"run directory for run {report.run_id!r} not found under the artifacts root"
            )
        traces = self._load_traces(report)
        if "json" in formats:
            target = resolve_within_root(run_dir, "report.json")
            evidence["report_json_path"] = str(
                export_json_report(report, target, traces, strict=True)
            )
        if "html" in formats:
            target = resolve_within_root(run_dir, "report.html")
            evidence["report_html_path"] = str(
                export_html_report(report, target, traces, strict=True)
            )
        return evidence

    # ================================================================ P0 tools

    @_guarded
    def list_scenarios(self) -> dict[str, Any]:
        """List every available industrial FAT scenario (summary metadata only)."""

        summaries = self._engine.list_scenarios()
        return {
            "ok": True,
            "count": len(summaries),
            "scenarios": [summary.model_dump(mode="json") for summary in summaries],
        }

    @_guarded
    def get_scenario(self, scenario_id: str) -> dict[str, Any]:
        """Return full scenario metadata, requirements, I/O schema and test-case list."""

        self._require_str(scenario_id, "scenario_id")
        bundle = self._engine.get_scenario(scenario_id)
        spec = bundle.spec
        io_schema = self._engine.get_io_schema(scenario_id)

        test_cases: list[dict[str, Any]] = []
        for case in bundle.tests.test_cases:
            test_cases.append(
                {
                    "id": case.id,
                    "name": case.name,
                    "name_en": case.name_en,
                    "category": case.category,
                    "requirement_ids": list(case.requirement_ids),
                    "scan_interval_ms": case.scan_interval_ms,
                    "total_scans": case.effective_total_scans(),
                    "step_count": len(case.steps),
                    "expect_step_count": sum(1 for step in case.steps if step.expect),
                }
            )

        defect_samples: list[dict[str, Any]] = []
        if bundle.defects_manifest is not None:
            for defect in bundle.defects_manifest.defects:
                defect_samples.append(
                    {
                        "id": defect.id,
                        "name": defect.name,
                        "name_en": defect.name_en,
                        "category": defect.category,
                        "defect_type": defect.defect_type,
                        "target_requirement_ids": list(defect.target_requirement_ids),
                    }
                )

        scenario_payload = {
            "id": spec.id,
            "name": spec.name,
            "name_en": spec.name_en,
            "description": spec.description,
            "description_en": spec.description_en,
            "category": spec.category,
            "difficulty": spec.difficulty,
            "schema_version": spec.schema_version,
            "scenario_sha256": bundle.scenario_sha256,
            "environment": spec.environment.model_dump(mode="json"),
            "requirements": [req.model_dump(mode="json") for req in spec.requirements],
            "io_schema": io_schema,
            "inputs": io_schema.get("inputs", {}),
            "outputs": io_schema.get("outputs", {}),
            "test_cases": test_cases,
            "test_case_count": len(test_cases),
            "has_reference_program": bundle.reference_source is not None,
            "defect_samples": defect_samples,
            "defect_sample_count": len(defect_samples),
        }
        return {"ok": True, "scenario": scenario_payload, **scenario_payload}

    @_guarded
    def get_io_schema(self, scenario_id: str) -> dict[str, Any]:
        """Return input/output variables with IEC types, initial values, tolerances and descriptions."""

        self._require_str(scenario_id, "scenario_id")
        schema = self._engine.get_io_schema(scenario_id)
        return {"ok": True, **schema}

    @_guarded
    def list_backends(self) -> dict[str, Any]:
        """Return installed virtual PLC backends with their honest capability matrix."""

        backends: list[dict[str, Any]] = []
        for caps in self._engine.list_backends():
            data = caps.model_dump(mode="json")
            # Local toolchain install paths are host details, not capability data.
            data.pop("binary_paths", None)
            backends.append(data)
        return {"ok": True, "count": len(backends), "backends": backends}

    @_guarded
    def validate_program(
        self,
        source_code: str,
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> dict[str, Any]:
        """Validate candidate Structured Text syntax and type semantics without producing bytecode."""

        self._require_source(source_code)
        self._require_str(backend, "backend")
        if scenario_id is not None:
            self._require_str(scenario_id, "scenario_id")
        result = self._engine.validate_program(
            source_code, scenario_id=scenario_id, backend=backend
        )
        payload = result.model_dump(mode="json")
        return {
            "ok": bool(result.ok),
            "valid": bool(result.ok),
            "backend_name": payload.get("backend_name"),
            "backend_version": payload.get("backend_version"),
            "diagnostics": payload.get("diagnostics", []),
            "scenario_id": scenario_id,
            "note": (
                "Syntax and semantic validation only; a valid program is not "
                "thereby functionally accepted — run_scenario is the acceptance gate."
            ),
        }

    @_guarded
    def compile_program(
        self,
        source_code: str,
        program_id: str = "candidate",
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> dict[str, Any]:
        """Compile candidate ST into a backend artifact and return diagnostics plus SHA-256."""

        self._require_source(source_code)
        self._require_str(program_id, "program_id")
        self._require_str(backend, "backend")
        if scenario_id is not None:
            self._require_str(scenario_id, "scenario_id")
        compiled = self._engine.compile_program(
            source_code,
            program_id=program_id,
            scenario_id=scenario_id,
            backend=backend,
        )
        metadata = _sanitize_metadata(compiled.metadata or {})
        return {
            "ok": bool(compiled.ok),
            "compiled": bool(compiled.ok),
            "program_id": compiled.program_id,
            "program_name": compiled.program_name,
            "program_sha256": compute_sha256(source_code),
            "backend_name": compiled.backend_name,
            "backend_version": compiled.backend_version,
            "diagnostics": [diag.model_dump(mode="json") for diag in compiled.diagnostics],
            "metadata": metadata,
            "scenario_id": scenario_id,
            "note": (
                "Compilation success does not prove functional correctness; "
                "run_scenario is required for an acceptance verdict."
            ),
        }

    @_guarded
    def run_scenario(
        self,
        scenario_id: str,
        source_code: str,
        program_id: str = "candidate",
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
        test_case_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run one FAT scenario against candidate source; returns full report + evidence paths."""

        self._require_str(scenario_id, "scenario_id")
        self._require_source(source_code)
        self._require_str(program_id, "program_id")
        self._require_str(backend, "backend")
        self._require_int(seed, "seed")
        if scan_interval_ms is not None:
            self._require_int(scan_interval_ms, "scan_interval_ms", 1, 10000)
        if test_case_ids is not None:
            if not isinstance(test_case_ids, list) or not all(
                isinstance(item, str) for item in test_case_ids
            ):
                raise TypeError("test_case_ids must be a list of strings")
            test_case_ids = list(test_case_ids)

        report = self._engine.run_scenario(
            scenario_id,
            source_code,
            program_id=program_id,
            backend=backend,
            scan_interval_ms=scan_interval_ms,
            seed=seed,
            test_case_ids=test_case_ids,
        )
        evidence = self._export_run_evidence(report, {"html", "json"})
        report_data = report.model_dump(mode="json")
        return {
            **report_data,
            "ok": True,
            "outcome": report.outcome.value,
            "accepted": report.outcome.value == "ACCEPTED",
            "run_id": report.run_id,
            "report": report_data,
            "evidence": evidence,
            "console_report": format_console_report(report),
            "note": (
                "Compilation success is not acceptance; the outcome reflects "
                "per-test-case assertion verdicts."
            ),
        }

    @_guarded
    def run_suite(
        self,
        items: list[dict[str, str]],
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        """Run several scenario/program pairs and aggregate acceptance outcomes."""

        self._require_str(backend, "backend")
        self._require_int(seed, "seed")
        if scan_interval_ms is not None:
            self._require_int(scan_interval_ms, "scan_interval_ms", 1, 10000)
        if not isinstance(items, list) or not items:
            raise ValueError(
                "items must be a non-empty list of {scenario_id, source_code, program_id?} objects"
            )
        if len(items) > MAX_SUITE_ITEMS:
            raise ValueError(f"items must contain at most {MAX_SUITE_ITEMS} suite entries")

        suite_items: list[SuiteRunItem] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise TypeError(f"items[{index}] must be an object")
            scenario_id = item.get("scenario_id")
            source_code = item.get("source_code")
            program_id = item.get("program_id") or "candidate"
            if not isinstance(scenario_id, str):
                raise ValueError(f"items[{index}].scenario_id must be a string")
            if not isinstance(source_code, str):
                raise ValueError(f"items[{index}].source_code must be a string")
            if not isinstance(program_id, str):
                raise ValueError(f"items[{index}].program_id must be a string")
            suite_items.append(
                SuiteRunItem(
                    scenario_id=scenario_id,
                    source_code=source_code,
                    program_id=program_id,
                )
            )

        suite = self._engine.run_suite(
            suite_items,
            backend=backend,
            scan_interval_ms=scan_interval_ms,
            seed=seed,
        )
        results: list[dict[str, Any]] = []
        for report in suite.results:
            evidence = self._export_run_evidence(report, {"html", "json"})
            report_data = report.model_dump(mode="json")
            results.append(
                {
                    **report_data,
                    "run_id": report.run_id,
                    "scenario_id": report.scenario_id,
                    "program_id": report.program_id,
                    "outcome": report.outcome.value,
                    "accepted": report.outcome.value == "ACCEPTED",
                    "passed_cases": report.passed_cases,
                    "total_cases": report.total_cases,
                    "report": report_data,
                    "evidence": evidence,
                }
            )
        return {
            "ok": True,
            "suite_id": suite.suite_id,
            "backend_name": suite.backend_name,
            "total_scenarios": suite.total_scenarios,
            "accepted_scenarios": suite.accepted_scenarios,
            "rejected_scenarios": suite.rejected_scenarios,
            "results": results,
        }

    @_guarded
    def get_test_results(self, run_id: str) -> dict[str, Any]:
        """Read a persisted acceptance result by managed run id."""

        self._require_str(run_id, "run_id")
        report = self._engine.get_test_results(run_id)
        report_data = report.model_dump(mode="json")
        return {
            **report_data,
            "ok": True,
            "run_id": report.run_id,
            "outcome": report.outcome.value,
            "report": report_data,
        }

    @_guarded
    def get_trace(
        self,
        run_id: str,
        test_case_id: str | None = None,
        start_scan: int = 0,
        end_scan: int | None = None,
        max_rows: int = DEFAULT_TRACE_ROWS,
    ) -> dict[str, Any]:
        """Read paginated per-scan trace rows (bounded by max_rows, hard-capped at 1000)."""

        self._require_str(run_id, "run_id")
        if test_case_id is not None:
            self._require_str(test_case_id, "test_case_id")
        self._require_int(start_scan, "start_scan", 0)
        if end_scan is not None:
            self._require_int(end_scan, "end_scan", 0)
            if end_scan < start_scan:
                raise ValueError("end_scan must be >= start_scan")
        self._require_int(max_rows, "max_rows", 1)
        clamped = max_rows > MAX_TRACE_ROWS
        effective_max = MAX_TRACE_ROWS if clamped else max_rows

        rows = self._engine.get_trace(
            run_id,
            test_case_id=test_case_id,
            start_scan=start_scan,
            end_scan=end_scan,
        )
        total_rows = len(rows)
        selected = rows[:effective_max]
        return {
            "ok": True,
            "run_id": run_id,
            "test_case_id": test_case_id,
            "start_scan": start_scan,
            "end_scan": end_scan,
            "max_rows": effective_max,
            "max_rows_limit": MAX_TRACE_ROWS,
            "max_rows_clamped": clamped,
            "total_rows": total_rows,
            "returned_rows": len(selected),
            "truncated": total_rows > len(selected),
            "rows": selected,
        }

    # ================================================================ P1 tools

    @_guarded
    def compare_runs(self, run_id_a: str, run_id_b: str) -> dict[str, Any]:
        """Compare two persisted runs (A = baseline, B = candidate) for regressions and fixes."""

        self._require_str(run_id_a, "run_id_a")
        self._require_str(run_id_b, "run_id_b")
        comparison = self._engine.compare_runs(run_id_a, run_id_b)
        data = comparison.model_dump(mode="json")
        return {
            **data,
            "ok": True,
            "comparison": data,
            "summary": {
                "scenario_id_a": data["scenario_id_a"],
                "scenario_id_b": data["scenario_id_b"],
                "outcome_a": data["outcome_a"],
                "outcome_b": data["outcome_b"],
                "passed_delta": data["passed_delta"],
                "regressions": list(data["regressions"]),
                "fixes": list(data["fixes"]),
            },
        }

    @_guarded
    def export_report(
        self,
        run_id: str,
        format: Literal["html", "json", "both"] = "both",
    ) -> dict[str, Any]:
        """Export a persisted run as HTML/JSON acceptance evidence under artifacts/<run_id>/."""

        self._require_str(run_id, "run_id")
        if format not in ("html", "json", "both"):
            raise ValueError("format must be one of: html, json, both")
        validate_safe_identifier(run_id, "run_id")
        report = self._engine.get_test_results(run_id)
        run_dir = resolve_within_root(self._engine.artifacts_dir, run_id)
        if not run_dir.is_dir():
            raise FileNotFoundError(f"run {run_id!r} not found under the artifacts root")

        traces = self._load_traces(report)
        html_path: Path | None = None
        json_path: Path | None = None
        if format in ("html", "both"):
            html_path = export_html_report(
                report, resolve_within_root(run_dir, "report.html"), traces, strict=True
            )
        if format in ("json", "both"):
            json_path = export_json_report(
                report, resolve_within_root(run_dir, "report.json"), traces, strict=True
            )
        return {
            "ok": True,
            "run_id": run_id,
            "format": format,
            "artifact_dir": str(run_dir),
            "html_path": str(html_path) if html_path is not None else None,
            "json_path": str(json_path) if json_path is not None else None,
        }

    @_guarded
    def evaluate_test_quality(
        self,
        scenario_id: str,
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        """Evaluate the scenario's test suite against human-reviewed defect samples."""

        self._require_str(scenario_id, "scenario_id")
        self._require_str(backend, "backend")
        self._require_int(seed, "seed")
        if scan_interval_ms is not None:
            self._require_int(scan_interval_ms, "scan_interval_ms", 1, 10000)
        report = self._engine.evaluate_test_quality(
            scenario_id,
            backend=backend,
            scan_interval_ms=scan_interval_ms,
            seed=seed,
        )
        data = report.model_dump(mode="json")
        scenario_sha256 = self._engine.get_scenario(report.scenario_id).scenario_sha256
        run_id = new_quality_run_id(report.scenario_id)
        created_at = utc_now_iso()
        provenance = build_quality_provenance(
            report.scenario_id,
            scenario_sha256,
            run_id=run_id,
            created_at=created_at,
            snapshot_dir=None,
        )
        status = quality_status(report)
        reasons = quality_failure_reasons(report)
        return {
            **data,
            "ok": True,
            "run_id": run_id,
            "created_at": created_at,
            "scenario_sha256": scenario_sha256,
            "provenance": provenance,
            "quality_status": status,
            "quality_failure_reasons": reasons,
            "scenario_id": report.scenario_id,
            "backend_name": report.backend_name,
            "backend_version": report.backend_version,
            "detection_rate": data["detection_rate"],
            "detection_rate_pct": data["detection_rate_pct"],
            "valid_non_equivalent_count": data["valid_non_equivalent_count"],
            "detected_count": data["detected_count"],
            "missed_count": data["missed_count"],
            "excluded_from_denominator": {
                "compile_error": data["compile_error_count"],
                "equivalent_mutant": data["equivalent_mutant_count"],
                "inconclusive": data["inconclusive_count"],
            },
            "report": data,
        }


__all__ = [
    "DEFAULT_TRACE_ROWS",
    "MAX_SUITE_ITEMS",
    "MAX_TRACE_ROWS",
    "PlcFatGymTools",
    "SAFETY_NOTE",
]
