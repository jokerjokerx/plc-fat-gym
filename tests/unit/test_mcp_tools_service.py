"""In-process tests for the MCP tool service layer, server factory and entrypoint.

The protocol-level stdio tests live in ``tests/integration/test_mcp_protocol.py``
and drive the server in a child process.  These complementary in-process tests
exercise every ``PlcFatGymTools`` method directly (including guard / error
branches) and the ``create_mcp_server`` / ``run_stdio_server`` / ``__main__``
wiring so the MCP layer itself is measured by coverage and regression-guarded.
"""

from __future__ import annotations

import hashlib
import importlib
from pathlib import Path
from typing import Any

import pytest

from plc_fat_gym.core.engine import AcceptanceEngine
from plc_fat_gym.core.session import SandboxViolationError
from plc_fat_gym.mcp_server import (
    MAX_SUITE_ITEMS,
    MAX_TRACE_ROWS,
    SERVER_NAME,
    SERVER_VERSION,
    create_mcp_server,
    run_stdio_server,
)
from plc_fat_gym.mcp_server.tools import PlcFatGymTools
from plc_fat_gym.scenarios import ScenarioValidationError

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
MOTOR_DIR = SCENARIOS_DIR / "motor_start_stop_001"
CONVEYOR_DIR = SCENARIOS_DIR / "conveyor_sorting_001"
MOTOR_REFERENCE = MOTOR_DIR / "reference.st"
MOTOR_MISSING_LATCH = MOTOR_DIR / "defective_examples" / "missing_latch.st"
MOTOR_SYNTAX_ERROR = MOTOR_DIR / "defective_examples" / "syntax_error_sample.st"
CONVEYOR_REFERENCE = CONVEYOR_DIR / "reference.st"


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@pytest.fixture()
def tools_service(tmp_path: Path):
    engine = AcceptanceEngine(
        scenarios_dir=SCENARIOS_DIR, artifacts_dir=tmp_path / "artifacts"
    )
    try:
        yield PlcFatGymTools(engine), tmp_path
    finally:
        engine.close()


def _assert_error(payload: dict[str, Any], error_type: str) -> None:
    assert payload["ok"] is False
    assert payload["error_type"] == error_type, payload
    assert isinstance(payload["message"], str) and payload["message"]


# =============================================================================
# Introspection tools + guard / error-classification branches
# =============================================================================


