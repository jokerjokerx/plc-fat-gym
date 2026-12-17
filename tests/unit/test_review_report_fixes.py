"""Regression tests for the 2026-12 review report fixes (task-8).

Covers strict trace evidence integrity (missing/tampered trace is a hard
failure, never silently shortened), quality-report provenance and immutable
snapshots, quality-gate exit codes, and the version/help/footer contract.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from typer.testing import CliRunner

from plc_fat_gym import __version__
from plc_fat_gym.cli import app
from plc_fat_gym.core.engine import AcceptanceEngine
from plc_fat_gym.reports.evidence import (
    quality_exit_code,
    quality_failure_reasons,
    quality_status,
)
from plc_fat_gym.verification import AcceptanceOutcome, TestQualityReport

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
MOTOR_DIR = SCENARIOS_DIR / "motor_start_stop_001"
MOTOR_REFERENCE = MOTOR_DIR / "reference.st"
MOTOR_SYNTAX_ERROR = MOTOR_DIR / "defective_examples" / "syntax_error_sample.st"

RUNNER = CliRunner()


def _cli(artifacts_dir: Path, *args: str) -> list[str]:
    return [
        "--artifacts-dir",
        str(artifacts_dir),
        "--scenarios-dir",
        str(SCENARIOS_DIR),
        *args,
    ]


def _run_motor(tmp_path: Path, *extra: str) -> tuple[str, Path]:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(artifacts, "run", "motor_start_stop_001", str(MOTOR_REFERENCE), "--json", *extra),
    )
    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    return payload["run_id"], artifacts


# =============================================================================
# H-1: strict trace evidence
# =============================================================================


def test_report_command_fails_hard_when_a_trace_file_is_missing(tmp_path: Path) -> None:
    run_id, artifacts = _run_motor(tmp_path)
    run_dir = artifacts / run_id
    trace_files = sorted((run_dir / "traces").glob("*.jsonl"))
    assert trace_files
    trace_files[0].unlink()

    result = RUNNER.invoke(app, _cli(artifacts, "report", run_id, "--format", "both"))

    assert result.exit_code == 2
    assert "Error:" in result.output
    assert "missing trace file" in result.output
    assert trace_files[0].name in result.output


def test_report_command_fails_hard_when_trace_bytes_were_tampered(tmp_path: Path) -> None:
    run_id, artifacts = _run_motor(tmp_path)
    run_dir = artifacts / run_id
    trace_file = sorted((run_dir / "traces").glob("*.jsonl"))[0]
    trace_file.write_text(trace_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")

    result = RUNNER.invoke(app, _cli(artifacts, "report", run_id, "--format", "json"))

    assert result.exit_code == 2
    assert "Error:" in result.output
    assert "sha256 mismatch" in result.output or "canonical sha256 mismatch" in result.output


def test_report_command_fails_hard_when_aggregate_trace_is_missing(tmp_path: Path) -> None:
    run_id, artifacts = _run_motor(tmp_path)
    (artifacts / run_id / "trace.jsonl").unlink()

    result = RUNNER.invoke(app, _cli(artifacts, "report", run_id, "--format", "json"))

    assert result.exit_code == 2
    assert "aggregate trace.jsonl is missing" in result.output


def test_compile_failure_report_is_allowed_and_explicitly_has_no_trace(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app,
        _cli(
            artifacts,
            "run",
            "motor_start_stop_001",
            str(MOTOR_SYNTAX_ERROR),
            "--html",
            "--json",
        ),
    )
    assert result.exit_code != 0
    payload = json.loads(result.stdout)
    exported = json.loads(
        Path(payload["evidence"]["report_json_path"]).read_text(encoding="utf-8")
    )
    assert exported["trace_integrity"]["verified"] is True
    assert exported["trace_integrity"]["cases_with_trace"] == 0
    assert exported["trace_summary"] == []

    html_path = Path(payload["evidence"]["report_html_path"])
    html = html_path.read_text(encoding="utf-8")
    assert "No trace evidence" in html or "No test cases executed" in html
    assert "本次导出未附带轨迹数据" not in html


# =============================================================================
# H-2/H-3: quality provenance, snapshot and non-zero gate exit
# =============================================================================


def test_quality_cli_writes_provenance_and_immutable_snapshot(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app, _cli(artifacts, "quality", "motor_start_stop_001", "--html")
    )
    assert result.exit_code == 0, result.output

    quality_dir = artifacts / "quality" / "motor_start_stop_001"
    latest_json = quality_dir / "quality_report.json"
    latest_html = quality_dir / "quality_report.html"
    payload = json.loads(latest_json.read_text(encoding="utf-8"))

    assert payload["quality_status"] == "PASS"
    assert payload["quality_failure_reasons"] == []
    assert re.fullmatch(r"quality_motor_start_stop_001_\d{8}T\d{12}_[0-9a-f]{8}", payload["run_id"])
    assert payload["created_at"].endswith("Z")
    assert re.fullmatch(r"[0-9a-f]{64}", payload["scenario_sha256"])
    assert payload["provenance"]["run_id"] == payload["run_id"]
    assert payload["provenance"]["created_at"] == payload["created_at"]
    assert payload["provenance"]["scenario_sha256"] == payload["scenario_sha256"]
    assert payload["provenance"]["snapshot_dir"] == (
        f"quality/motor_start_stop_001/runs/{payload['run_id']}"
    )

    snapshot_dir = quality_dir / "runs" / payload["run_id"]
    snapshot_json = snapshot_dir / "quality_report.json"
    snapshot_html = snapshot_dir / "quality_report.html"
    assert snapshot_json.is_file() and snapshot_html.is_file()
    assert snapshot_json.read_bytes() == latest_json.read_bytes()
    assert snapshot_html.read_bytes() == latest_html.read_bytes()
    assert str(snapshot_json) in result.output
    assert str(snapshot_html) in result.output

    html = latest_html.read_text(encoding="utf-8")
    assert payload["run_id"] in html
    assert payload["created_at"] in html
    assert payload["scenario_sha256"] in html
    assert "docs/safety-boundaries.md" in html
    assert "Source SHA-256" in html
    assert "http://" not in html and "https://" not in html
    assert "<script" not in html.lower()


def test_quality_gate_failure_returns_nonzero_and_records_reasons(
    tmp_path: Path, monkeypatch
) -> None:
    def failing_quality(self, scenario_id: str, backend: str = "ironplc", scan_interval_ms=None, seed: int = 42):
        return TestQualityReport(
            scenario_id=scenario_id,
            backend_name="ironplc",
            backend_version="0.241.0",
            reference_passed=False,
            reference_outcome=None,
            total_samples=0,
            valid_non_equivalent_count=0,
            detected_count=0,
            missed_count=0,
            compile_error_count=0,
            equivalent_mutant_count=0,
            inconclusive_count=0,
            detection_rate=None,
            detection_rate_pct=None,
            missed_sample_ids=[],
            items=[],
        )

    monkeypatch.setattr(AcceptanceEngine, "evaluate_test_quality", failing_quality)
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(
        app, _cli(artifacts, "quality", "motor_start_stop_001", "--html")
    )

    assert result.exit_code == 1, result.output
    latest = json.loads(
        (artifacts / "quality" / "motor_start_stop_001" / "quality_report.json").read_text(
            encoding="utf-8"
        )
    )
    assert latest["quality_status"] == "FAIL"
    assert "reference_program_not_accepted" in latest["quality_failure_reasons"]
    assert "no_valid_non_equivalent_defects" in latest["quality_failure_reasons"]
    snapshot_dir = artifacts / "quality" / "motor_start_stop_001" / "runs" / latest["run_id"]
    assert (snapshot_dir / "quality_report.json").is_file()
    html = (snapshot_dir / "quality_report.html").read_text(encoding="utf-8")
    assert "FAIL" in html and "reference_program_not_accepted" in html


def test_quality_exit_code_contract_helpers() -> None:
    passing = TestQualityReport(
        scenario_id="demo",
        backend_name="ironplc",
        backend_version="1",
        reference_passed=True,
        reference_outcome=AcceptanceOutcome.ACCEPTED,
        total_samples=1,
        valid_non_equivalent_count=1,
        detected_count=1,
        missed_count=0,
        compile_error_count=0,
        equivalent_mutant_count=0,
        inconclusive_count=0,
        items=[],
    )
    assert quality_status(passing) == "PASS"
    assert quality_failure_reasons(passing) == []
    assert quality_exit_code(passing) == 0

    failing = passing.model_copy(update={"missed_count": 1, "detected_count": 0})
    assert quality_status(failing) == "FAIL"
    assert quality_exit_code(failing) == 1
    assert "missed_defects:1" in quality_failure_reasons(failing)


# =============================================================================
# H-4: version / help tail / offline footer
# =============================================================================


def test_version_command_and_help_tail() -> None:
    version = RUNNER.invoke(app, ["version"])
    assert version.exit_code == 0
    assert f"plc-fat-gym {__version__}" in version.output
    assert "docs/safety-boundaries.md" in version.output

    help_result = RUNNER.invoke(app, ["--help"])
    assert help_result.exit_code == 0
    assert "version" in help_result.output
    assert "docs/safety-boundaries.md" in help_result.output
    assert "simulation-only" in help_result.output.lower()
