"""Security, deterministic-report and Typer CLI tests for PLC-FAT-Gym.

All CLI invocations target isolated ``tmp_path`` artifacts roots so the
repository working tree is never polluted by test runs.
"""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from plc_fat_gym.backends.base import Diagnostic, ScanTraceRow
from plc_fat_gym.cli import app
from plc_fat_gym.reports import (
    ReportEvidenceError,
    CONSOLE_HEADER,
    DISCLAIMER,
    SCHEMA_VERSION,
    export_html_report,
    export_json_report,
    export_quality_html_report,
    export_quality_json_report,
    format_console_report,
    trace_sha256,
)
from plc_fat_gym.reports.junit_report import export_junit_report
from plc_fat_gym.verification import (
    AcceptanceOutcome,
    AssertionFailure,
    DefectCategory,
    DefectEvaluationItem,
    ScenarioRunReport,
    TestCaseResult,
    TestQualityReport,
    Verdict,
)

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
MOTOR_DIR = SCENARIOS_DIR / "motor_start_stop_001"
CONVEYOR_DIR = SCENARIOS_DIR / "conveyor_sorting_001"
MOTOR_REFERENCE = MOTOR_DIR / "reference.st"
MOTOR_SYNTAX_ERROR = MOTOR_DIR / "defective_examples" / "syntax_error_sample.st"
CONVEYOR_REFERENCE = CONVEYOR_DIR / "reference.st"
CONVEYOR_DEFECT = CONVEYOR_DIR / "defective_examples" / "missing_sensor_fault_handler.st"

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _normalized_source_sha256(path: Path) -> str:
    """Hash the same newline-normalised text the CLI validates/compiles."""

    text = path.read_text(encoding="utf-8-sig")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()

RUNNER = CliRunner()


# =============================================================================
# Synthetic model builders
# =============================================================================


def _failure(
    case_id: str = "tc01_latch",
    *,
    scan: int = 2,
    variable: str = "Motor",
    expected: Any = True,
    actual: Any = False,
    var_type: str = "BOOL",
    tolerance: float | None = 1e-4,
    message: str = "BOOL mismatch: expected True, got False",
) -> AssertionFailure:
    return AssertionFailure(
        test_case_id=case_id,
        scan=scan,
        timestamp_ms=scan * 10,
        variable=variable,
        expected=expected,
        actual=actual,
        var_type=var_type,
        tolerance=tolerance,
        message=message,
    )


def _case_result(
    case_id: str,
    verdict: Verdict,
    *,
    failures: list[AssertionFailure] | None = None,
    diagnostics: list[Diagnostic] | None = None,
) -> TestCaseResult:
    failures = list(failures or [])
    return TestCaseResult(
        test_case_id=case_id,
        name="用例名称",
        name_en="Case Name",
        category="normal",
        requirement_ids=["R001"],
        verdict=verdict,
        completed_scans=4,
        termination_reason="completed",
        failures=failures,
        first_failure=failures[0] if failures else None,
        diagnostics=list(diagnostics or []),
    )


def _make_acceptance_report(
    *,
    run_id: str = "run_test_001",
    outcome: AcceptanceOutcome = AcceptanceOutcome.ACCEPTED,
    program_id: str = "reference",
    scenario_id: str = "motor_start_stop_001",
    scenario_name: str = "电机启停控制",
    compilation_passed: bool = True,
    compile_diagnostics: list[Diagnostic] | None = None,
    results: list[TestCaseResult] | None = None,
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
        scenario_name=scenario_name,
        scenario_sha256="a" * 64,
        program_id=program_id,
        program_sha256=hashlib.sha256(program_id.encode("utf-8")).hexdigest(),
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
        termination_reason="completed" if compilation_passed else "compile_failed",
        first_failure=first_failure,
        test_results=results,
        artifact_dir="C:/artifacts/run_test_001",
        trace_path="C:/artifacts/run_test_001/trace.jsonl",
        result_json_path="C:/artifacts/run_test_001/result.json",
    )


def _trace_row(scan: int, outputs: dict[str, Any], inputs: dict[str, Any] | None = None) -> ScanTraceRow:
    return ScanTraceRow(
        scan=scan,
        timestamp_ms=scan * 10,
        inputs=dict(inputs or {"Start": False, "Stop": False}),
        outputs=dict(outputs),
        internals={},
    )


def _make_quality_report(
    *,
    scenario_id: str = "motor_start_stop_001",
    valid: int = 3,
    detected: int = 2,
    missed: int = 1,
    compile_error: int = 1,
    equivalent: int = 1,
    inconclusive: int = 0,
    items: list[DefectEvaluationItem] | None = None,
) -> TestQualityReport:
    rate = None if valid == 0 else detected / valid
    pct = None if rate is None else round(rate * 100.0, 2)
    if items is None:
        items = [
            DefectEvaluationItem(
                sample_id="missing_latch",
                file="missing_latch.st",
                name="缺少自锁保持回路",
                source_sha256="1" * 64,
                declared_category=DefectCategory.VALID_NON_EQUIVALENT,
                observed_category=DefectCategory.VALID_NON_EQUIVALENT,
                detected=True,
                outcome=AcceptanceOutcome.REJECTED,
                failing_test_cases=["tc02_start_latch_hold"],
                first_failure=_failure(
                    "tc02_start_latch_hold",
                    scan=3,
                    variable="Motor",
                    message="BOOL mismatch: expected True, got False",
                ),
                diagnostics=[],
            )
        ]
    return TestQualityReport(
        scenario_id=scenario_id,
        backend_name="ironplc",
        backend_version="0.241.0",
        reference_passed=True,
        reference_outcome=AcceptanceOutcome.ACCEPTED,
        total_samples=valid + compile_error + equivalent + inconclusive,
        valid_non_equivalent_count=valid,
        detected_count=detected,
        missed_count=missed,
        compile_error_count=compile_error,
        equivalent_mutant_count=equivalent,
        inconclusive_count=inconclusive,
        detection_rate=rate,
        detection_rate_pct=pct,
        missed_sample_ids=[],
        items=items,
    )


def _cli(artifacts_dir: Path, *args: str, scenarios_dir: Path | None = None) -> list[str]:
    return [
        "--artifacts-dir",
        str(artifacts_dir),
        "--scenarios-dir",
        str(scenarios_dir or SCENARIOS_DIR),
        *args,
    ]


def _norm(text: str) -> str:
    # Rich highlights flags as separate spans when FORCE_COLOR is set in CI.
    # Strip ANSI controls before joining so ``-`` + ``-host`` remains ``--host``.
    return " ".join(_ANSI_ESCAPE_RE.sub("", text).split())


