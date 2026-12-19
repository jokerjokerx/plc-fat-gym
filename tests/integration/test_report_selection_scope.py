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
    for fmt in ("both", "junit"):
        exported = runner.invoke(app, [*args, fmt])
        assert exported.exit_code == 0, exported.output
    root = tmp_path / run_id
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
