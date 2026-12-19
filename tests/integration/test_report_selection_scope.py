"""Offline readers must not mistake a successful selection for full virtual FAT."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from typer.testing import CliRunner

from plc_fat_gym.backends.ironplc import discover_ironplc
from plc_fat_gym.cli import app
from plc_fat_gym.core.engine import AcceptanceEngine

pytestmark = pytest.mark.skipif(
    not discover_ironplc().available, reason="creating the fixture evidence requires the real IronPLC toolchain"
)

SCENARIO = "conveyor_sorting_001"
CASES = Path(__file__).resolve().parents[2] / "scenarios" / SCENARIO
DEFECT = (CASES / "defective_examples/missing_sensor_fault_handler.st").read_text(encoding="utf-8")
CASE = "tc01_normal_start"


def offline_exports(tmp_path, run_id, monkeypatch):
    # Reviewing stored evidence must not probe a PLC backend or today's scenario.
    def not_needed(*args, **kwargs):
        pytest.fail("an offline review should not need the runtime or current scenario")

    monkeypatch.setattr(AcceptanceEngine, "_get_backend", not_needed)
    monkeypatch.setattr(AcceptanceEngine, "get_scenario", not_needed)
    runner = CliRunner()
    args = ["--artifacts-dir", str(tmp_path), "--scenarios-dir", str(tmp_path / "absent"),
            "report", run_id, "--format"]
    root = tmp_path / run_id
    before = {p.relative_to(root) for p in root.rglob("*")}
    reviewed = runner.invoke(app, [*args, "summary-json"])
    assert reviewed.exit_code == 0 and reviewed.stderr == "", reviewed.output
    assert {p.relative_to(root) for p in root.rglob("*")} == before
    saved = json.loads((root / "result.json").read_text(encoding="utf-8"))
    summary = json.loads(reviewed.stdout)
    assert summary["recorded_outcome"] == saved["outcome"]
    assert summary["case_scope"] == saved.get("case_scope", "unknown")
    assert summary["trace_cases_verified"] == sum(
        1 for c in saved["test_results"] if c["completed_scans"] > 0
    )
    for fmt in ("both", "junit"):
        exported = runner.invoke(app, [*args, fmt])
        assert exported.exit_code == 0, exported.output
    return (json.loads((root / "report.json").read_text(encoding="utf-8")),
            (root / "report.html").read_text(encoding="utf-8"),
            ET.parse(root / "junit.xml").getroot(), exported.output)


@pytest.mark.parametrize(("selection", "scope", "outcome", "passed", "total", "summary"),
    [
        ([CASE, CASE], "subset", "ACCEPTED", 1, 1, "Selected subset only: 1/7; case results: 1"),
        (None, "full", "REJECTED", 5, 7, "Full suite selected: 7/7; case results: 7"),
        ([], "subset", "INCONCLUSIVE", 0, 0, "Selected subset only: 0/7; case results: 0"),
    ],
)
def test_original_case_scope_survives_offline_export(tmp_path, monkeypatch, selection, scope,
                                                    outcome, passed, total, summary):
    with AcceptanceEngine(artifacts_dir=tmp_path) as engine:
        run = engine.run_scenario(SCENARIO, DEFECT, test_case_ids=selection)
    assert (run.outcome.value, run.passed_cases, run.total_cases) == (outcome, passed, total)
    payload, html, xml, console = offline_exports(tmp_path, run.run_id, monkeypatch)
    assert payload["outcome"] == outcome
    assert payload["case_scope"] == payload["report"]["case_scope"] == scope
    assert payload["declared_case_count"] == 7
    assert payload["selected_case_ids"] == [r.test_case_id for r in run.test_results]
    assert summary in html and summary in console
    assert xml.find("properties/property[@name='case_scope_summary']").get("value") == summary
    if scope == "subset":
        assert summary in xml.get("name")
    else:
        assert xml.get("name") == SCENARIO


def test_failed_compilation_reports_intended_selection_but_no_case_results(tmp_path, monkeypatch):
    broken = (CASES.parent / "motor_start_stop_001/defective_examples/syntax_error_sample.st").read_text(encoding="utf-8")
    with AcceptanceEngine(artifacts_dir=tmp_path) as engine:
        run = engine.run_scenario(SCENARIO, broken, test_case_ids=[CASE])
    assert not run.compilation_passed and not run.test_results
    payload, html, xml, _ = offline_exports(tmp_path, run.run_id, monkeypatch)
    assert payload["case_scope"] == "subset" and payload["selected_case_ids"] == [CASE]
    assert "Selected subset only: 1/7; case results: 0" in html
    assert xml.find("testcase/error") is not None


def test_legacy_run_scope_remains_unknown_without_scenario_or_runtime(tmp_path, monkeypatch):
    with AcceptanceEngine(artifacts_dir=tmp_path) as engine:
        run = engine.run_scenario(SCENARIO, DEFECT, test_case_ids=[CASE])
    snapshot = tmp_path / run.run_id / "result.json"
    legacy = json.loads(snapshot.read_text(encoding="utf-8"))
    for key in ("case_scope", "selected_case_ids", "declared_case_count"):
        legacy.pop(key)
    snapshot.write_text(json.dumps(legacy), encoding="utf-8")
    payload, html, xml, console = offline_exports(tmp_path, run.run_id, monkeypatch)
    assert payload["outcome"] == "ACCEPTED" and payload["case_scope"] == "unknown"
    assert payload["selected_case_ids"] is None and payload["declared_case_count"] is None
    assert "Scope unknown (not recorded)" in html and "Scope unknown" in xml.get("name")
    assert "Scope unknown" in console


def test_summary_emits_no_partial_output_when_saved_trace_is_missing(tmp_path):
    with AcceptanceEngine(artifacts_dir=tmp_path) as engine:
        run = engine.run_scenario(SCENARIO, DEFECT, test_case_ids=[CASE])
    root = tmp_path / run.run_id
    (root / "traces" / f"{CASE}.jsonl").unlink()
    before = {p.relative_to(root) for p in root.rglob("*")}
    report = CliRunner().invoke(app, ["--artifacts-dir", str(tmp_path), "report", run.run_id,
                                     "--format", "summary-json"])
    assert report.exit_code == 2 and report.stdout == ""
    assert "missing trace file" in report.stderr
    assert {p.relative_to(root) for p in root.rglob("*")} == before


def test_cli_compare_does_not_present_disjoint_virtual_runs_as_no_regressions(tmp_path, monkeypatch):
    with AcceptanceEngine(artifacts_dir=tmp_path) as engine:
        full = engine.run_scenario(SCENARIO, DEFECT)
        left = engine.run_scenario(SCENARIO, DEFECT, test_case_ids=[CASE])
        right = engine.run_scenario(SCENARIO, DEFECT, test_case_ids=["tc02_normal_stop"])
    assert (full.outcome.value, full.passed_cases, full.total_cases) == ("REJECTED", 5, 7)
    assert (left.outcome.value, left.passed_cases, left.total_cases) == ("ACCEPTED", 1, 1)
    assert (right.outcome.value, right.passed_cases, right.total_cases) == ("ACCEPTED", 1, 1)
    assert full.program_sha256 == left.program_sha256 == right.program_sha256

    def offline(*args, **kwargs):
        pytest.fail("reviewing a stored comparison cannot start the runtime or reload a scenario")

    monkeypatch.setattr(AcceptanceEngine, "_get_backend", offline)
    monkeypatch.setattr(AcceptanceEngine, "get_scenario", offline)
    runner = CliRunner()
    command = ["--artifacts-dir", str(tmp_path), "--scenarios-dir", str(tmp_path / "absent"), "compare"]
    partial = runner.invoke(app, [*command, full.run_id, left.run_id, "--json"])
    assert partial.exit_code == 0 and partial.stderr == ""
    payload = json.loads(partial.stdout)
    assert payload["passed_delta"] == -4  # Retain the old raw totals for callers.
    assert payload["comparison_scope"] == {
        "selection_relation": "overlap", "status": "shared_results_only",
        "a": {"case_scope": "full", "declared_case_count": 7, "selected_case_count": 7, "case_result_count": 7},
        "b": {"case_scope": "subset", "declared_case_count": 7, "selected_case_count": 1, "case_result_count": 1},
        "shared_selected_case_count": 1, "shared_result_count": 1,
    }
    disjoint_json = runner.invoke(app, [*command, left.run_id, right.run_id, "--json"])
    assert disjoint_json.exit_code == 0
    payload = json.loads(disjoint_json.stdout)
    assert payload["passed_delta"] == 0 and payload["regressions"] == []
    assert payload["comparison_scope"]["status"] == "not_comparable"
    assert payload["comparison_scope"]["shared_result_count"] == 0
    disjoint_text = runner.invoke(app, [*command, left.run_id, right.run_id])
    assert disjoint_text.exit_code == 0
    assert "No shared case results; not comparable" in disjoint_text.stdout
    assert "Regressions:   n/a (no shared case results)" in disjoint_text.stdout
    assert "Regressions:   none" not in disjoint_text.stdout