# =============================================================================
# Report exporters: deterministic JSON and console rendering
# =============================================================================


def test_export_json_report_is_deterministic_and_includes_trace_summary(tmp_path: Path) -> None:
    report = _make_acceptance_report(
        results=[_case_result("tc01_initial_state", Verdict.PASS)]
    )
    rows = [_trace_row(0, {"Motor": False}), _trace_row(1, {"Motor": True})]
    first = tmp_path / "reports" / "report_a.json"
    second = tmp_path / "reports" / "report_b.json"

    written_a = export_json_report(report, first, traces={"tc01_initial_state": rows})
    written_b = export_json_report(report, second, traces={"tc01_initial_state": rows})

    assert written_a == first and written_b == second
    assert first.is_file() and second.is_file()
    assert first.read_bytes() == second.read_bytes()
    assert first.read_text(encoding="utf-8").endswith("\n")

    payload = json.loads(first.read_text(encoding="utf-8"))
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["kind"] == "acceptance_run"
    assert payload["generated_by"] == "plc-fat-gym"
    assert payload["disclaimer"] == DISCLAIMER
    assert payload["run_id"] == report.run_id
    assert payload["outcome"] == "ACCEPTED"
    assert payload["report"]["run_id"] == report.run_id
    assert payload["report"]["outcome"] == "ACCEPTED"

    summary = payload["trace_summary"]
    assert len(summary) == 1
    entry = summary[0]
    assert entry["test_case_id"] == "tc01_initial_state"
    assert entry["row_count"] == 2
    assert entry["first_scan"] == 0 and entry["last_scan"] == 1
    assert entry["first_timestamp_ms"] == 0 and entry["last_timestamp_ms"] == 10
    assert entry["trace_sha256"] == trace_sha256(rows, "tc01_initial_state")

    no_traces_path = tmp_path / "report_no_traces.json"
    export_json_report(report, no_traces_path)
    assert "trace_summary" not in json.loads(no_traces_path.read_text(encoding="utf-8"))


def test_format_console_report_contains_verdict_and_sanitizes_control_chars() -> None:
    accepted = _make_acceptance_report(
        results=[_case_result("tc01_initial_state", Verdict.PASS)]
    )
    text = format_console_report(accepted)
    assert text.startswith(CONSOLE_HEADER)
    assert "[PASS] tc01_initial_state" in text
    assert "Passed:        1/1" in text
    assert "Result:        ACCEPTED" in text
    assert "First failure: none" in text

    bad_failure = _failure(
        "tc02_start",
        scan=3,
        message="bad\x00value\x1b[31m",
    )
    rejected = _make_acceptance_report(
        outcome=AcceptanceOutcome.REJECTED,
        results=[_case_result("tc02_start", Verdict.FAIL, failures=[bad_failure])],
    )
    rejected_text = format_console_report(rejected)
    assert "[FAIL] tc02_start" in rejected_text
    assert "Result:        REJECTED" in rejected_text
    assert "First failure: scan 3 / Motor" in rejected_text
    assert "\x00" not in rejected_text
    assert "\x1b" not in rejected_text
    assert "bad?value?" in rejected_text


# =============================================================================
# Report exporters: HTML escaping / XSS safety
# =============================================================================


def test_export_html_report_is_self_contained_and_renders_trace_failures(tmp_path: Path) -> None:
    failure = _failure("tc01_latch", scan=1)
    report = _make_acceptance_report(
        outcome=AcceptanceOutcome.REJECTED,
        results=[_case_result("tc01_latch", Verdict.FAIL, failures=[failure])],
    )
    rows = [_trace_row(0, {"Motor": False}), _trace_row(1, {"Motor": False})]
    output = tmp_path / "report.html"
    written = export_html_report(report, output, traces={"tc01_latch": rows})

    assert written == output
    html = output.read_text(encoding="utf-8")
    lowered = html.lower()
    assert "<!doctype html>" in lowered
    assert 'class="hero tone-bad"' in html
    assert "REJECTED" in html
    assert "tc01_latch" in html
    assert 'class="row-fail"' in html
    assert "BOOL mismatch: expected True, got False" in html
    assert "iso 13849" in lowered or "iec 61508" in lowered
    # Offline single-file report: no scripts, no external stylesheets or resources.
    assert "<script" not in lowered
    assert "<link" not in lowered
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "src=" not in lowered


def test_export_html_report_escapes_xss_in_program_id_and_diagnostics(tmp_path: Path) -> None:
    script_payload = '<script>alert("xss")</script>'
    img_payload = "<img src=x onerror=alert(1)>"
    report = _make_acceptance_report(
        outcome=AcceptanceOutcome.REJECTED,
        program_id=script_payload,
        scenario_name='<script>alert("scenario")</script>',
        compilation_passed=False,
        compile_diagnostics=[
            Diagnostic(severity="error", code='<script>alert("code")</script>', message=img_payload, line=3, column=7)
        ],
    )
    output = tmp_path / "xss_acceptance.html"
    export_html_report(report, output)
    html = output.read_text(encoding="utf-8")
    lowered = html.lower()

    assert "<script" not in lowered
    assert "<img" not in lowered
    assert "onerror=alert(1)>" not in lowered
    assert "&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&#34;scenario&#34;" in html
    assert "&#34;code&#34;" in html
    assert "Compilation" in html
    assert "FAIL" in html


def test_export_html_report_escapes_xss_in_failures_and_trace_values(tmp_path: Path) -> None:
    failure = _failure(
        "tc01_xss",
        scan=1,
        variable="Motor",
        expected='<img src=x onerror=alert(1)>',
        actual="<script>alert('act')</script>",
        var_type="STRING",
        message='<script>alert("ff")</script>',
    )
    report = _make_acceptance_report(
        outcome=AcceptanceOutcome.REJECTED,
        program_id="candidate_xss",
        results=[_case_result("tc01_xss", Verdict.FAIL, failures=[failure])],
    )
    rows = [_trace_row(0, {"Motor": "<script>alert('trace')</script>"})]
    output = tmp_path / "xss_failures.html"
    export_html_report(report, output, traces={"tc01_xss": rows})
    html = output.read_text(encoding="utf-8")
    lowered = html.lower()

    assert "<script" not in lowered
    assert "<img" not in lowered
    assert "&lt;script&gt;alert(" in html
    assert "&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&#34;ff&#34;" in html
    assert "&#39;act&#39;" in html


