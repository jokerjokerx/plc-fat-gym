"""The inventory describes explicit expectations, not execution or safety coverage."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from plc_fat_gym.cli import app
from plc_fat_gym.core.engine import AcceptanceEngine
from plc_fat_gym.scenarios import ScenarioLoader
from plc_fat_gym.scenarios.coverage import assertion_inventory

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = ROOT / "scenarios"
RUNNER = CliRunner()


def test_show_coverage_of_sparse_suite(tmp_path, monkeypatch):
    name = "auto_counter_004"
    target = tmp_path / "scenarios" / name
    shutil.copytree(SCENARIOS / name, target)
    tests_path = target / "tests.yaml"
    suite = yaml.safe_load(tests_path.read_text(encoding="utf-8"))
    cases = suite["test_cases"]
    for case in cases:
        for step in case["steps"]:
            step.pop("expect", None)
    # A zero is an assertion on Count, not a BOOL state; a repeated check
    # in one case increments the count but doesn't duplicate its case ID.
    cases[0]["steps"][0]["expect"] = {"Count": 0, "Running": False}
    cases[0]["steps"][1]["expect"] = {"Running": False}
    cases[1]["steps"][0]["expect"] = {"Count": 0}
    tests_path.write_text(yaml.safe_dump(suite, allow_unicode=True), encoding="utf-8")

    def unexpected_backend(*args, **kwargs):
        pytest.fail("a static scenario inventory must not start a PLC backend")

    monkeypatch.setattr(AcceptanceEngine, "_get_backend", unexpected_backend)
    artifacts = tmp_path / "unused-artifacts"
    args = ["--artifacts-dir", str(artifacts), "--scenarios-dir", str(target.parent),
            "show", name, "--coverage"]
    result = RUNNER.invoke(app, [*args, "--json"])
    assert result.exit_code == 0, result.output
    inventory = json.loads(result.stdout)
    assert inventory["kind"] == "static_output_assertions"
    assert (inventory["asserted_outputs"], inventory["declared_outputs"]) == (2, 3)
    assert inventory["unasserted_outputs"] == ["BatchFull"]
    assert inventory["single_state_bool_outputs"] == ["Running"]
    assert inventory["cases_without_assertions"] == [c["id"] for c in cases[2:]]
    rows = {r["output"]: r for r in inventory["outputs"]}
    assert rows["Count"]["assertion_count"] == 2
    assert rows["Count"]["expected_bool_values"] is None
    assert rows["Count"]["case_ids"] == [cases[0]["id"], cases[1]["id"]]
    assert rows["Running"]["expected_bool_values"] == [False]
    assert rows["Running"]["assertion_count"] == 2
    assert rows["Running"]["case_ids"] == [cases[0]["id"]]
    assert rows["BatchFull"]["expected_bool_values"] == []
    assert rows["BatchFull"]["assertion_count"] == 0
    text = RUNNER.invoke(app, args)
    assert text.exit_code == 0 and "2/3" in text.output and "Unasserted outputs: BatchFull" in text.output
    assert not artifacts.exists()


@pytest.mark.parametrize("scenario", sorted(p.parent.name for p in SCENARIOS.glob("*/scenario.yaml")))
def test_inventory_matches_independent_bundled_yaml_counts(scenario):
    bundle = ScenarioLoader(SCENARIOS).load_scenario(scenario)
    actual = assertion_inventory(bundle)
    data = yaml.safe_load((SCENARIOS / scenario / "tests.yaml").read_text(encoding="utf-8"))
    for row in actual["outputs"]:
        name = row["output"]
        hits = [(c["id"], s["expect"][name]) for c in data["test_cases"] for s in c["steps"]
                if name in s.get("expect", {})]
        assert row["assertion_count"] == len(hits)
        assert row["case_ids"] == list(dict.fromkeys(cid for cid, _ in hits))
        expected_states = sorted({v for _, v in hits if type(v) is bool})
        assert row["expected_bool_values"] == (expected_states if row["type"] == "BOOL" else None)
    assert len(actual["outputs"]) == len(bundle.spec.outputs)


def test_show_without_coverage_keeps_its_default_payload():
    result = RUNNER.invoke(app, ["show", "conveyor_sorting_001", "--json"])
    assert result.exit_code == 0
    payload = json.loads(result.stdout)
    assert "test_cases" in payload and "inputs" in payload
    assert "asserted_outputs" not in payload
