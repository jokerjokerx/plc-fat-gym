"""Official MCP Python SDK (mcp 2.x ``MCPServer``) exposure of PLC-FAT-Gym.

This is the only package that imports ``mcp``.  Every tool delegates to
:class:`plc_fat_gym.mcp_server.tools.PlcFatGymTools`, which in turn delegates
to :class:`plc_fat_gym.core.engine.AcceptanceEngine`.  The server is stdio-only:
nothing is ever written to stdout except MCP JSON-RPC frames.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from ..core.engine import AcceptanceEngine
from .tools import DEFAULT_TRACE_ROWS, SAFETY_NOTE, PlcFatGymTools

SERVER_NAME: str = "plc-fat-gym"
SERVER_VERSION: str = "0.1.1"
SERVER_INSTRUCTIONS: str = (
    "PLC-FAT-Gym — virtual-only Factory Acceptance Test (FAT) bench for IEC 61131-3 "
    "Structured Text programs. Simulation-only virtual PLC environment — no physical "
    "hardware access. Tools accept only managed local scenario ids, run ids and "
    "candidate source text; there are no host, IP, port, URL or endpoint parameters "
    "and the server never contacts networks or real PLC hardware. Compilation success "
    "is not functional acceptance: call run_scenario for an ACCEPTED/REJECTED verdict. "
    "Reports are evidence artifacts only; they are not an IEC 61508 / ISO 13849 "
    "functional-safety certification and do not replace on-site FAT/SAT acceptance."
)

_READ_ONLY = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
_READ_ONLY_WITH_SIDE_EFFECT_FREE_COMPUTE = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    openWorldHint=False,
)
_WRITE = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=False,
    openWorldHint=False,
)


def create_mcp_server(
    scenarios_dir: Path | str | None = None,
    artifacts_dir: Path | str | None = None,
) -> MCPServer:
    """Create an ``MCPServer`` configured with all 13 PLC-FAT-Gym tools.

    ``scenarios_dir`` / ``artifacts_dir`` allow protocol-level tests to point the
    server at isolated temporary directories without touching repository data.
    """

    engine = AcceptanceEngine(scenarios_dir=scenarios_dir, artifacts_dir=artifacts_dir)
    tools = PlcFatGymTools(engine)

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[dict[str, Any]]:
        try:
            yield {}
        finally:
            engine.close()

    server = MCPServer(
        name=SERVER_NAME,
        version=SERVER_VERSION,
        instructions=SERVER_INSTRUCTIONS,
        lifespan=lifespan,
        log_level="ERROR",
    )

    _reg = server.tool

    # ------------------------------------------------------------ P0 core tools

    @_reg(
        name="list_scenarios",
        description=(
            "List every available industrial Factory Acceptance Test scenario "
            "(id, name, category, difficulty, scan interval, test/defect counts, "
            "content SHA-256). " + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def list_scenarios() -> dict[str, Any]:
        return tools.list_scenarios()

    @_reg(
        name="get_scenario",
        description=(
            "Get one scenario's full metadata, requirements, I/O schema, test-case "
            "list and reviewed defect-sample inventory. Accepts only a managed "
            "scenario id; no host filesystem paths are returned. " + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def get_scenario(scenario_id: str) -> dict[str, Any]:
        return tools.get_scenario(scenario_id)

    @_reg(
        name="get_io_schema",
        description=(
            "Get the input/output variables of a scenario with IEC 61131-3 types, "
            "initial values, float tolerances and descriptions. " + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def get_io_schema(scenario_id: str) -> dict[str, Any]:
        return tools.get_io_schema(scenario_id)

    @_reg(
        name="list_backends",
        description=(
            "List installed virtual PLC backends with their probed capability "
            "matrix: supported features, stimulus mode and explicit "
            "unsupported_features. " + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def list_backends() -> dict[str, Any]:
        return tools.list_backends()

    @_reg(
        name="validate_program",
        description=(
            "Validate candidate IEC 61131-3 Structured Text syntax and type "
            "semantics (optionally against a scenario's I/O contract) without "
            "producing executable bytecode. Validation passing is not acceptance. "
            + SAFETY_NOTE
        ),
        annotations=_READ_ONLY_WITH_SIDE_EFFECT_FREE_COMPUTE,
    )
    def validate_program(
        source_code: str,
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> dict[str, Any]:
        return tools.validate_program(source_code, scenario_id, backend)

    @_reg(
        name="compile_program",
        description=(
            "Compile candidate Structured Text with the selected virtual PLC "
            "backend; returns compile diagnostics and program SHA-256. Compilation "
            "success does NOT prove functional correctness — use run_scenario. "
            + SAFETY_NOTE
        ),
        annotations=_READ_ONLY_WITH_SIDE_EFFECT_FREE_COMPUTE,
    )
    def compile_program(
        source_code: str,
        program_id: str = "candidate",
        scenario_id: str | None = None,
        backend: str = "ironplc",
    ) -> dict[str, Any]:
        return tools.compile_program(source_code, program_id, scenario_id, backend)

    @_reg(
        name="run_scenario",
        description=(
            "Compile and execute candidate Structured Text against a scenario's "
            "deterministic test cases. Returns the full structured acceptance "
            "report (outcome, per-case verdicts, first failure, hashes) plus "
            "evidence paths (trace JSONL, result JSON, HTML/JSON report). "
            + SAFETY_NOTE
        ),
        annotations=_WRITE,
    )
    def run_scenario(
        scenario_id: str,
        source_code: str,
        program_id: str = "candidate",
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
        test_case_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        return tools.run_scenario(
            scenario_id,
            source_code,
            program_id=program_id,
            backend=backend,
            scan_interval_ms=scan_interval_ms,
            seed=seed,
            test_case_ids=test_case_ids,
        )

    @_reg(
        name="run_suite",
        description=(
            "Run an ordered batch (1-50) of {scenario_id, source_code, program_id?} "
            "items against the virtual PLC and aggregate ACCEPTED/REJECTED outcomes "
            "with per-item evidence. " + SAFETY_NOTE
        ),
        annotations=_WRITE,
    )
    def run_suite(
        items: list[dict[str, str]],
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        return tools.run_suite(items, backend, scan_interval_ms, seed)

    @_reg(
        name="get_test_results",
        description=(
            "Read the persisted acceptance result (ScenarioRunReport) for a managed "
            "run id created by run_scenario / run_suite. " + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def get_test_results(run_id: str) -> dict[str, Any]:
        return tools.get_test_results(run_id)

    @_reg(
        name="get_trace",
        description=(
            "Read persisted per-scan I/O trace rows for a run, optionally filtered "
            "by test_case_id and scan range [start_scan, end_scan). Responses are "
            f"bounded to max_rows (default {DEFAULT_TRACE_ROWS}, hard cap 1000). "
            + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def get_trace(
        run_id: str,
        test_case_id: str | None = None,
        start_scan: int = 0,
        end_scan: int | None = None,
        max_rows: int = DEFAULT_TRACE_ROWS,
    ) -> dict[str, Any]:
        return tools.get_trace(run_id, test_case_id, start_scan, end_scan, max_rows)

    # ---------------------------------------------------------- P1 high-value

    @_reg(
        name="compare_runs",
        description=(
            "Compare two persisted runs (baseline A vs candidate B): per-test-case "
            "verdict transitions, regressions, fixes and trace divergence summaries. "
            + SAFETY_NOTE
        ),
        annotations=_READ_ONLY,
    )
    def compare_runs(run_id_a: str, run_id_b: str) -> dict[str, Any]:
        return tools.compare_runs(run_id_a, run_id_b)

    @_reg(
        name="export_report",
        description=(
            "Export a persisted run as offline HTML and/or deterministic JSON "
            "acceptance evidence inside the managed artifacts/<run_id>/ directory; "
            "returns the written paths. " + SAFETY_NOTE
        ),
        annotations=_WRITE,
    )
    def export_report(
        run_id: str,
        format: Literal["html", "json", "both"] = "both",
    ) -> dict[str, Any]:
        return tools.export_report(run_id, format)

    @_reg(
        name="evaluate_test_quality",
        description=(
            "Evaluate a scenario's acceptance test suite against its human-reviewed "
            "defect samples. Reports the strict detection rate of valid "
            "non-equivalent defects and separately counts (excluded from the "
            "denominator) compile-error, equivalent-mutant and inconclusive samples. "
            + SAFETY_NOTE
        ),
        annotations=_READ_ONLY_WITH_SIDE_EFFECT_FREE_COMPUTE,
    )
    def evaluate_test_quality(
        scenario_id: str,
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> dict[str, Any]:
        return tools.evaluate_test_quality(scenario_id, backend, scan_interval_ms, seed)

    return server


def run_stdio_server(
    scenarios_dir: Path | str | None = None,
    artifacts_dir: Path | str | None = None,
) -> None:
    """Start the PLC-FAT-Gym MCP server over stdio (stdout carries JSON-RPC only)."""

    server = create_mcp_server(scenarios_dir=scenarios_dir, artifacts_dir=artifacts_dir)
    server.run(transport="stdio")


__all__ = [
    "SAFETY_NOTE",
    "SERVER_INSTRUCTIONS",
    "SERVER_NAME",
    "SERVER_VERSION",
    "create_mcp_server",
    "run_stdio_server",
]