# =============================================================================
# Report exporters: test-quality JSON / HTML
# =============================================================================


def test_export_quality_json_report_policy_and_determinism(tmp_path: Path) -> None:
    report = _make_quality_report(valid=3, detected=2, missed=1, compile_error=1, equivalent=1, inconclusive=1)
    first = tmp_path / "quality_a.json"
    second = tmp_path / "quality_b.json"
    export_quality_json_report(report, first)
    export_quality_json_report(report, second)

    assert first.read_bytes() == second.read_bytes()
    payload = json.loads(first.read_text(encoding="utf-8"))
    assert payload["schema_version"] == SCHEMA_VERSION
    assert payload["kind"] == "test_quality"
    assert payload["generated_by"] == "plc-fat-gym"
    assert payload["disclaimer"] == DISCLAIMER

    policy = payload["denominator_policy"]
    assert policy["metric"] == "detection_rate"
    assert policy["formula"] == "DR = detected_count / valid_non_equivalent_count"
    assert policy["numerator_field"] == "detected_count"
    assert policy["denominator_field"] == "valid_non_equivalent_count"
    assert policy["excluded_from_denominator"] == [
        "compile_error",
        "equivalent_mutant",
        "inconclusive",
    ]
    assert payload["excluded_counts"] == {
        "compile_error": 1,
        "equivalent_mutant": 1,
        "inconclusive": 1,
    }
    assert payload["detection_rate"] == pytest.approx(2 / 3)
    assert payload["detection_rate_pct"] == pytest.approx(66.67)
    assert payload["valid_non_equivalent_count"] == 3
    assert payload["detected_count"] == 2
    assert payload["missed_count"] == 1
    assert payload["report"]["scenario_id"] == "motor_start_stop_001"
    assert payload["report"]["detection_rate"] == pytest.approx(2 / 3)


def test_export_quality_html_report_renders_policy_and_items(tmp_path: Path) -> None:
    compile_item = DefectEvaluationItem(
        sample_id="syntax_error_sample",
        file="syntax_error_sample.st",
        name="语句缺少分号导致编译错误",
        source_sha256="2" * 64,
        declared_category=DefectCategory.COMPILE_ERROR,
        observed_category=DefectCategory.COMPILE_ERROR,
        detected=False,
        outcome=AcceptanceOutcome.REJECTED,
        failing_test_cases=[],
        first_failure=None,
        diagnostics=[Diagnostic(severity="error", code="P0002", message="syntax error near ';'", line=5, column=3)],
    )
    report = _make_quality_report(
        items=list(_make_quality_report().items) + [compile_item],
    )
    output = tmp_path / "quality.html"
    export_quality_html_report(report, output)
    html = output.read_text(encoding="utf-8")
    lowered = html.lower()

    assert "66.67%" in html
    assert "DR = detected_count / valid_non_equivalent_count = 2 / 3" in html
    assert "compile_error" in lowered
    assert "equivalent_mutant" in lowered
    assert "inconclusive" in lowered
    assert "excluded from denominator" in lowered
    assert "missing_latch" in html
    assert "syntax_error_sample" in html
    assert "syntax error near" in html
    assert ">YES<" in html and ">NO<" in html
    assert "<script" not in lowered
    assert "http://" not in lowered and "https://" not in lowered


def test_export_quality_html_report_escapes_xss_and_handles_none_rate(tmp_path: Path) -> None:
    xss_item = DefectEvaluationItem(
        sample_id="evil_sample",
        file="evil.st",
        name='<img src=x onerror=alert(1)>',
        source_sha256="3" * 64,
        declared_category=DefectCategory.VALID_NON_EQUIVALENT,
        observed_category=DefectCategory.VALID_NON_EQUIVALENT,
        detected=False,
        outcome=AcceptanceOutcome.ACCEPTED,
        failing_test_cases=[],
        first_failure=_failure("tc01_xss", message='<script>alert("q")</script>'),
        diagnostics=[],
    )
    report = _make_quality_report(
        scenario_id='<script>alert("quality")</script>',
        valid=0,
        detected=0,
        missed=0,
        compile_error=1,
        equivalent=1,
        inconclusive=1,
        items=[xss_item],
    )
    output = tmp_path / "quality_xss.html"
    export_quality_html_report(report, output)
    html = output.read_text(encoding="utf-8")
    lowered = html.lower()

    assert "<script" not in lowered
    assert "<img" not in lowered
    assert "&lt;script&gt;alert(&#34;quality&#34;)&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;script&gt;alert(&#34;q&#34;)&lt;/script&gt;" in html
    assert "N/A" in html
    assert "0 / 0" in html
    assert "tone-neutral" in html


# =============================================================================
# Typer CLI tests (all artifacts isolated under tmp_path)
# =============================================================================


def test_cli_help_declares_virtual_only_and_forbids_hardware_flags() -> None:
    result = RUNNER.invoke(app, ["--help"])
    assert result.exit_code == 0
    text = _norm(result.output).lower()

    assert "simulation-only virtual plc environment" in text
    assert "no physical hardware access" in text
    assert "virtual-only factory acceptance test" in text
    assert "iec 61508 / iso 13849" in text
    for forbidden_flag in ("--host", "--ip", "--port", "--url", "--endpoint"):
        assert forbidden_flag in text
    for command in ("scenarios", "backends", "validate", "compile", "run", "quality", "compare", "report"):
        assert command in text


def test_cli_backends_text_and_json(tmp_path: Path) -> None:
    text_result = RUNNER.invoke(app, _cli(tmp_path / "artifacts", "backends"))
    assert text_result.exit_code == 0
    text = _norm(text_result.output)
    assert "Virtual PLC Backends" in text
    assert "ironplc" in text
    assert "0.241.0" in text
    assert "probed capability matrix" in text
    assert "ironplc notes:" in text
    assert "--json" in text

    json_result = RUNNER.invoke(app, _cli(tmp_path / "artifacts", "backends", "--json"))
    assert json_result.exit_code == 0
    payload = json.loads(json_result.stdout)
    assert isinstance(payload, list) and len(payload) >= 1
    iron = next(item for item in payload if item["backend_name"] == "ironplc")
    assert iron["available"] is True
    assert re.fullmatch(r"\d+\.\d+\.\d+", iron["backend_version"])
    assert iron["backend_version"] == "0.241.0"
    assert iron["supports_interactive_step_ipc"] is False
    assert any("interactive_step_ipc" in item for item in iron["unsupported_features"])
    assert "binary_paths" in iron


