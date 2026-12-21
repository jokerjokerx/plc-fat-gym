"""Real MCP 2.x protocol-level integration tests over a stdio subprocess.

Every test launches ``python -m plc_fat_gym.mcp_server --scenarios-dir ...
--artifacts-dir <tmp_path>`` as a real child process and drives it through the
official ``mcp`` client (``stdio_client`` + ``ClientSession``).  All artifacts
land under ``tmp_path`` and every acceptance verdict comes from the real
IronPLC toolchain.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_DIR = ROOT / "scenarios"
CONVEYOR_DIR = SCENARIOS_DIR / "conveyor_sorting_001"
MOTOR_DIR = SCENARIOS_DIR / "motor_start_stop_001"
CONVEYOR_REFERENCE = CONVEYOR_DIR / "reference.st"
CONVEYOR_DEFECT = CONVEYOR_DIR / "defective_examples" / "missing_sensor_fault_handler.st"
MOTOR_REFERENCE = MOTOR_DIR / "reference.st"

EXPECTED_TOOLS = {
    "list_scenarios",
    "get_scenario",
    "get_io_schema",
    "list_backends",
    "validate_program",
    "compile_program",
    "run_scenario",
    "run_suite",
    "get_test_results",
    "get_trace",
    "compare_runs",
    "export_report",
    "evaluate_test_quality",
}

FORBIDDEN_PARAMETER_NAMES = {
    "host",
    "hosts",
    "hostname",
    "ip",
    "ip_address",
    "ipaddress",
    "plc_ip",
    "addr",
    "address",
    "port",
    "ports",
    "url",
    "uri",
    "endpoint",
    "endpoints",
    "modbus",
    "modbus_host",
    "modbus_port",
    "plc_address",
    "device_ip",
    "target",
    "target_host",
    "target_ip",
    "socket",
    "tcp",
    "udp",
    "serial_port",
    "com_port",
    "plc",
}


def _source(path: Path) -> str:
    return path.read_text(encoding="utf-8")


@asynccontextmanager
async def _mcp_session(artifacts_dir: Path) -> AsyncIterator[tuple[ClientSession, Any]]:
    # The MCP stdio client merges only extra variables over a fixed default
    # environment.  CI installs IronPLC outside the checkout and advertises it
    # through this variable, so forward it explicitly; the Windows matrix uses
    # the project-local .tools directory and may not set it.
    extra_env: dict[str, str] = {}
    ironplc_dir = os.environ.get("PLC_FAT_GYM_IRONPLC_DIR")
    if ironplc_dir:
        extra_env["PLC_FAT_GYM_IRONPLC_DIR"] = ironplc_dir
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "plc_fat_gym.mcp_server",
            "--scenarios-dir",
            str(SCENARIOS_DIR),
            "--artifacts-dir",
            str(artifacts_dir),
        ],
        cwd=str(ROOT),
        env=extra_env or None,
    )
    async with stdio_client(params) as (read_stream, write_stream):
        async with ClientSession(
            read_stream, write_stream, read_timeout_seconds=240
        ) as session:
            init = await session.initialize()
            yield session, init


async def _call(session: ClientSession, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    result = await session.call_tool(name, arguments or {})
    assert result.is_error is False, f"{name} raised protocol-level tool error: {result}"
    assert result.content, f"{name} returned no content blocks"
    text = result.content[0].text
    payload = json.loads(text)
    assert isinstance(payload, dict), f"{name} must return a JSON object"
    return payload


def _collect_schema_property_names(node: Any, found: set[str]) -> None:
    if isinstance(node, dict):
        properties = node.get("properties")
        if isinstance(properties, dict):
            for prop_name, prop_schema in properties.items():
                found.add(str(prop_name).lower())
                _collect_schema_property_names(prop_schema, found)
        for key, value in node.items():
            if key != "properties":
                _collect_schema_property_names(value, found)
    elif isinstance(node, list):
        for item in node:
            _collect_schema_property_names(item, found)


# =============================================================================
# 1. Real initialize handshake + exactly 13 tools registered
# =============================================================================


async def test_mcp_initialize_handshake_and_exactly_13_tools(tmp_path: Path) -> None:
    async with _mcp_session(tmp_path / "artifacts") as (session, init):
        assert init.protocol_version
        assert init.server_info.name == "plc-fat-gym"
        assert init.server_info.version == "0.1.1"

        instructions = (init.instructions or "").lower()
        assert "simulation-only" in instructions
        assert "no physical hardware access" in instructions
        assert "no host, ip, port, url or endpoint parameters" in instructions
        assert "iec 61508 / iso 13849" in instructions or "not an iec 61508" in instructions

        listed = await session.list_tools()
        names = [tool.name for tool in listed.tools]
        assert len(names) == 13
        assert len(set(names)) == 13
        assert set(names) == EXPECTED_TOOLS

        for tool in listed.tools:
            assert isinstance(tool.input_schema, dict)
            assert tool.input_schema.get("type") == "object"
            assert tool.description
            assert "simulation-only" in tool.description.lower()
            assert tool.annotations is not None
            assert tool.annotations.open_world_hint is False
            assert tool.annotations.destructive_hint is False


# =============================================================================
# 2. Security schema audit: zero hardware / network scan parameters
# =============================================================================


async def test_mcp_tool_input_schemas_have_no_hardware_or_network_parameters(
    tmp_path: Path,
) -> None:
    async with _mcp_session(tmp_path / "artifacts") as (session, _init):
        listed = await session.list_tools()
        assert len(listed.tools) == 13

        all_property_names: set[str] = set()
        for tool in listed.tools:
            found: set[str] = set()
            _collect_schema_property_names(tool.input_schema, found)
            all_property_names.update(found)
            forbidden = found & FORBIDDEN_PARAMETER_NAMES
            assert forbidden == set(), f"{tool.name} exposes forbidden parameters: {sorted(forbidden)}"
            # Belt-and-braces: no forbidden token may even appear in a property name.
            for prop_name in found:
                assert not re.search(r"(^|_)(host|ip|port|url|endpoint|modbus|plc_ip)($|_)", prop_name), (
                    f"{tool.name}.{prop_name} looks like a network/hardware target parameter"
                )

        # The only accepted parameters are managed local ids, source text and tuning knobs.
        assert "scenario_id" in all_property_names
        assert "run_id" in all_property_names
        assert "source_code" in all_property_names
        assert "backend" in all_property_names
        assert all_property_names.isdisjoint(FORBIDDEN_PARAMETER_NAMES)
        assert "host" not in all_property_names and "port" not in all_property_names

        # Tool listing must also not advertise any externally reachable endpoint.
        for tool in listed.tools:
            schema_text = json.dumps(tool.input_schema).lower()
            for token in ("modbus", "opcua", "s7", "http://", "https://"):
                assert token not in schema_text, f"{tool.name} schema mentions {token!r}"


# =============================================================================
# 3a. Scenario / backend / validate / compile tools (6 of 13)
# =============================================================================


async def test_mcp_scenario_backend_validate_compile_tools_end_to_end(tmp_path: Path) -> None:
    async with _mcp_session(tmp_path / "artifacts") as (session, _init):
        # ---- list_scenarios -> 5 industrial scenarios
        scenarios = await _call(session, "list_scenarios")
        assert scenarios["ok"] is True
        assert scenarios["count"] == 5
        ids = {item["id"] for item in scenarios["scenarios"]}
        assert ids == {
            "auto_counter_004",
            "conveyor_sorting_001",
            "motor_start_stop_001",
            "multi_conveyor_005",
            "traffic_light_003",
        }
        assert sum(item["test_case_count"] for item in scenarios["scenarios"]) == 40
        assert sum(item["defect_sample_count"] for item in scenarios["scenarios"]) == 26
        for item in scenarios["scenarios"]:
            assert re.fullmatch(r"[0-9a-f]{64}", item["scenario_sha256"])

        # ---- get_scenario("conveyor_sorting_001")
        scenario = await _call(session, "get_scenario", {"scenario_id": "conveyor_sorting_001"})
        assert scenario["ok"] is True
        assert scenario["id"] == "conveyor_sorting_001"
        assert scenario["scenario"]["id"] == "conveyor_sorting_001"
        assert scenario["environment"]["simulation_only"] is True
        assert scenario["has_reference_program"] is True
        assert scenario["test_case_count"] == 7
        assert scenario["defect_sample_count"] == 6
        case_ids = [case["id"] for case in scenario["test_cases"]]
        assert case_ids == [
            "tc01_normal_start",
            "tc02_normal_stop",
            "tc03_material_sorting",
            "tc04_material_counting",
            "tc05_sensor_fault_alarm",
            "tc06_fault_recovery",
            "tc07_repeated_start",
        ]
        defect_by_id = {item["id"]: item for item in scenario["defect_samples"]}
        assert defect_by_id["missing_sensor_fault_handler"]["category"] == "valid_non_equivalent"
        assert defect_by_id["type_error_sample"]["category"] == "compile_error"

        # ---- get_io_schema("conveyor_sorting_001")
        io_schema = await _call(session, "get_io_schema", {"scenario_id": "conveyor_sorting_001"})
        assert io_schema["ok"] is True
        assert io_schema["scenario_id"] == "conveyor_sorting_001"
        assert io_schema["scan_interval_ms"] == 10
        assert io_schema["inputs"]["Start"]["type"] == "BOOL"
        assert io_schema["inputs"]["SensorFault"]["type"] == "BOOL"
        assert io_schema["outputs"]["Conveyor"]["type"] == "BOOL"
        assert io_schema["outputs"]["FaultAlarm"]["type"] == "BOOL"
        assert io_schema["outputs"]["TotalCount"]["type"] == "INT"

        # ---- list_backends -> real IronPLC 0.241.0
        backends = await _call(session, "list_backends")
        assert backends["ok"] is True
        assert backends["count"] >= 1
        iron = next(item for item in backends["backends"] if item["backend_name"] == "ironplc")
        assert iron["available"] is True
        assert iron["backend_version"] == "0.241.0"
        assert iron["supports_validation"] is True
        assert iron["supports_compilation"] is True
        assert iron["supports_interactive_step_ipc"] is False
        assert any("interactive_step_ipc" in item for item in iron["unsupported_features"])
        assert "binary_paths" not in iron  # host toolchain paths must not leak

        reference_source = _source(CONVEYOR_REFERENCE)

        # ---- validate_program
        validation = await _call(
            session,
            "validate_program",
            {
                "source_code": reference_source,
                "scenario_id": "conveyor_sorting_001",
                "backend": "ironplc",
            },
        )
        assert validation["ok"] is True
        assert validation["valid"] is True
        assert validation["diagnostics"] == []
        assert validation["backend_name"] == "ironplc"
        assert validation["backend_version"] == "0.241.0"
        assert validation["scenario_id"] == "conveyor_sorting_001"
        assert "acceptance" in validation["note"].lower()

        # ---- compile_program
        compiled = await _call(
            session,
            "compile_program",
            {
                "source_code": reference_source,
                "program_id": "mcp_ref",
                "scenario_id": "conveyor_sorting_001",
                "backend": "ironplc",
            },
        )
        assert compiled["ok"] is True
        assert compiled["compiled"] is True
        assert compiled["program_id"] == "mcp_ref"
        assert compiled["backend_name"] == "ironplc"
        assert compiled["backend_version"] == "0.241.0"
        assert compiled["diagnostics"] == []
        assert compiled["program_sha256"] == hashlib.sha256(reference_source.encode("utf-8")).hexdigest()
        assert "composed_source" not in compiled["metadata"]
        assert "run_scenario" in compiled["note"]


# =============================================================================
# 3b. run_scenario x2, get_test_results, get_trace, compare_runs, export_report
# =============================================================================


async def test_mcp_run_get_trace_compare_and_export_workflow(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    defect_source = _source(CONVEYOR_DEFECT)
    reference_source = _source(CONVEYOR_REFERENCE)

    async with _mcp_session(artifacts) as (session, _init):
        # ---- run_scenario: defective handler missing -> REJECTED, 5/7
        run_a = await _call(
            session,
            "run_scenario",
            {
                "scenario_id": "conveyor_sorting_001",
                "source_code": defect_source,
                "program_id": "mcp_defect",
                "backend": "ironplc",
            },
        )
        assert run_a["ok"] is True
        assert run_a["outcome"] == "REJECTED"
        assert run_a["accepted"] is False
        assert run_a["compilation_passed"] is True
        assert run_a["passed_cases"] == 5
        assert run_a["total_cases"] == 7
        assert run_a["failed_cases"] == 2
        assert run_a["first_failure"]["test_case_id"] == "tc05_sensor_fault_alarm"
        assert run_a["first_failure"]["scan"] == 5
        assert "REJECTED" in run_a["console_report"]
        assert "5/7" in run_a["console_report"]
        run_id_a = run_a["run_id"]
        assert run_id_a.startswith("conveyor_sorting_001_")
        assert Path(run_a["evidence"]["report_html_path"]).is_file()
        assert Path(run_a["evidence"]["report_json_path"]).is_file()

        # ---- run_scenario: fixed reference -> ACCEPTED, 7/7
        run_b = await _call(
            session,
            "run_scenario",
            {
                "scenario_id": "conveyor_sorting_001",
                "source_code": reference_source,
                "program_id": "mcp_reference",
                "backend": "ironplc",
                "seed": 42,
            },
        )
        assert run_b["ok"] is True
        assert run_b["outcome"] == "ACCEPTED"
        assert run_b["accepted"] is True
        assert run_b["passed_cases"] == 7
        assert run_b["total_cases"] == 7
        assert run_b["failed_cases"] == 0
        assert run_b["first_failure"] is None
        assert "ACCEPTED" in run_b["console_report"]
        assert "7/7" in run_b["console_report"]
        run_id_b = run_b["run_id"]
        assert run_id_b != run_id_a
        assert Path(run_b["evidence"]["report_html_path"]).is_relative_to(artifacts)

        # ---- get_test_results(run_id_a)
        persisted = await _call(session, "get_test_results", {"run_id": run_id_a})
        assert persisted["ok"] is True
        assert persisted["run_id"] == run_id_a
        assert persisted["scenario_id"] == "conveyor_sorting_001"
        assert persisted["outcome"] == "REJECTED"
        assert persisted["passed_cases"] == 5 and persisted["total_cases"] == 7
        assert persisted["report"]["run_id"] == run_id_a
        verdicts = {item["test_case_id"]: item["verdict"] for item in persisted["test_results"]}
        assert verdicts["tc05_sensor_fault_alarm"] == "FAIL"
        assert verdicts["tc01_normal_start"] == "PASS"
        assert len(verdicts) == 7

        # ---- get_trace(run_id_a, tc05, start=0, end=10) -> exactly scans 0..9
        trace = await _call(
            session,
            "get_trace",
            {
                "run_id": run_id_a,
                "test_case_id": "tc05_sensor_fault_alarm",
                "start_scan": 0,
                "end_scan": 10,
            },
        )
        assert trace["ok"] is True
        assert trace["run_id"] == run_id_a
        assert trace["test_case_id"] == "tc05_sensor_fault_alarm"
        assert trace["start_scan"] == 0 and trace["end_scan"] == 10
        assert trace["returned_rows"] == 10
        assert trace["total_rows"] == 10
        assert trace["truncated"] is False
        assert trace["max_rows"] == 200
        assert [row["scan"] for row in trace["rows"]] == list(range(10))
        assert [row["timestamp_ms"] for row in trace["rows"]] == [scan * 10 for scan in range(10)]
        assert all("FaultAlarm" in row["outputs"] for row in trace["rows"])
        assert trace["rows"][5]["inputs"]["SensorFault"] is True

        # ---- compare_runs(run_id_a, run_id_b): tc05 fixed
        comparison = await _call(
            session, "compare_runs", {"run_id_a": run_id_a, "run_id_b": run_id_b}
        )
        assert comparison["ok"] is True
        assert comparison["run_id_a"] == run_id_a and comparison["run_id_b"] == run_id_b
        assert comparison["outcome_a"] == "REJECTED"
        assert comparison["outcome_b"] == "ACCEPTED"
        assert comparison["passed_delta"] == 2
        assert comparison["fixes"] == ["tc05_sensor_fault_alarm", "tc06_fault_recovery"]
        assert comparison["regressions"] == []
        assert comparison["summary"]["fixes"] == ["tc05_sensor_fault_alarm", "tc06_fault_recovery"]
        by_case = {item["test_case_id"]: item for item in comparison["case_comparisons"]}
        assert by_case["tc05_sensor_fault_alarm"]["status"] == "fixed"
        assert by_case["tc05_sensor_fault_alarm"]["verdict_a"] == "FAIL"
        assert by_case["tc05_sensor_fault_alarm"]["verdict_b"] == "PASS"
        assert by_case["tc05_sensor_fault_alarm"]["trace_diff"]["identical"] is False
        assert by_case["tc06_fault_recovery"]["status"] == "fixed"
        assert by_case["tc01_normal_start"]["status"] == "unchanged_pass"

        # ---- export_report(run_id_b, format="both") -> real files inside tmp_path
        exported = await _call(
            session, "export_report", {"run_id": run_id_b, "format": "both"}
        )
        assert exported["ok"] is True
        assert exported["run_id"] == run_id_b
        assert exported["format"] == "both"
        html_path = Path(exported["html_path"])
        json_path = Path(exported["json_path"])
        assert html_path.is_file() and json_path.is_file()
        assert html_path.is_relative_to(artifacts)
        assert json_path.is_relative_to(artifacts)
        assert html_path.name == "report.html" and json_path.name == "report.json"

        html = html_path.read_text(encoding="utf-8")
        assert "ACCEPTED" in html
        assert "mcp_reference" in html
        assert "<script" not in html.lower()
        assert "<img" not in html.lower()
        exported_json = json.loads(json_path.read_text(encoding="utf-8"))
        assert exported_json["kind"] == "acceptance_run"
        assert exported_json["outcome"] == "ACCEPTED"
        assert len(exported_json["trace_summary"]) == 7
        assert exported_json["run_id"] == run_id_b


# =============================================================================
# 3c. run_suite over 2 distinct scenarios
# =============================================================================


async def test_mcp_run_suite_executes_two_scenarios(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    items = [
        {
            "scenario_id": "conveyor_sorting_001",
            "source_code": _source(CONVEYOR_REFERENCE),
            "program_id": "suite_conveyor_reference",
        },
        {
            "scenario_id": "motor_start_stop_001",
            "source_code": _source(MOTOR_REFERENCE),
            "program_id": "suite_motor_reference",
        },
    ]
    async with _mcp_session(artifacts) as (session, _init):
        suite = await _call(
            session,
            "run_suite",
            {"items": items, "backend": "ironplc", "seed": 42},
        )
        assert suite["ok"] is True
        assert suite["suite_id"].startswith("suite_")
        assert suite["backend_name"] == "ironplc"
        assert suite["total_scenarios"] == 2
        assert suite["accepted_scenarios"] == 2
        assert suite["rejected_scenarios"] == 0
        assert len(suite["results"]) == 2

        by_program = {item["program_id"]: item for item in suite["results"]}
        conveyor = by_program["suite_conveyor_reference"]
        motor = by_program["suite_motor_reference"]
        assert conveyor["scenario_id"] == "conveyor_sorting_001"
        assert conveyor["outcome"] == "ACCEPTED" and conveyor["accepted"] is True
        assert conveyor["passed_cases"] == 7 and conveyor["total_cases"] == 7
        assert motor["scenario_id"] == "motor_start_stop_001"
        assert motor["outcome"] == "ACCEPTED" and motor["accepted"] is True
        assert motor["passed_cases"] == 8 and motor["total_cases"] == 8
        assert conveyor["run_id"] != motor["run_id"]

        for item in (conveyor, motor):
            evidence = item["evidence"]
            assert Path(evidence["report_html_path"]).is_file()
            assert Path(evidence["report_json_path"]).is_file()
            assert Path(evidence["result_json_path"]).is_file()
            assert Path(evidence["report_html_path"]).is_relative_to(artifacts)


# =============================================================================
# 3d. evaluate_test_quality on motor_start_stop_001 (strict denominator)
# =============================================================================


async def test_mcp_evaluate_test_quality_motor_start_stop_001(tmp_path: Path) -> None:
    async with _mcp_session(tmp_path / "artifacts") as (session, _init):
        result = await _call(
            session,
            "evaluate_test_quality",
            {"scenario_id": "motor_start_stop_001", "backend": "ironplc"},
        )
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
        assert result["report"]["detection_rate"] == 1.0

        by_id = {item["sample_id"]: item for item in result["items"]}
        assert by_id["missing_latch"]["observed_category"] == "valid_non_equivalent"
        assert by_id["missing_latch"]["detected"] is True
        assert by_id["start_overrides_stop"]["detected"] is True
        assert by_id["missing_estop_latch"]["detected"] is True
        assert by_id["syntax_error_sample"]["observed_category"] == "compile_error"
        assert by_id["syntax_error_sample"]["detected"] is False
        assert by_id["equivalent_refactor"]["observed_category"] == "equivalent_mutant"
        assert by_id["equivalent_refactor"]["detected"] is False
        # Denominator is strictly 3 valid non-equivalent defects, never 5 or 4.
        assert result["valid_non_equivalent_count"] != result["total_samples"]
        assert result["valid_non_equivalent_count"] != result["total_samples"] - result["equivalent_mutant_count"]


# =============================================================================
# 4. Negative security protocol tests: structured errors, server stays alive
# =============================================================================


async def test_mcp_negative_security_calls_return_structured_errors_and_server_survives(
    tmp_path: Path,
) -> None:
    motor_source = _source(MOTOR_REFERENCE)
    async with _mcp_session(tmp_path / "artifacts") as (session, _init):
        attacks: list[tuple[str, dict[str, Any], str]] = [
            ("get_test_results", {"run_id": "../secret"}, "sandbox_violation"),
            ("get_test_results", {"run_id": "..\\..\\secret"}, "sandbox_violation"),
            ("get_scenario", {"scenario_id": "../../etc/passwd"}, "scenario_validation_error"),
            ("get_scenario", {"scenario_id": "..\\..\\etc"}, "scenario_validation_error"),
            (
                "run_scenario",
                {
                    "scenario_id": "motor_start_stop_001",
                    "source_code": motor_source,
                    "program_id": "bad_backend_probe",
                    "backend": "modbus_tcp",
                },
                "invalid_argument",
            ),
            (
                "run_scenario",
                {
                    "scenario_id": "motor_start_stop_001",
                    "source_code": motor_source,
                    "backend": "not_a_real_backend",
                },
                "invalid_argument",
            ),
            ("get_trace", {"run_id": "../escape"}, "sandbox_violation"),
            ("export_report", {"run_id": "..", "format": "both"}, "sandbox_violation"),
            ("get_io_schema", {"scenario_id": "a/b"}, "scenario_validation_error"),
            ("compare_runs", {"run_id_a": "../x", "run_id_b": "y"}, "sandbox_violation"),
            ("evaluate_test_quality", {"scenario_id": "../motor"}, "scenario_validation_error"),
        ]

        for tool_name, arguments, expected_error_type in attacks:
            result = await session.call_tool(tool_name, arguments)
            # Tool-level validation errors are structured payloads, not protocol crashes.
            assert result.is_error is False, f"{tool_name} {arguments} crashed at protocol level"
            assert result.content
            payload = json.loads(result.content[0].text)
            assert payload["ok"] is False, f"{tool_name} {arguments} unexpectedly succeeded"
            assert payload["error_type"] == expected_error_type, (
                f"{tool_name} {arguments}: got {payload['error_type']} -> {payload.get('message')}"
            )
            assert payload.get("message")
            assert "C:\\" not in payload["message"]
            assert "C:/" not in payload["message"]
            assert str(tmp_path) not in payload["message"]

        # The server process must still be alive and fully functional afterwards.
        scenarios = await _call(session, "list_scenarios")
        assert scenarios["ok"] is True and scenarios["count"] == 5
        scenario = await _call(session, "get_scenario", {"scenario_id": "motor_start_stop_001"})
        assert scenario["ok"] is True and scenario["id"] == "motor_start_stop_001"
        backends = await _call(session, "list_backends")
        assert backends["ok"] is True
        assert any(
            item["backend_name"] == "ironplc" and item["backend_version"] == "0.241.0"
            for item in backends["backends"]
        )