def test_tools_introspection_and_argument_guards(tools_service) -> None:
    tools, tmp_path = tools_service

    scenarios = tools.list_scenarios()
    assert scenarios["ok"] is True and scenarios["count"] == 5
    assert {item["id"] for item in scenarios["scenarios"]} == {
        "auto_counter_004",
        "conveyor_sorting_001",
        "motor_start_stop_001",
        "multi_conveyor_005",
        "traffic_light_003",
    }

    scenario = tools.get_scenario("motor_start_stop_001")
    assert scenario["ok"] is True
    assert scenario["id"] == "motor_start_stop_001"
    assert scenario["test_case_count"] == 8
    assert scenario["defect_sample_count"] == 5
    assert scenario["scenario"]["id"] == "motor_start_stop_001"
    assert scenario["environment"]["simulation_only"] is True
    assert scenario["has_reference_program"] is True
    assert len(scenario["test_cases"]) == 8
    assert all("expect_step_count" in case for case in scenario["test_cases"])
    assert len(scenario["inputs"]) >= 1 and len(scenario["outputs"]) >= 1

    io_schema = tools.get_io_schema("motor_start_stop_001")
    assert io_schema["ok"] is True
    assert io_schema["scenario_id"] == "motor_start_stop_001"
    assert io_schema["inputs"]["Start"]["type"] == "BOOL"
    assert "Motor" in io_schema["outputs"]

    backends = tools.list_backends()
    assert backends["ok"] is True and backends["count"] >= 1
    iron = next(item for item in backends["backends"] if item["backend_name"] == "ironplc")
    assert iron["backend_version"] == "0.241.0"
    assert iron["available"] is True
    assert "binary_paths" not in iron

    # ---- argument guards: invalid_argument
    _assert_error(tools.get_scenario(123), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.get_scenario("   "), "invalid_argument")
    _assert_error(tools.get_io_schema(""), "invalid_argument")
    _assert_error(tools.get_test_results(123), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.get_trace(""), "invalid_argument")
    _assert_error(tools.get_trace("run_x", start_scan=-1), "invalid_argument")
    _assert_error(tools.get_trace("run_x", start_scan=True), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.get_trace("run_x", start_scan=5, end_scan=4), "invalid_argument")
    _assert_error(tools.get_trace("run_x", max_rows=0), "invalid_argument")
    _assert_error(tools.get_trace("run_x", max_rows="10"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.compare_runs("", "b"), "invalid_argument")
    _assert_error(tools.compare_runs("a", 123), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.export_report("run_x", "pdf"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(
        tools.evaluate_test_quality("motor_start_stop_001", scan_interval_ms=0),
        "invalid_argument",
    )
    _assert_error(tools.evaluate_test_quality("motor_start_stop_001", backend=" "), "invalid_argument")

    # ---- sandbox_violation
    _assert_error(tools.get_test_results("../secret"), "sandbox_violation")
    _assert_error(tools.export_report("..", "both"), "sandbox_violation")
    _assert_error(tools.export_report("../escape", "json"), "sandbox_violation")
    _assert_error(tools.get_trace("../escape"), "sandbox_violation")

    # ---- scenario_validation_error
    _assert_error(tools.get_scenario("../../etc/passwd"), "scenario_validation_error")
    _assert_error(tools.get_scenario("a/b"), "scenario_validation_error")
    _assert_error(tools.get_io_schema("../motor"), "scenario_validation_error")
    _assert_error(tools.evaluate_test_quality("not a valid id"), "scenario_validation_error")
    _assert_error(tools.get_scenario("does_not_exist"), "scenario_validation_error")

    # ---- not_found
    _assert_error(tools.get_test_results("no_such_run_001"), "not_found")
    _assert_error(tools.get_trace("no_such_run_001"), "not_found")
    _assert_error(tools.export_report("no_such_run_001", "both"), "not_found")
    _assert_error(tools.compare_runs("no_such_run_001", "no_such_run_002"), "not_found")

    # ---- generic internal_error branch + path scrub + truncation
    internal = tools._error_payload(
        RuntimeError(
            f"boom at {tmp_path / 'artifacts'} and C:\\secret\\x.txt " + "A" * 1000
        )
    )
    assert internal["ok"] is False
    assert internal["error_type"] == "internal_error"
    assert "<managed-root>" in internal["message"]
    assert "<path>" in internal["message"]
    assert len(internal["message"]) <= 600

    for exc, expected in [
        (SandboxViolationError("blocked"), "sandbox_violation"),
        (ScenarioValidationError("bad scenario"), "scenario_validation_error"),
        (FileNotFoundError("gone"), "not_found"),
        (KeyError("missing"), "not_found"),
        (ValueError("bad value"), "invalid_argument"),
        (TypeError("bad type"), "invalid_argument"),
        (RuntimeError("kaput"), "internal_error"),
    ]:
        payload = tools._error_payload(exc)
        assert payload["ok"] is False and payload["error_type"] == expected


# =============================================================================
# validate_program / compile_program / run_scenario / trace / compare / export
# =============================================================================


def test_tools_validate_compile_and_guard_branches(tools_service) -> None:
    tools, _tmp_path = tools_service
    reference = _source(MOTOR_REFERENCE)
    syntax_bad = _source(MOTOR_SYNTAX_ERROR)

    valid = tools.validate_program(reference, "motor_start_stop_001", "ironplc")
    assert valid["ok"] is True and valid["valid"] is True
    assert valid["diagnostics"] == []
    assert valid["backend_name"] == "ironplc"
    assert valid["backend_version"] == "0.241.0"
    assert valid["scenario_id"] == "motor_start_stop_001"

    plain_valid = tools.validate_program(reference)
    assert plain_valid["ok"] is True and plain_valid["scenario_id"] is None

    invalid = tools.validate_program(syntax_bad)
    assert invalid["ok"] is False and invalid["valid"] is False
    assert invalid["diagnostics"]
    assert invalid["diagnostics"][0]["severity"] == "error"

    _assert_error(tools.validate_program(123), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.validate_program(reference, backend=""), "invalid_argument")
    _assert_error(tools.validate_program(reference, scenario_id=5), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.validate_program(reference, backend="not_a_backend"), "invalid_argument")
    _assert_error(tools.validate_program(reference, scenario_id="../x"), "scenario_validation_error")

    compiled = tools.compile_program(reference, "svc_ref", "motor_start_stop_001", "ironplc")
    assert compiled["ok"] is True and compiled["compiled"] is True
    assert compiled["program_id"] == "svc_ref"
    assert compiled["backend_name"] == "ironplc"
    assert compiled["backend_version"] == "0.241.0"
    assert compiled["diagnostics"] == []
    assert compiled["program_sha256"] == hashlib.sha256(reference.encode("utf-8")).hexdigest()
    assert "composed_source" not in compiled["metadata"]
    assert "run_scenario" in compiled["note"]

    compiled_bad = tools.compile_program(syntax_bad, "svc_bad")
    assert compiled_bad["ok"] is False and compiled_bad["compiled"] is False
    assert compiled_bad["diagnostics"]

    _assert_error(tools.compile_program(123, "x"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.compile_program(reference, " "), "invalid_argument")
    _assert_error(tools.compile_program(reference, "../escape"), "sandbox_violation")
    _assert_error(tools.compile_program(reference, "x", scenario_id="../x"), "scenario_validation_error")
    _assert_error(tools.compile_program(reference, "x", backend="nope"), "invalid_argument")


def test_tools_run_scenario_evidence_trace_compare_export(tools_service) -> None:
    tools, tmp_path = tools_service
    artifacts = tmp_path / "artifacts"
    reference = _source(MOTOR_REFERENCE)
    missing_latch = _source(MOTOR_MISSING_LATCH)

    ref_run = tools.run_scenario(
        "motor_start_stop_001",
        reference,
        program_id="svc_ref",
        backend="ironplc",
        seed=7,
    )
    assert ref_run["ok"] is True
    assert ref_run["outcome"] == "ACCEPTED"
    assert ref_run["accepted"] is True
    assert ref_run["passed_cases"] == 8 and ref_run["total_cases"] == 8
    assert ref_run["failed_cases"] == 0
    assert ref_run["seed"] == 7
    assert ref_run["report"]["run_id"] == ref_run["run_id"]
    assert "ACCEPTED" in ref_run["console_report"]
    run_ref_id = ref_run["run_id"]
    evidence = ref_run["evidence"]
    assert Path(evidence["report_html_path"]).is_file()
    assert Path(evidence["report_json_path"]).is_file()
    assert Path(evidence["report_html_path"]).is_relative_to(artifacts)
    assert Path(evidence["report_json_path"]).is_relative_to(artifacts)

    bad_run = tools.run_scenario(
        "motor_start_stop_001",
        missing_latch,
        program_id="svc_bad",
        test_case_ids=["tc01_initial_state", "tc02_start_latch_hold"],
        scan_interval_ms=20,
    )
    assert bad_run["ok"] is True
    assert bad_run["outcome"] == "REJECTED"
    assert bad_run["accepted"] is False
    assert bad_run["total_cases"] == 2
    assert bad_run["failed_cases"] >= 1
    assert bad_run["scan_interval_ms"] == 20
    assert bad_run["first_failure"] is not None
    assert "REJECTED" in bad_run["console_report"]
    run_bad_id = bad_run["run_id"]
    assert run_bad_id != run_ref_id

    _assert_error(tools.run_scenario("", reference), "invalid_argument")
    _assert_error(tools.run_scenario("motor_start_stop_001", 123), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, program_id=""), "invalid_argument")
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, backend=" "), "invalid_argument")
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, seed="x"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, scan_interval_ms=0), "invalid_argument")
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, scan_interval_ms=10001), "invalid_argument")
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, test_case_ids="tc01"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, test_case_ids=[1]), "invalid_argument")  # type: ignore[list-item]
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, backend="not_a_backend"), "invalid_argument")
    _assert_error(tools.run_scenario("../bad", reference), "scenario_validation_error")
    _assert_error(tools.run_scenario("motor_start_stop_001", reference, program_id="../bad"), "sandbox_violation")

    persisted = tools.get_test_results(run_ref_id)
    assert persisted["ok"] is True
    assert persisted["run_id"] == run_ref_id
    assert persisted["outcome"] == "ACCEPTED"
    assert persisted["passed_cases"] == 8 and persisted["total_cases"] == 8
    assert persisted["report"]["run_id"] == run_ref_id

    # ---- get_trace: unbounded default, scan range, truncation, clamp branch
    everything = tools.get_trace(run_ref_id)
    assert everything["ok"] is True
    assert everything["test_case_id"] is None
    assert everything["returned_rows"] == everything["total_rows"]
    assert everything["truncated"] is False
    assert everything["max_rows_clamped"] is False
    assert everything["max_rows"] == 200
    assert everything["total_rows"] > 0

    sliced = tools.get_trace(
        run_ref_id,
        test_case_id="tc01_initial_state",
        start_scan=0,
        end_scan=2,
        max_rows=MAX_TRACE_ROWS + 500,
    )
    assert sliced["ok"] is True
    assert sliced["max_rows"] == MAX_TRACE_ROWS
    assert sliced["max_rows_limit"] == MAX_TRACE_ROWS
    assert sliced["max_rows_clamped"] is True
    assert [row["scan"] for row in sliced["rows"]] == [0, 1]
    assert sliced["returned_rows"] == 2
    assert sliced["truncated"] is False

    truncated = tools.get_trace(run_ref_id, max_rows=1)
    assert truncated["ok"] is True
    assert truncated["max_rows"] == 1
    assert truncated["returned_rows"] == 1
    assert truncated["total_rows"] > 1
    assert truncated["truncated"] is True

    # ---- compare_runs (both directions)
    regressed = tools.compare_runs(run_ref_id, run_bad_id)
    assert regressed["ok"] is True
    assert regressed["outcome_a"] == "ACCEPTED"
    assert regressed["outcome_b"] == "REJECTED"
    assert regressed["passed_delta"] < 0
    assert regressed["regressions"]
    assert regressed["fixes"] == []
    assert regressed["summary"]["regressions"] == regressed["regressions"]
    assert regressed["comparison"]["run_id_a"] == run_ref_id

    fixed = tools.compare_runs(run_bad_id, run_ref_id)
    assert fixed["ok"] is True
    assert fixed["passed_delta"] > 0
    assert fixed["fixes"] == regressed["regressions"]
    assert fixed["regressions"] == []

    # ---- export_report: all format branches
    both = tools.export_report(run_ref_id, "both")
    assert both["ok"] is True
    assert both["format"] == "both"
    assert Path(both["html_path"]).is_file() and Path(both["json_path"]).is_file()
    assert Path(both["html_path"]).is_relative_to(artifacts)
    assert Path(both["json_path"]).is_relative_to(artifacts)
    html = Path(both["html_path"]).read_text(encoding="utf-8")
    assert "ACCEPTED" in html and "<script" not in html.lower()

    only_html = tools.export_report(run_ref_id, "html")
    assert only_html["ok"] is True
    assert Path(only_html["html_path"]).is_file()
    assert only_html["json_path"] is None

    only_json = tools.export_report(run_ref_id, "json")
    assert only_json["ok"] is True
    assert only_json["html_path"] is None
    assert Path(only_json["json_path"]).is_file()
    exported = __import__("json").loads(Path(only_json["json_path"]).read_text(encoding="utf-8"))
    assert exported["kind"] == "acceptance_run"
    assert exported["outcome"] == "ACCEPTED"
    assert exported["run_id"] == run_ref_id

    _assert_error(tools.export_report(run_ref_id, "xml"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.export_report("no_such_run_123", "both"), "not_found")


# =============================================================================
# run_suite + evaluate_test_quality in-process
# =============================================================================


def test_tools_run_suite_executes_and_guards(tools_service) -> None:
    tools, tmp_path = tools_service
    artifacts = tmp_path / "artifacts"
    items = [
        {
            "scenario_id": "motor_start_stop_001",
            "source_code": _source(MOTOR_REFERENCE),
            "program_id": "svc_suite_motor",
        },
        {
            "scenario_id": "conveyor_sorting_001",
            "source_code": _source(CONVEYOR_REFERENCE),
            "program_id": "svc_suite_conveyor",
        },
    ]
    suite = tools.run_suite(items, backend="ironplc", seed=11)
    assert suite["ok"] is True
    assert suite["suite_id"].startswith("suite_")
    assert suite["backend_name"] == "ironplc"
    assert suite["total_scenarios"] == 2
    assert suite["accepted_scenarios"] == 2
    assert suite["rejected_scenarios"] == 0
    assert [item["program_id"] for item in suite["results"]] == [
        "svc_suite_motor",
        "svc_suite_conveyor",
    ]
    for result in suite["results"]:
        assert result["outcome"] == "ACCEPTED" and result["accepted"] is True
        assert result["passed_cases"] == result["total_cases"]
        assert result["report"]["run_id"] == result["run_id"]
        assert Path(result["evidence"]["report_html_path"]).is_file()
        assert Path(result["evidence"]["report_json_path"]).is_file()
        assert Path(result["evidence"]["report_json_path"]).is_relative_to(artifacts)
    assert suite["results"][0]["scenario_id"] == "motor_start_stop_001"
    assert suite["results"][1]["scenario_id"] == "conveyor_sorting_001"

    # default program_id fallback and default args
    defaulted = tools.run_suite(
        [{"scenario_id": "motor_start_stop_001", "source_code": _source(MOTOR_REFERENCE)}]
    )
    assert defaulted["ok"] is True
    assert defaulted["results"][0]["program_id"] == "candidate"

    _assert_error(tools.run_suite([]), "invalid_argument")
    _assert_error(tools.run_suite("not-a-list"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.run_suite(["not-an-object"]), "invalid_argument")  # type: ignore[list-item]
    _assert_error(
        tools.run_suite([{"scenario_id": "motor_start_stop_001"}]), "invalid_argument"
    )
    _assert_error(
        tools.run_suite([{"scenario_id": 1, "source_code": "x"}]), "invalid_argument"  # type: ignore[dict-item]
    )
    _assert_error(
        tools.run_suite([{"scenario_id": "motor_start_stop_001", "source_code": 5}]),  # type: ignore[dict-item]
        "invalid_argument",
    )
    _assert_error(
        tools.run_suite(
            [{"scenario_id": "motor_start_stop_001", "source_code": "x", "program_id": 5}]  # type: ignore[dict-item]
        ),
        "invalid_argument",
    )
    _assert_error(
        tools.run_suite(
            [{"scenario_id": "motor_start_stop_001", "source_code": "x"}] * (MAX_SUITE_ITEMS + 1)
        ),
        "invalid_argument",
    )
    _assert_error(tools.run_suite(items, backend=" "), "invalid_argument")
    _assert_error(tools.run_suite(items, scan_interval_ms=0), "invalid_argument")
    _assert_error(tools.run_suite(items, seed="x"), "invalid_argument")  # type: ignore[arg-type]
    _assert_error(tools.run_suite(items, backend="not_a_backend"), "invalid_argument")


def test_tools_evaluate_test_quality_in_process(tools_service) -> None:
    tools, _tmp_path = tools_service
    result = tools.evaluate_test_quality("motor_start_stop_001", backend="ironplc", seed=42)
    assert result["ok"] is True
    assert result["scenario_id"] == "motor_start_stop_001"
    assert result["backend_name"] == "ironplc"
    assert result["backend_version"] == "0.241.0"
    assert result["reference_passed"] is True
    assert result["reference_outcome"] == "ACCEPTED"
    assert result["total_samples"] == 5
    assert result["valid_non_equivalent_count"] == 3
    assert result["detected_count"] == 3
    assert result["missed_count"] == 0
    assert result["compile_error_count"] == 1
    assert result["equivalent_mutant_count"] == 1
    assert result["inconclusive_count"] == 0
    assert result["detection_rate"] == 1.0
    assert result["detection_rate_pct"] == 100.0
    assert result["excluded_from_denominator"] == {
        "compile_error": 1,
        "equivalent_mutant": 1,
        "inconclusive": 0,
    }
    assert result["report"]["scenario_id"] == "motor_start_stop_001"
    by_id = {item["sample_id"]: item for item in result["items"]}
    assert by_id["syntax_error_sample"]["observed_category"] == "compile_error"
    assert by_id["equivalent_refactor"]["observed_category"] == "equivalent_mutant"
    assert by_id["missing_latch"]["detected"] is True


# =============================================================================
# Server factory / stdio launcher / module entrypoint wiring
# =============================================================================


def test_mcp_server_factory_and_stdio_launcher(monkeypatch, tmp_path: Path) -> None:
    from mcp.server.mcpserver import MCPServer

    server = create_mcp_server(
        scenarios_dir=SCENARIOS_DIR, artifacts_dir=tmp_path / "artifacts"
    )
    assert isinstance(server, MCPServer)
    assert SERVER_NAME == "plc-fat-gym"
    assert SERVER_VERSION == "0.1.1"

    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def fake_run(self, *args, **kwargs):
        calls.append((args, kwargs))
        return None

    monkeypatch.setattr(MCPServer, "run", fake_run)
    run_stdio_server(
        scenarios_dir=SCENARIOS_DIR, artifacts_dir=tmp_path / "artifacts2"
    )
    assert calls == [((), {"transport": "stdio"})]


def test_mcp_module_entrypoint_parses_directories_and_delegates(
    monkeypatch, tmp_path: Path
) -> None:
    main_module = importlib.import_module("plc_fat_gym.mcp_server.__main__")

    parsed = main_module._parse_args(
        ["--scenarios-dir", "scen_dir", "--artifacts-dir", "art_dir"]
    )
    assert parsed.scenarios_dir == Path("scen_dir")
    assert parsed.artifacts_dir == Path("art_dir")
    defaults = main_module._parse_args([])
    assert defaults.scenarios_dir is None and defaults.artifacts_dir is None

    calls: list[dict[str, Any]] = []

    def fake_run_stdio_server(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(main_module, "run_stdio_server", fake_run_stdio_server)
    main_module.main(
        [
            "--scenarios-dir",
            str(tmp_path / "scen"),
            "--artifacts-dir",
            str(tmp_path / "art"),
        ]
    )
    assert calls == [
        {
            "scenarios_dir": tmp_path / "scen",
            "artifacts_dir": tmp_path / "art",
        }
    ]

    calls.clear()
    main_module.main([])
    assert calls == [{"scenarios_dir": None, "artifacts_dir": None}]