def test_cli_scenarios_text_and_json(tmp_path: Path) -> None:
    text_result = RUNNER.invoke(app, _cli(tmp_path / "artifacts", "scenarios"))
    assert text_result.exit_code == 0
    text = _norm(text_result.output)
    assert "PLC-FAT-Gym Scenarios" in text
    expected_ids = {
        "auto_counter_004",
        "conveyor_sorting_001",
        "motor_start_stop_001",
        "multi_conveyor_005",
        "traffic_light_003",
    }
    for scenario_id in expected_ids:
        assert scenario_id in text

    json_result = RUNNER.invoke(app, _cli(tmp_path / "artifacts", "scenarios", "--json"))
    assert json_result.exit_code == 0
    payload = json.loads(json_result.stdout)
    assert {item["id"] for item in payload} == expected_ids
    assert sum(item["test_case_count"] for item in payload) == 40
    assert sum(item["defect_sample_count"] for item in payload) == 26
    for item in payload:
        assert re.fullmatch(r"[0-9a-f]{64}", item["scenario_sha256"])
        assert item["scan_interval_ms"] >= 1


def test_cli_show_scenario_text_and_json(tmp_path: Path) -> None:
    text_result = RUNNER.invoke(app, _cli(tmp_path / "artifacts", "show", "motor_start_stop_001"))
    assert text_result.exit_code == 0
    text = _norm(text_result.output)
    assert "Scenario: motor_start_stop_001" in text
    assert "Requirements" in text
    assert "I/O Schema" in text
    assert "Test Cases" in text
    assert "Reviewed Defect Samples" in text
    assert "tc01_initial_state" in text
    assert "R001" in text

    json_result = RUNNER.invoke(
        app, _cli(tmp_path / "artifacts", "show", "motor_start_stop_001", "--json")
    )
    assert json_result.exit_code == 0
    payload = json.loads(json_result.stdout)
    assert payload["id"] == "motor_start_stop_001"
    assert payload["environment"]["simulation_only"] is True
    assert len(payload["test_cases"]) == 8
    assert len(payload["defect_samples"]) == 5
    assert payload["has_reference_program"] is True
    assert "Motor" in payload["outputs"]
    assert "Start" in payload["inputs"]
    assert re.fullmatch(r"[0-9a-f]{64}", payload["scenario_sha256"])


def test_cli_validate_valid_and_invalid_structured_text(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    valid = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "validate",
            str(MOTOR_REFERENCE),
            "--scenario",
            "motor_start_stop_001",
            "--json",
        ),
    )
    assert valid.exit_code == 0
    valid_payload = json.loads(valid.stdout)
    assert valid_payload["ok"] is True
    assert valid_payload["diagnostics"] == []
    assert valid_payload["backend_name"] == "ironplc"
    assert valid_payload["scenario_id"] == "motor_start_stop_001"
    expected_sha = _normalized_source_sha256(MOTOR_REFERENCE)
    assert valid_payload["program_sha256"] == expected_sha

    invalid = RUNNER.invoke(
        app, _cli(artifacts, "validate", str(MOTOR_SYNTAX_ERROR), "--json")
    )
    assert invalid.exit_code == 1
    invalid_payload = json.loads(invalid.stdout)
    assert invalid_payload["ok"] is False
    assert invalid_payload["diagnostics"]
    assert any(diag["severity"] == "error" for diag in invalid_payload["diagnostics"])


def test_cli_compile_valid_and_invalid_programs(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    valid = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "compile",
            str(MOTOR_REFERENCE),
            "--scenario",
            "motor_start_stop_001",
            "--program-id",
            "cli_ref",
            "--json",
        ),
    )
    assert valid.exit_code == 0
    valid_payload = json.loads(valid.stdout)
    assert valid_payload["ok"] is True
    assert valid_payload["program_id"] == "cli_ref"
    assert valid_payload["diagnostics"] == []
    assert valid_payload["backend_name"] == "ironplc"
    assert valid_payload["backend_version"] == "0.241.0"
    assert valid_payload["program_sha256"] == _normalized_source_sha256(MOTOR_REFERENCE)
    assert "composed_source" not in valid_payload["metadata"]
    assert "Compilation success does not prove functional correctness" in valid_payload["note"]

    invalid = RUNNER.invoke(
        app,
        _cli(artifacts, "compile", str(MOTOR_SYNTAX_ERROR), "--program-id", "cli_bad", "--json"),
    )
    assert invalid.exit_code == 1
    invalid_payload = json.loads(invalid.stdout)
    assert invalid_payload["ok"] is False
    assert invalid_payload["diagnostics"]
    assert invalid_payload["diagnostics"][0]["severity"] == "error"


def test_cli_run_reference_program_accepted_with_html_and_json(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "conveyor_sorting_001",
            str(CONVEYOR_REFERENCE),
            "--program-id",
            "cli_reference",
            "--html",
            "--json",
        ),
    )
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert payload["outcome"] == "ACCEPTED"
    assert payload["compilation_passed"] is True
    assert payload["passed_cases"] == 7
    assert payload["total_cases"] == 7
    assert payload["failed_cases"] == 0
    assert payload["program_id"] == "cli_reference"
    assert payload["backend_name"] == "ironplc"
    assert payload["backend_version"] == "0.241.0"
    assert payload["artifact_dir"].startswith(str(artifacts))

    evidence = payload["evidence"]
    html_path = Path(evidence["report_html_path"])
    json_path = Path(evidence["report_json_path"])
    assert html_path.is_file() and json_path.is_file()
    assert html_path.is_relative_to(artifacts)
    assert json_path.is_relative_to(artifacts)
    assert Path(evidence["result_json_path"]).is_file()
    assert Path(evidence["trace_path"]).is_file()

    html = html_path.read_text(encoding="utf-8")
    assert "ACCEPTED" in html
    assert "cli_reference" in html
    assert "<script" not in html.lower()
    json_report = json.loads(json_path.read_text(encoding="utf-8"))
    assert json_report["kind"] == "acceptance_run"
    assert json_report["outcome"] == "ACCEPTED"
    assert len(json_report["trace_summary"]) == 7
    reloaded = json.loads(Path(evidence["result_json_path"]).read_text(encoding="utf-8"))
    assert reloaded["run_id"] == payload["run_id"]


def test_cli_run_defective_program_exits_1_rejected(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "conveyor_sorting_001",
            str(CONVEYOR_DEFECT),
            "--program-id",
            "cli_defect",
            "--html",
            "--json",
        ),
    )
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["outcome"] == "REJECTED"
    assert payload["compilation_passed"] is True
    assert payload["passed_cases"] == 5
    assert payload["total_cases"] == 7
    assert payload["failed_cases"] == 2
    assert payload["first_failure"]["test_case_id"] == "tc05_sensor_fault_alarm"
    assert payload["first_failure"]["variable"] == "Conveyor"
    assert payload["first_failure"]["scan"] == 5

    html_path = Path(payload["evidence"]["report_html_path"])
    assert html_path.is_file()
    html = html_path.read_text(encoding="utf-8")
    assert "REJECTED" in html
    assert "tc05_sensor_fault_alarm" in html
    assert "5/7" in html


def test_cli_run_text_mode_prints_console_report(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(artifacts, "run", "motor_start_stop_001", str(MOTOR_REFERENCE)),
    )
    assert result.exit_code == 0
    text = result.output
    assert CONSOLE_HEADER in text
    assert "Result:        ACCEPTED" in text
    assert "Passed:        8/8" in text
    assert "Evidence JSON:" in text
    assert list(artifacts.glob("motor_start_stop_001_*/result.json"))


def test_cli_quality_motor_with_html(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(artifacts, "quality", "motor_start_stop_001", "--html"),
    )
    assert result.exit_code == 0
    text = _norm(result.output)
    assert "PLC-FAT-Gym — Test Quality Report" in text
    assert "Reference: PASSED" in text
    assert "Detection rate: 100.00% (3/3 valid non-equivalent defects, missed=0)" in text
    assert "compile_error 1" in text
    assert "equivalent_mutant 1" in text

    quality_dir = artifacts / "quality" / "motor_start_stop_001"
    html_path = quality_dir / "quality_report.html"
    json_path = quality_dir / "quality_report.json"
    assert html_path.is_file() and json_path.is_file()
    assert "HTML report:" in result.output
    assert str(html_path) in result.output

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["scenario_id"] == "motor_start_stop_001"
    assert payload["reference_passed"] is True
    assert payload["valid_non_equivalent_count"] == 3
    assert payload["detected_count"] == 3
    assert payload["missed_count"] == 0
    assert payload["compile_error_count"] == 1
    assert payload["equivalent_mutant_count"] == 1
    assert payload["detection_rate"] == 1.0
    assert payload["detection_rate_pct"] == 100.0

    html = html_path.read_text(encoding="utf-8")
    assert "100.00%" in html
    assert "DR = detected_count / valid_non_equivalent_count = 3 / 3" in html
    assert "<script" not in html.lower()
    by_id = {item["sample_id"]: item for item in payload["items"]}
    assert by_id["syntax_error_sample"]["observed_category"] == "compile_error"
    assert by_id["equivalent_refactor"]["observed_category"] == "equivalent_mutant"
    assert by_id["syntax_error_sample"]["detected"] is False


def test_cli_compare_reports_fixes_between_runs(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"

    defect_run = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "conveyor_sorting_001",
            str(CONVEYOR_DEFECT),
            "--program-id",
            "defect_a",
            "--json",
        ),
    )
    assert defect_run.exit_code == 1
    run_id_a = json.loads(defect_run.stdout)["run_id"]

    reference_run = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "conveyor_sorting_001",
            str(CONVEYOR_REFERENCE),
            "--program-id",
            "reference_b",
            "--json",
        ),
    )
    assert reference_run.exit_code == 0
    run_id_b = json.loads(reference_run.stdout)["run_id"]
    assert run_id_a != run_id_b

    compare_json = RUNNER.invoke(
        app, _cli(artifacts, "compare", run_id_a, run_id_b, "--json")
    )
    assert compare_json.exit_code == 0
    payload = json.loads(compare_json.stdout)
    assert payload["run_id_a"] == run_id_a
    assert payload["run_id_b"] == run_id_b
    assert payload["outcome_a"] == "REJECTED"
    assert payload["outcome_b"] == "ACCEPTED"
    assert payload["passed_delta"] == 2
    assert payload["regressions"] == []
    assert payload["fixes"] == ["tc05_sensor_fault_alarm", "tc06_fault_recovery"]
    comparisons = {item["test_case_id"]: item for item in payload["case_comparisons"]}
    assert comparisons["tc05_sensor_fault_alarm"]["status"] == "fixed"
    assert comparisons["tc05_sensor_fault_alarm"]["verdict_a"] == "FAIL"
    assert comparisons["tc05_sensor_fault_alarm"]["verdict_b"] == "PASS"
    assert comparisons["tc05_sensor_fault_alarm"]["trace_diff"]["identical"] is False
    assert comparisons["tc06_fault_recovery"]["status"] == "fixed"
    assert comparisons["tc06_fault_recovery"]["verdict_a"] == "FAIL"
    assert comparisons["tc06_fault_recovery"]["verdict_b"] == "PASS"
    assert comparisons["tc01_normal_start"]["status"] == "unchanged_pass"

    compare_text = RUNNER.invoke(app, _cli(artifacts, "compare", run_id_a, run_id_b))
    assert compare_text.exit_code == 0
    text = _norm(compare_text.output)
    assert "Regressions: none" in text
    assert "Fixes: tc05_sensor_fault_alarm, tc06_fault_recovery" in text
    assert "Passed delta: +2" in text


def test_cli_report_exports_html_and_json_for_persisted_run(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    run_result = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "motor_start_stop_001",
            str(MOTOR_REFERENCE),
            "--program-id",
            "report_target",
            "--json",
        ),
    )
    assert run_result.exit_code == 0
    run_id = json.loads(run_result.stdout)["run_id"]

    report_result = RUNNER.invoke(
        app, _cli(artifacts, "report", run_id, "--format", "both")
    )
    assert report_result.exit_code == 0
    text = report_result.output
    match_html = re.search(r"HTML report:\s*(\S.*)", text)
    match_json = re.search(r"JSON report:\s*(\S.*)", text)
    assert match_html is not None and match_json is not None
    html_path = Path(match_html.group(1).strip())
    json_path = Path(match_json.group(1).strip())
    assert html_path.is_file() and json_path.is_file()
    assert html_path.is_relative_to(artifacts)
    assert json_path.is_relative_to(artifacts)

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["kind"] == "acceptance_run"
    assert payload["run_id"] == run_id
    assert payload["outcome"] == "ACCEPTED"
    assert len(payload["trace_summary"]) == 8
    html = html_path.read_text(encoding="utf-8")
    assert "ACCEPTED" in html
    assert "<script" not in html.lower()

    invalid_format = RUNNER.invoke(
        app, _cli(artifacts, "report", run_id, "--format", "xml")
    )
    assert invalid_format.exit_code == 2
    assert "must be one of: html, json, both" in invalid_format.output


def test_cli_error_paths_missing_and_unsafe_scenario_ids(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    missing = RUNNER.invoke(app, _cli(artifacts, "show", "no_such_scenario"))
    assert missing.exit_code == 2
    assert "Error:" in missing.output
    assert "not found" in missing.output

    traversal = RUNNER.invoke(app, _cli(artifacts, "show", "../secret"))
    assert traversal.exit_code == 2
    assert "Error:" in traversal.output
    assert "invalid scenario_id" in traversal.output

    missing_file = RUNNER.invoke(
        app, _cli(artifacts, "validate", str(tmp_path / "does_not_exist.st"))
    )
    assert missing_file.exit_code == 2
    assert "Error:" in missing_file.output
    assert "not found" in missing_file.output


# =============================================================================
# CI consumes one JUnit testcase per recorded case, not a synthetic pass/fail count.
# =============================================================================


def test_junit_preserves_case_verdicts_and_valid_xml(tmp_path: Path) -> None:
    case_id = "bad<&>"
    failure = _failure(case_id, variable='电机<&>', message="bad\x00text")
    report = _make_acceptance_report(
        outcome=AcceptanceOutcome.REJECTED,
        results=[
            _case_result("ok", Verdict.PASS),
            _case_result(case_id, Verdict.FAIL, failures=[failure]),
            _case_result("runtime", Verdict.ERROR, diagnostics=[Diagnostic(message="timeout")]),
            _case_result("unknown", Verdict.UNSUPPORTED),
            _case_result("no_assert", Verdict.INCONCLUSIVE),
        ],
    )
    path = export_junit_report(report, tmp_path)
    suite = ET.parse(path).getroot()
    assert [suite.get(k) for k in ("tests", "failures", "errors", "skipped")] == ["5", "1", "1", "2"]
    cases = {c.get("name"): c for c in suite.findall("testcase")}
    assert len(cases["ok"]) == 0
    detail = cases[case_id].findtext("failure")
    assert "scan 2: 电机<&> expected True, got False" in detail and "bad\ufffdtext" in detail
    assert cases["runtime"].findtext("error") == "timeout"
    assert cases["unknown"].find("skipped").get("type") == "UNSUPPORTED"
    assert cases["no_assert"].find("skipped").get("type") == "INCONCLUSIVE"


@pytest.mark.parametrize("verdict", [Verdict.PASS, Verdict.INCONCLUSIVE, Verdict.UNSUPPORTED])
def test_junit_nonaccepted_run_without_case_failure_cannot_appear_green(tmp_path: Path, verdict: Verdict) -> None:
    report = _make_acceptance_report(
        outcome=AcceptanceOutcome.ERROR if verdict == Verdict.PASS else AcceptanceOutcome(verdict.value),
        results=[_case_result("case", verdict)],
    )
    suite = ET.parse(export_junit_report(report, tmp_path)).getroot()
    assert suite.get("tests") == "2"
    assert suite.get("errors") == "1"
    assert suite.find("testcase[@name='acceptance_gate']/error").get("type") == report.outcome


@pytest.mark.parametrize(
    ("scenario", "source", "exit_code", "counts"),
    [
        ("conveyor_sorting_001", CONVEYOR_REFERENCE, 0, ("7", "0", "0")),
        ("conveyor_sorting_001", CONVEYOR_DEFECT, 1, ("7", "2", "0")),
        ("motor_start_stop_001", MOTOR_SYNTAX_ERROR, 1, ("1", "0", "1")),
    ],
)
def test_cli_junit_run_and_reexport(tmp_path: Path, scenario, source, exit_code, counts) -> None:
    args = _cli(tmp_path, "run", scenario, str(source), "--junit", "--json")
    run = RUNNER.invoke(app, args)
    assert run.exit_code == exit_code, run.output
    payload = json.loads(run.stdout)
    path = Path(payload["evidence"]["junit_xml_path"])
    assert path == tmp_path / payload["run_id"] / "junit.xml"
    original = path.read_bytes()
    suite = ET.fromstring(original)
    assert tuple(suite.get(k) for k in ("tests", "failures", "errors")) == counts
    if source == CONVEYOR_DEFECT:
        assert "scan 5: Conveyor expected False, got True" in suite.findtext(
            "testcase[@name='tc05_sensor_fault_alarm']/failure"
        )
    if source == MOTOR_SYNTAX_ERROR:
        assert suite.findtext("testcase[@name='acceptance_gate']/error")

    path.unlink()
    rerun = RUNNER.invoke(app, _cli(tmp_path, "report", payload["run_id"], "--format", "junit"))
    assert rerun.exit_code == 0, rerun.output
    assert path.read_bytes() == original

    if source == CONVEYOR_REFERENCE:
        path.unlink()
        path.mkdir()
        invalid = RUNNER.invoke(app, _cli(tmp_path, "report", payload["run_id"], "--format", "junit"))
        assert invalid.exit_code == 2 and "not a regular file" in invalid.output
        path.rmdir()
        path.write_bytes(original)

        # A CI shortcut must not make missing trace evidence look like a passed run.
        next((path.parent / "traces").glob("*.jsonl")).unlink()
        broken = RUNNER.invoke(app, _cli(tmp_path, "report", payload["run_id"], "--format", "junit"))
        assert broken.exit_code == 2 and path.read_bytes() == original


def test_junit_only_replaces_regular_output(tmp_path: Path) -> None:
    report = _make_acceptance_report(results=[_case_result("ok", Verdict.PASS)])
    target = tmp_path / "junit.xml"
    target.mkdir()
    with pytest.raises(ReportEvidenceError, match="not a regular file"):
        export_junit_report(report, tmp_path)
    assert target.is_dir()
    target.rmdir()
    target.write_text("older xml", encoding="utf-8")
    assert export_junit_report(report, tmp_path) == target
    assert ET.parse(target).getroot().get("tests") == "1"


def test_junit_does_not_follow_output_link(tmp_path: Path) -> None:
    placeholder = tmp_path / "placeholder.xml"
    placeholder.write_bytes(b"fixture")
    target = tmp_path / "junit.xml"
    try:
        target.symlink_to(placeholder)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks unavailable")
    with pytest.raises(ReportEvidenceError, match="not a regular file"):
        export_junit_report(_make_acceptance_report(), tmp_path)
    assert target.is_symlink() and placeholder.read_bytes() == b"fixture"


@pytest.mark.parametrize("metadata", [
    {"declared_case_count": 2},
    {"selected_case_ids": ["case"]},
    {"declared_case_count": 1, "selected_case_ids": ["case", "different"]},
    {"declared_case_count": 2, "selected_case_ids": ["case", "case"]},
    {"declared_case_count": 2, "selected_case_ids": ["different"]},
    {"declared_case_count": 2, "selected_case_ids": ["case", "missing_result"]},
])
def test_inconsistent_case_selection_is_not_emitted_as_evidence(metadata):
    legacy = _make_acceptance_report(results=[_case_result("case", Verdict.PASS)]).model_dump()
    with pytest.raises(ValueError, match="selection"):
        ScenarioRunReport.model_validate({**legacy, **metadata})


def test_full_selection_does_not_claim_all_cases_completed():
    incomplete = _make_acceptance_report(
        outcome=AcceptanceOutcome.ERROR, results=[_case_result("case", Verdict.ERROR)]
    ).model_dump()
    report = ScenarioRunReport.model_validate({
        **incomplete, "declared_case_count": 2, "selected_case_ids": ["case", "not_run"]
    })
    assert report.case_scope == "full" and report.outcome == AcceptanceOutcome.ERROR
    assert report.case_scope_summary() == "Full suite selected: 2/2; case results: 1"


def test_new_accepted_snapshot_with_empty_selection_is_invalid_but_legacy_scope_is_unknown():
    old = _make_acceptance_report(outcome=AcceptanceOutcome.ACCEPTED, results=[]).model_dump()
    assert ScenarioRunReport.model_validate(old).case_scope == "unknown"
    with pytest.raises(ValueError, match="accepted selection"):
        ScenarioRunReport.model_validate({**old, "declared_case_count": 7, "selected_case_ids": []})


@pytest.mark.parametrize("legacy", [False, True])
def test_cli_summary_is_read_only_and_excludes_paths_and_diagnostics(tmp_path, legacy):
    run_id = "run_review_001"
    root = tmp_path / run_id
    root.mkdir()
    report = _make_acceptance_report(
        run_id=run_id, outcome=AcceptanceOutcome.REJECTED, compilation_passed=False,
        compile_diagnostics=[Diagnostic(message="Private diagnostic at /local/build/candidate.st")],
    ).model_dump(mode="json")
    report["trace_path"] = None
    if not legacy:
        report.update(declared_case_count=7, selected_case_ids=["tc01_normal_start"])
    snapshot = root / "result.json"
    snapshot.write_text(json.dumps(report), encoding="utf-8")
    for name in ("report.json", "report.html", "junit.xml"):
        (root / name).write_bytes(b"existing export stays unchanged\n")
    before = {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.iterdir()}

    result = RUNNER.invoke(app, _cli(tmp_path, "report", run_id, "--format", "summary-json",
                                     scenarios_dir=tmp_path / "absent"))
    assert result.exit_code == 0 and result.stderr == ""
    assert json.loads(result.stdout) == {
        "kind": "virtual_acceptance_summary", "schema_version": "1.0", "simulation_only": True,
        "run_id": run_id, "recorded_outcome": "REJECTED", "compilation_passed": False,
        "case_scope": "unknown" if legacy else "subset", "declared_case_count": None if legacy else 7,
        "selected_case_count": None if legacy else 1, "case_results": 0,
        "passed_cases": 0, "failed_cases": 0, "error_cases": 0, "unsupported_cases": 0,
        "inconclusive_cases": 0, "trace_cases_verified": 0,
    }
    assert {p.name: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.iterdir()} == before

    # A copied directory with a different name must not be read as that run.
    root.rename(root.with_name("renamed_archive"))
    renamed = RUNNER.invoke(app, _cli(tmp_path, "report", "renamed_archive", "--format", "summary-json"))
    assert renamed.exit_code == 2 and renamed.stdout == ""
    assert "saved run ID does not match" in renamed.stderr


def test_misfiled_result_cannot_borrow_another_run_for_export_or_comparison(tmp_path):
    # The source run still exists. Only its result was copied into the wrong folder.
    # Previously the exports checked the source folder and wrote into the copy.
    original = tmp_path / "original_run"
    misfiled = tmp_path / "misfiled_run"
    original.mkdir()
    misfiled.mkdir()
    report = _make_acceptance_report(
        run_id=original.name, outcome=AcceptanceOutcome.REJECTED, compilation_passed=False,
    ).model_copy(update={"trace_path": None})
    for root in (original, misfiled):
        (root / "result.json").write_text(report.model_dump_json(), encoding="utf-8")
    for name in ("junit.xml", "report.json", "report.html"):
        (misfiled / name).write_bytes(b"existing export\n")

    def snapshot():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    commands = [
        ("report", misfiled.name, "--format", fmt)
        for fmt in ("summary-json", "json", "html", "both", "junit")
    ] + [("compare", original.name, misfiled.name, "--json")]
    for args in commands:
        result = RUNNER.invoke(app, _cli(tmp_path, *args))
        assert result.exit_code == 2 and result.stdout == "", args
        assert "saved run ID does not match" in result.stderr, args
    assert snapshot() == before


def _write_virtual_archive(root, run_id, case_ids, *, passed, legacy=False, **metadata):
    from plc_fat_gym.trace.recorder import TraceRecorder

    run = root / run_id
    results, streams = [], []
    for case_id in case_ids:
        case = run / "traces" / f"{case_id}.jsonl"
        rows = [_trace_row(0, {"private_signal_value": passed})]
        digest, _ = TraceRecorder().write_jsonl(case, rows, case_id)
        result = _case_result(case_id, Verdict.PASS if passed else Verdict.FAIL).model_copy(
            update={"completed_scans": len(rows), "trace_path": str(case), "trace_sha256": digest}
        )
        results.append(result)
        streams.append(case.read_bytes())
    (run / "trace.jsonl").write_bytes(b"".join(streams))
    report = _make_acceptance_report(
        run_id=run_id, outcome=AcceptanceOutcome.ACCEPTED if passed else AcceptanceOutcome.REJECTED,
        results=results, compile_diagnostics=[Diagnostic(message="private_diagnostic")],
    ).model_dump()
    report.update(**metadata)
    if not legacy:
        report.update(declared_case_count=7, selected_case_ids=case_ids)
    (run / "result.json").write_text(json.dumps(report), encoding="utf-8")
    return run


@pytest.mark.parametrize("b_case, comparison_status, fix_count", [
    ("private_virtual_case", "comparable_case_scope", 1),
    ("private_other_case", "not_comparable", None),
])
def test_cli_pair_summary_is_read_only_and_counts_only(tmp_path, b_case, comparison_status, fix_count):
    _write_virtual_archive(tmp_path, "private_archive_a", ["private_virtual_case"], passed=False)
    _write_virtual_archive(tmp_path, "private_archive_b", [b_case], passed=True,
                           program_sha256="b" * 64, scan_interval_ms=15, seed=47,
                           backend_version="/private/backend/version")
    def snapshot():
        return {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()}

    before = snapshot()
    result = RUNNER.invoke(app, _cli(tmp_path, "compare", "private_archive_a", "private_archive_b", "--summary-json",
                                     scenarios_dir=tmp_path / "missing"))
    assert result.exit_code == 0 and result.stderr == ""
    summary = json.loads(result.stdout)
    assert summary["kind"] == "virtual_acceptance_comparison"
    assert summary["simulation_only"] is True
    assert summary["a"]["recorded_outcome"] == "REJECTED"
    assert summary["b"]["recorded_outcome"] == "ACCEPTED"
    assert summary["a"]["trace_cases_verified"] == summary["b"]["trace_cases_verified"] == 1
    assert summary["comparison_scope"]["status"] == comparison_status
    assert summary["fix_count"] == fix_count and summary["passed_delta"] == 1
    assert not summary["same_recorded_program_fingerprint"]
    assert summary["recorded_setup_differences"] == ["backend_version", "scan_interval_ms", "seed"]
    assert "private" not in result.stdout and str(tmp_path) not in result.stdout
    assert snapshot() == before


@pytest.mark.parametrize("damage", ["case", "aggregate", "malformed_result", "different_scenario", "flags"])
def test_cli_pair_summary_declines_to_publish_incomplete_or_mismatched_evidence(tmp_path, damage):
    _write_virtual_archive(tmp_path, "archive_a", ["case_one"], passed=False)
    b = _write_virtual_archive(tmp_path, "archive_b", ["case_one"], passed=True,
                               scenario_sha256="c" * 64 if damage == "different_scenario" else "a" * 64)
    if damage == "case":
        (b / "traces" / "case_one.jsonl").unlink()
    elif damage == "aggregate":
        (b / "trace.jsonl").write_bytes(b"not trace data")
    elif damage == "malformed_result":
        (b / "result.json").write_text('{"invalid": "/private/path"}', encoding="utf-8")

    args = ["compare", "archive_a", "archive_b", "--summary-json"]
    if damage == "flags":
        args.append("--json")
    result = RUNNER.invoke(app, _cli(tmp_path, *args))
    assert result.exit_code == 2 and result.stdout == ""
    expected = {
        "different_scenario": "same recorded scenario",
        "flags": "choose either --json or --summary-json",
    }.get(damage, "cannot verify the candidate archive")
    assert expected in result.stderr
    assert "/private/path" not in result.stderr
    if damage == "case":
        # A teaching summary is strict; legacy compare still reads available aggregate rows.
        raw = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--json"))
        assert raw.exit_code == 0
        assert json.loads(raw.stdout)["fixes"] == ["case_one"]



@pytest.mark.parametrize("legacy, scope", [(False, "shared_results_only"), (True, "unknown_selection")])
def test_cli_pair_summary_distinguishes_raw_pass_delta_from_shared_regressions(tmp_path, legacy, scope):
    _write_virtual_archive(tmp_path, "archive_a", ["case_a", "case_b"], passed=True, legacy=legacy)
    _write_virtual_archive(tmp_path, "archive_b", ["case_b"], passed=True)
    result = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--summary-json"))
    assert result.exit_code == 0
    report = json.loads(result.stdout)
    assert report["comparison_scope"]["status"] == scope
    assert report["comparison_scope"]["shared_result_count"] == 1
    assert report["comparison_scope"]["a"]["case_scope"] == ("unknown" if legacy else "subset")
    assert report["passed_delta"] == -1
    assert report["regression_count"] == report["fix_count"] == 0
    assert report["recorded_setup_differences"] == []
    assert report["same_recorded_program_fingerprint"] is True


def test_cli_pair_summary_requires_aggregate_trace_in_its_own_run(tmp_path):
    _write_virtual_archive(tmp_path, "archive_a", ["case_one"], passed=True)
    b = _write_virtual_archive(tmp_path, "archive_b", ["case_one"], passed=True)
    aggregate = b / "trace.jsonl"
    aggregate.rename(tmp_path / "loose-copy.jsonl")
    try:
        aggregate.symlink_to(tmp_path / "loose-copy.jsonl")
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks unavailable")
    result = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--summary-json"))
    assert result.exit_code == 2 and result.stdout == ""
    assert "cannot verify the candidate archive" in result.stderr



@pytest.mark.parametrize("field", ["scenario_sha256", "program_sha256"])
@pytest.mark.parametrize("invalid", ["", "a" * 63, "g" * 64, "/private/path", None])
def test_cli_pair_summary_rejects_matching_but_unusable_fingerprints(tmp_path, field, invalid):
    for run_id in ("archive_a", "archive_b"):
        folder = _write_virtual_archive(tmp_path, run_id, ["case_one"], passed=True)
        path = folder / "result.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        if invalid is None:
            data.pop(field)
        else:
            data[field] = invalid
        path.write_text(json.dumps(data), encoding="utf-8")
    result = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--summary-json"))
    assert result.exit_code == 2 and result.stdout == ""
    assert "cannot verify the baseline archive" in result.stderr
    assert "/private/path" not in result.stderr
    if invalid is not None:
        # Leave the legacy comparison contract unchanged.
        raw = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--json"))
        assert raw.exit_code == 0


def test_cli_pair_summary_treats_hex_fingerprints_as_case_insensitive(tmp_path):
    _write_virtual_archive(tmp_path, "archive_a", ["case_one"], passed=True)
    a = json.loads((tmp_path / "archive_a" / "result.json").read_text(encoding="utf-8"))
    _write_virtual_archive(tmp_path, "archive_b", ["case_one"], passed=True,
                           scenario_sha256=a["scenario_sha256"].upper(),
                           program_sha256=a["program_sha256"].upper())
    result = RUNNER.invoke(app, _cli(tmp_path, "compare", "archive_a", "archive_b", "--summary-json"))
    assert result.exit_code == 0
    assert json.loads(result.stdout)["same_recorded_program_fingerprint"] is True
