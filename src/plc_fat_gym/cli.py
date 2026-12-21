"""Typer command-line interface for PLC-FAT-Gym.

The CLI is a thin presentation layer: it parses arguments, calls the
:class:`plc_fat_gym.core.engine.AcceptanceEngine` facade and the report
exporters, and prints human-readable or JSON summaries.  It never connects to
a network or physical PLC and accepts no host/URL/IP/port target parameters.
Importing ``mcp`` is deferred to the ``mcp-serve`` command body so the CLI and
core remain fully usable when the MCP dependency is absent.
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, Optional

import typer
from rich.console import Console
from rich.table import Table

from . import __version__
from .doctor import check_installation
from .backends.base import ScanTraceRow
from .core.engine import AcceptanceEngine
from .core.session import (
    ExecutionLimits,
    SandboxViolationError,
    compute_sha256,
    resolve_within_root,
)
from .reports.html_report import export_html_report, export_quality_html_report
from .reports.evidence import (
    ReportEvidenceError,
    build_quality_provenance,
    load_persisted_traces,
    new_quality_run_id,
    quality_exit_code,
    quality_failure_reasons,
    quality_status,
    utc_now_iso,
)
from .reports.junit_report import export_junit_report
from .reports.json_report import (
    export_json_report,
    export_quality_json_report,
    format_console_report,
)
from .scenarios import ScenarioValidationError
from .scenarios.coverage import AssertionInventory, assertion_inventory
from .verification.assertions import AcceptanceOutcome, ScenarioRunReport
from .verification.regression import RegressionEngine, RegressionReport
from .verification.test_quality import TestQualityReport

APP_HELP: str = (
    "PLC-FAT-Gym — virtual-only Factory Acceptance Test (FAT) bench for IEC 61131-3 "
    "Structured Text programs.\n\n"
    "Simulation-only virtual PLC environment — no physical hardware access. "
    "Commands never accept --host/--ip/--port/--url/--endpoint targets and never "
    "connect to a real PLC, fieldbus or industrial device. Reports are evidence "
    "artifacts only: they are not an IEC 61508 / ISO 13849 functional-safety "
    "certification and do not replace on-site FAT/SAT acceptance."
    "\n\nSafety boundaries: docs/safety-boundaries.md "
    "(simulation-only; reports are evidence artifacts only and are not a "
    "functional-safety certification)."
)

_HANDLED_ERRORS = (
    ScenarioValidationError,
    SandboxViolationError,
    ReportEvidenceError,
    FileNotFoundError,
    IsADirectoryError,
    NotADirectoryError,
    ValueError,
    KeyError,
    TypeError,
)

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass
class _AppState:
    """Global options captured by the Typer callback."""

    scenarios_dir: Optional[Path] = None
    artifacts_dir: Optional[Path] = None


app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help=APP_HELP,
    pretty_exceptions_enable=False,
)


@app.callback()
def _main_callback(
    ctx: typer.Context,
    scenarios_dir: Optional[Path] = typer.Option(
        None,
        "--scenarios-dir",
        help="Directory containing scenario sub-directories (default: bundled scenarios/).",
    ),
    artifacts_dir: Optional[Path] = typer.Option(
        None,
        "--artifacts-dir",
        help="Managed output root for runs, traces and reports (default: ./artifacts).",
    ),
) -> None:
    """PLC-FAT-Gym: simulation-only virtual PLC acceptance bench."""

    ctx.obj = _AppState(scenarios_dir=scenarios_dir, artifacts_dir=artifacts_dir)


# --------------------------------------------------------------------------- helpers


def _state(ctx: typer.Context) -> _AppState:
    if isinstance(ctx.obj, _AppState):
        return ctx.obj
    return _AppState()


def _make_engine(state: _AppState) -> AcceptanceEngine:
    return AcceptanceEngine(scenarios_dir=state.scenarios_dir, artifacts_dir=state.artifacts_dir)


def _fail(message: str, code: int = 2) -> NoReturn:
    typer.echo(f"Error: {_clean(message)}", err=True)
    raise typer.Exit(code=code)


def _emit_json(payload: Any) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str))


def _clean(value: Any) -> str:
    """Neutralise control characters in text that may originate from candidate code."""

    return _CONTROL_RE.sub("?", "" if value is None else str(value))


def _console() -> Console:
    return Console(
        file=sys.stdout,
        width=160,
        highlight=False,
        emoji=False,
        markup=False,
        soft_wrap=False,
    )


def _read_source(st_file: Path) -> str:
    try:
        if not st_file.exists():
            raise FileNotFoundError(f"ST source file not found: {st_file}")
        if st_file.is_dir():
            raise IsADirectoryError(f"expected a Structured Text file, got a directory: {st_file}")
        max_bytes = ExecutionLimits().max_source_bytes
        size = st_file.stat().st_size
        if size > max_bytes:
            _fail(
                f"ST source file exceeds the {max_bytes}-byte limit ({size} bytes): {st_file}",
                2,
            )
        return st_file.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        _fail(str(exc), 2)


def _load_traces(engine: AcceptanceEngine, report: ScenarioRunReport) -> dict[str, list[ScanTraceRow]]:
    """Load and strictly verify every persisted trace claimed by ``report``."""

    return load_persisted_traces(engine, report)


def _fmt_initial(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return json.dumps(value, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def _sanitize_metadata(value: Any, depth: int = 0) -> Any:
    if isinstance(value, str):
        return value if len(value) <= 300 else value[:297] + "…(truncated)"
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    if depth >= 4:
        return str(value)[:200]
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 50:
                break
            if str(key) in {"composed_source", "composedSource", "source_code", "raw_source"}:
                continue
            out[str(key)] = _sanitize_metadata(item, depth + 1)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_sanitize_metadata(item, depth + 1) for item in list(value)[:50]]
    return str(value)[:200]


# --------------------------------------------------------------------------- scenarios


@app.command("version")
def version_command() -> None:
    """Print the installed PLC-FAT-Gym version and simulation-only notice."""

    typer.echo(f"plc-fat-gym {__version__}")
    typer.echo("Simulation-only virtual PLC bench; not a functional-safety certification.")
    typer.echo("Safety boundaries: docs/safety-boundaries.md")


@app.command("scenarios")
def scenarios_command(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """List all available virtual FAT scenarios."""

    state = _state(ctx)
    try:
        with _make_engine(state) as engine:
            summaries = engine.list_scenarios()
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    payload = [summary.model_dump(mode="json") for summary in summaries]
    if as_json:
        _emit_json(payload)
        return
    if not payload:
        typer.echo("No scenarios found.")
        return
    console = _console()
    table = Table(title="PLC-FAT-Gym Scenarios — simulation-only virtual PLC")
    for column in ("ID", "Name", "Category", "Difficulty", "Scan ms", "Cases", "Defects", "SHA-256"):
        table.add_column(column, overflow="fold")
    for item in payload:
        table.add_row(
            _clean(item["id"]),
            _clean(item["name"]),
            _clean(item["category"]),
            _clean(item["difficulty"]),
            str(item["scan_interval_ms"]),
            str(item["test_case_count"]),
            str(item["defect_sample_count"]),
            str(item["scenario_sha256"])[:12],
        )
    console.print(table)


# --------------------------------------------------------------------------- show


def _show_assertion_inventory(inventory: AssertionInventory, as_json: bool) -> None:
    if as_json:
        _emit_json(inventory)
        return
    typer.echo(
        f"Static output assertions: {inventory['asserted_outputs']}/{inventory['declared_outputs']} "
        "declared outputs referenced in expect (no program executed)."
    )
    table = Table(title="Explicit expected output values")
    for column in ("Output", "IEC type", "Assertions", "Expected BOOL states", "Case IDs"):
        table.add_column(column, overflow="fold")
    for row in inventory["outputs"]:
        states = row["expected_bool_values"]
        table.add_row(
            _clean(row["output"]), row["type"], str(row["assertion_count"]),
            "n/a" if states is None else ", ".join(str(v).lower() for v in states) or "none",
            ", ".join(_clean(case_id) for case_id in row["case_ids"]) or "none",
        )
    _console().print(table)
    typer.echo("Unasserted outputs: " + (", ".join(map(_clean, inventory["unasserted_outputs"])) or "none"))
    typer.echo("BOOL outputs checked in only one state: " + (", ".join(map(_clean, inventory["single_state_bool_outputs"])) or "none"))
    typer.echo("Cases without assertions: " + (", ".join(map(_clean, inventory["cases_without_assertions"])) or "none"))


@app.command("show")
def show_command(
    ctx: typer.Context,
    scenario_id: str = typer.Argument(..., help="Managed scenario id."),
    coverage: bool = typer.Option(False, "--coverage", help="Inspect explicit output assertions; do not execute a program."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """Show one scenario's metadata, requirements, I/O schema and test cases."""

    state = _state(ctx)
    try:
        with _make_engine(state) as engine:
            bundle = engine.get_scenario(scenario_id)
            if coverage:
                _show_assertion_inventory(assertion_inventory(bundle), as_json)
                return
            io_schema = engine.get_io_schema(scenario_id)
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    spec = bundle.spec
    test_cases = [
        {
            "id": case.id,
            "name": case.name,
            "name_en": case.name_en,
            "category": case.category,
            "requirement_ids": list(case.requirement_ids),
            "scan_interval_ms": case.scan_interval_ms,
            "total_scans": case.effective_total_scans(),
            "step_count": len(case.steps),
        }
        for case in bundle.tests.test_cases
    ]
    defects = (
        [
            {
                "id": defect.id,
                "name": defect.name,
                "category": defect.category,
                "defect_type": defect.defect_type,
                "target_requirement_ids": list(defect.target_requirement_ids),
            }
            for defect in bundle.defects_manifest.defects
        ]
        if bundle.defects_manifest is not None
        else []
    )
    payload = {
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
        "requirements": [requirement.model_dump(mode="json") for requirement in spec.requirements],
        "inputs": io_schema["inputs"],
        "outputs": io_schema["outputs"],
        "test_cases": test_cases,
        "has_reference_program": bundle.reference_source is not None,
        "defect_samples": defects,
    }
    if as_json:
        _emit_json(payload)
        return

    console = _console()
    typer.echo(f"Scenario: {_clean(spec.id)} — {_clean(spec.name)}")
    if spec.name_en:
        typer.echo(f"English:  {_clean(spec.name_en)}")
    typer.echo(
        f"Category: {_clean(spec.category)} | Difficulty: {_clean(spec.difficulty)} | "
        f"Schema: {_clean(spec.schema_version)} | SHA-256: {bundle.scenario_sha256}"
    )
    typer.echo(
        f"Environment: simulation_only={spec.environment.simulation_only} | "
        f"scan_interval_ms={spec.environment.scan_interval_ms} | duration_ms={spec.environment.duration_ms}"
    )
    if spec.description:
        typer.echo("")
        typer.echo(_clean(spec.description))
    if spec.description_en:
        typer.echo(_clean(spec.description_en))

    req_table = Table(title="Requirements")
    req_table.add_column("ID")
    req_table.add_column("Description", overflow="fold")
    for requirement in spec.requirements:
        req_table.add_row(_clean(requirement.id), _clean(requirement.description))
    console.print(req_table)

    io_table = Table(title="I/O Schema")
    for column in ("Dir", "Variable", "Type", "Initial", "Tolerance", "Description"):
        io_table.add_column(column, overflow="fold")
    for name, info in io_schema["inputs"].items():
        io_table.add_row(
            "IN",
            _clean(name),
            _clean(info.get("type")),
            _clean(_fmt_initial(info.get("initial"))),
            _clean(_fmt_initial(info.get("tolerance"))),
            _clean(info.get("description") or info.get("description_en") or ""),
        )
    for name, info in io_schema["outputs"].items():
        io_table.add_row(
            "OUT",
            _clean(name),
            _clean(info.get("type")),
            _clean(_fmt_initial(info.get("initial"))),
            _clean(_fmt_initial(info.get("tolerance"))),
            _clean(info.get("description") or info.get("description_en") or ""),
        )
    console.print(io_table)

    case_table = Table(title="Test Cases")
    for column in ("ID", "Name", "Category", "Requirements", "Total scans", "Steps"):
        case_table.add_column(column, overflow="fold")
    for case in test_cases:
        case_table.add_row(
            _clean(case["id"]),
            _clean(case["name"]),
            _clean(case["category"]),
            ", ".join(case["requirement_ids"]) or "—",
            str(case["total_scans"]),
            str(case["step_count"]),
        )
    console.print(case_table)

    if defects:
        defect_table = Table(title="Reviewed Defect Samples")
        for column in ("ID", "Name", "Category"):
            defect_table.add_column(column, overflow="fold")
        for defect in defects:
            defect_table.add_row(_clean(defect["id"]), _clean(defect["name"]), _clean(defect["category"]))
        console.print(defect_table)


# --------------------------------------------------------------------------- backends


@app.command("doctor")
def doctor_command(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Emit a machine-readable installation check."),
) -> None:
    """Check the tested virtual toolchain and scenario files without running a program."""
    result = check_installation(_state(ctx).scenarios_dir)
    if as_json:
        _emit_json(result)
    else:
        tool = result["ironplc"]
        typer.echo(f"IronPLC: {tool['status']} (detected: {tool['detected_version'] or 'unknown'}; "
                   f"tested: {tool['tested_version']})")
        if tool["missing_required"]:
            typer.echo("Required tools not found together: " + ", ".join(tool["missing_required"]))
        if tool["not_executable"]:
            typer.echo("Not executable: " + ", ".join(tool["not_executable"]))
        if tool["status"] == "version_nonzero":
            typer.echo(f"Version command exit code: {tool['probe_exit_code']}")
        scenarios = result["scenarios"]
        count = scenarios["validated"]
        typer.echo(f"Scenarios: {scenarios['status']} (validated: {count if count is not None else 'unknown'})")
        for action in result["next_steps"]:
            typer.echo(f"Next: {action}")
    raise typer.Exit(code=0 if result["ok"] else 1)


@app.command("backends")
def backends_command(
    ctx: typer.Context,
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """List installed virtual PLC backends and their probed capability matrix."""

    state = _state(ctx)
    try:
        with _make_engine(state) as engine:
            capabilities = engine.list_backends()
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    payload = [caps.model_dump(mode="json") for caps in capabilities]
    if as_json:
        _emit_json(payload)
        return

    console = _console()
    table = Table(title="Virtual PLC Backends — probed capability matrix")
    for column in (
        "Backend",
        "Version",
        "Available",
        "Validate",
        "Compile",
        "Scan interval",
        "Sim time",
        "Deterministic stimulus",
        "Stimulus mode",
        "Per-scan trace",
        "Step IPC",
        "Unsupported features",
    ):
        table.add_column(column, overflow="fold")
    for caps in capabilities:
        unsupported = "; ".join(caps.unsupported_features)
        if len(unsupported) > 160:
            unsupported = unsupported[:157] + f"… (+{len(caps.unsupported_features) - 1} more; use --json)"
        table.add_row(
            _clean(caps.backend_name),
            _clean(caps.backend_version),
            str(caps.available),
            str(caps.supports_validation),
            str(caps.supports_compilation),
            str(caps.supports_explicit_scan_interval),
            str(caps.supports_simulated_time),
            str(caps.supports_deterministic_stimulus),
            _clean(str(caps.stimulus_mode)),
            str(caps.supports_per_scan_trace),
            str(caps.supports_interactive_step_ipc),
            _clean(unsupported or "none"),
        )
    console.print(table)
    for caps in capabilities:
        if caps.notes:
            notes = "; ".join(caps.notes)
            typer.echo(
                f"{_clean(caps.backend_name)} notes: {_clean(notes)}"
                " (full capability matrix: `plc-fat-gym backends --json`)"
            )


# --------------------------------------------------------------------------- validate


@app.command("validate")
def validate_command(
    ctx: typer.Context,
    st_file: Path = typer.Argument(..., help="Path to a candidate Structured Text (.st) file."),
    scenario: Optional[str] = typer.Option(None, "--scenario", help="Scenario id for I/O contract validation."),
    backend: str = typer.Option("ironplc", "--backend", help="Virtual PLC backend id."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """Validate candidate ST syntax and type semantics without compiling."""

    source = _read_source(st_file)
    state = _state(ctx)
    try:
        with _make_engine(state) as engine:
            result = engine.validate_program(source, scenario_id=scenario, backend=backend)
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    payload = result.model_dump(mode="json")
    payload["program_sha256"] = compute_sha256(source)
    payload["scenario_id"] = scenario
    if as_json:
        _emit_json(payload)
    else:
        typer.echo("PLC-FAT-Gym — Validation Result")
        typer.echo(f"Backend:       {_clean(result.backend_name)} {_clean(result.backend_version)}")
        typer.echo(f"Scenario:      {_clean(scenario) if scenario is not None else 'none'}")
        typer.echo(f"Program SHA:   {payload['program_sha256'][:16]}...")
        typer.echo(f"Validation:    {'PASS' if result.ok else 'FAIL'}")
        for diagnostic in result.diagnostics:
            location = ""
            if diagnostic.line is not None:
                location = f" ({diagnostic.line}:{diagnostic.column or 0})"
            code = f" {diagnostic.code}" if diagnostic.code else ""
            typer.echo(f"  [{diagnostic.severity.upper()}]{code}{location} {_clean(diagnostic.message)}")
        typer.echo("Note: validation passing does not prove functional acceptance; use `run` for a verdict.")
    raise typer.Exit(code=0 if result.ok else 1)


# --------------------------------------------------------------------------- compile


@app.command("compile")
def compile_command(
    ctx: typer.Context,
    st_file: Path = typer.Argument(..., help="Path to a candidate Structured Text (.st) file."),
    scenario: Optional[str] = typer.Option(None, "--scenario", help="Scenario id for I/O contract checks."),
    program_id: str = typer.Option("candidate", "--program-id", help="Safe program identifier."),
    backend: str = typer.Option("ironplc", "--backend", help="Virtual PLC backend id."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON."),
) -> None:
    """Compile candidate ST into a backend artifact (compilation is not acceptance)."""

    source = _read_source(st_file)
    state = _state(ctx)
    try:
        with _make_engine(state) as engine:
            compiled = engine.compile_program(
                source, program_id=program_id, scenario_id=scenario, backend=backend
            )
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    payload: dict[str, Any] = {
        "ok": bool(compiled.ok),
        "program_id": compiled.program_id,
        "program_name": compiled.program_name,
        "program_sha256": compute_sha256(source),
        "source_sha256": compiled.source_sha256,
        "backend_name": compiled.backend_name,
        "backend_version": compiled.backend_version,
        "container_id": compiled.container_id,
        "scenario_id": scenario,
        "diagnostics": [diag.model_dump(mode="json") for diag in compiled.diagnostics],
        "metadata": _sanitize_metadata(compiled.metadata or {}),
        "note": "Compilation success does not prove functional correctness; use `run` for acceptance.",
    }
    if as_json:
        _emit_json(payload)
    else:
        typer.echo("PLC-FAT-Gym — Compilation Result")
        typer.echo(f"Program:       {_clean(compiled.program_id)}")
        typer.echo(f"Backend:       {_clean(compiled.backend_name)} {_clean(compiled.backend_version)}")
        typer.echo(f"Program SHA:   {payload['program_sha256'][:16]}...")
        typer.echo(f"Compilation:   {'PASS' if compiled.ok else 'FAIL'}")
        for diagnostic in compiled.diagnostics:
            location = ""
            if diagnostic.line is not None:
                location = f" ({diagnostic.line}:{diagnostic.column or 0})"
            code = f" {diagnostic.code}" if diagnostic.code else ""
            typer.echo(f"  [{diagnostic.severity.upper()}]{code}{location} {_clean(diagnostic.message)}")
        typer.echo("Note: compilation success does not prove functional correctness; use `run` for acceptance.")
    raise typer.Exit(code=0 if compiled.ok else 1)


# --------------------------------------------------------------------------- run


@app.command("run")
def run_command(
    ctx: typer.Context,
    scenario_id: str = typer.Argument(..., help="Managed scenario id."),
    st_file: Path = typer.Argument(..., help="Path to candidate Structured Text (.st) file."),
    program_id: str = typer.Option("candidate", "--program-id", help="Safe program identifier."),
    backend: str = typer.Option("ironplc", "--backend", help="Virtual PLC backend id."),
    scan_interval_ms: Optional[int] = typer.Option(
        None, "--scan-interval-ms", min=1, max=10000, help="Override scan interval in milliseconds (1-10000)."
    ),
    seed: int = typer.Option(42, "--seed", help="Deterministic seed recorded in the report."),
    html: bool = typer.Option(
        False, "--html", help="Export a self-contained HTML report to artifacts/<run_id>/report.html."
    ),
    junit: bool = typer.Option(False, "--junit", help="Write a CI test report to artifacts/<run_id>/junit.xml."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON report."),
) -> None:
    """Run a full FAT scenario; exits 0 only when the outcome is ACCEPTED."""

    source = _read_source(st_file)
    state = _state(ctx)
    report: Optional[ScenarioRunReport] = None
    json_path: Optional[Path] = None
    html_path: Optional[Path] = None
    junit_path: Optional[Path] = None
    try:
        with _make_engine(state) as engine:
            report = engine.run_scenario(
                scenario_id,
                source,
                program_id=program_id,
                backend=backend,
                scan_interval_ms=scan_interval_ms,
                seed=seed,
            )
            run_dir = resolve_within_root(engine.artifacts_dir, report.run_id)
            traces = _load_traces(engine, report)
            json_path = export_json_report(
                report, resolve_within_root(run_dir, "report.json"), traces, strict=True
            )
            if junit:
                junit_path = export_junit_report(report, run_dir)
            if html:
                html_path = export_html_report(
                    report, resolve_within_root(run_dir, "report.html"), traces, strict=True
                )
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    assert report is not None
    payload = report.model_dump(mode="json")
    payload["evidence"] = {
        "artifact_dir": report.artifact_dir,
        "trace_path": report.trace_path,
        "result_json_path": report.result_json_path,
        "report_json_path": str(json_path) if json_path is not None else None,
        "report_html_path": str(html_path) if html_path is not None else None,
    }
    if junit_path is not None:
        payload["evidence"]["junit_xml_path"] = str(junit_path)
    if as_json:
        _emit_json(payload)
    else:
        typer.echo(format_console_report(report), nl=False)
        if json_path is not None:
            typer.echo(f"Evidence JSON: {json_path}")
        if junit_path is not None:
            typer.echo(f"JUnit report:  {junit_path}")
        if html_path is not None:
            typer.echo(f"HTML report:   {html_path}")
    raise typer.Exit(code=0 if report.outcome == AcceptanceOutcome.ACCEPTED else 1)


# --------------------------------------------------------------------------- quality


@app.command("quality")
def quality_command(
    ctx: typer.Context,
    scenario_id: str = typer.Argument(..., help="Managed scenario id."),
    backend: str = typer.Option("ironplc", "--backend", help="Virtual PLC backend id."),
    scan_interval_ms: Optional[int] = typer.Option(
        None, "--scan-interval-ms", min=1, max=10000, help="Override scan interval in milliseconds (1-10000)."
    ),
    seed: int = typer.Option(42, "--seed", help="Deterministic seed recorded in the report."),
    html: bool = typer.Option(
        False, "--html", help="Export a self-contained HTML quality report to artifacts/quality/<scenario_id>/."
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON report."),
) -> None:
    """Evaluate the scenario test-suite defect detection rate with the strict denominator."""

    state = _state(ctx)
    quality_report: Optional[TestQualityReport] = None
    json_path: Optional[Path] = None
    html_path: Optional[Path] = None
    snapshot_json_path: Optional[Path] = None
    snapshot_html_path: Optional[Path] = None
    run_id: Optional[str] = None
    created_at: Optional[str] = None
    scenario_sha256: Optional[str] = None
    provenance: dict[str, Any] = {}
    failure_reasons: list[str] = []
    try:
        with _make_engine(state) as engine:
            scenario_sha256 = engine.get_scenario(scenario_id).scenario_sha256
            quality_report = engine.evaluate_test_quality(
                scenario_id, backend=backend, scan_interval_ms=scan_interval_ms, seed=seed
            )
            quality_dir = resolve_within_root(
                engine.artifacts_dir, f"quality/{quality_report.scenario_id}"
            )
            run_id = new_quality_run_id(quality_report.scenario_id)
            created_at = utc_now_iso()
            snapshot_rel = f"quality/{quality_report.scenario_id}/runs/{run_id}"
            snapshot_dir = resolve_within_root(engine.artifacts_dir, snapshot_rel)
            if snapshot_dir.exists():
                raise ReportEvidenceError(
                    f"immutable quality snapshot already exists: {snapshot_dir}"
                )
            provenance = build_quality_provenance(
                quality_report.scenario_id,
                scenario_sha256 or "",
                run_id=run_id,
                created_at=created_at,
                snapshot_dir=snapshot_rel,
            )
            snapshot_json_path = export_quality_json_report(
                quality_report,
                resolve_within_root(snapshot_dir, "quality_report.json"),
                provenance=provenance,
            )
            if html:
                snapshot_html_path = export_quality_html_report(
                    quality_report,
                    resolve_within_root(snapshot_dir, "quality_report.html"),
                    provenance=provenance,
                )
            # Compatibility "latest" view: same bytes/provenance as the
            # immutable run snapshot, written atomically after it.
            json_path = export_quality_json_report(
                quality_report,
                resolve_within_root(quality_dir, "quality_report.json"),
                provenance=provenance,
            )
            if html:
                html_path = export_quality_html_report(
                    quality_report,
                    resolve_within_root(quality_dir, "quality_report.html"),
                    provenance=provenance,
                )
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    assert quality_report is not None
    report = quality_report
    failure_reasons = quality_failure_reasons(report)
    status = quality_status(report)
    payload = report.model_dump(mode="json")
    payload["run_id"] = run_id
    payload["created_at"] = created_at
    payload["scenario_sha256"] = scenario_sha256
    payload["provenance"] = provenance
    payload["quality_status"] = status
    payload["quality_failure_reasons"] = failure_reasons
    payload["artifacts"] = {
        "report_json_path": str(json_path) if json_path is not None else None,
        "report_html_path": str(html_path) if html_path is not None else None,
        "snapshot_json_path": str(snapshot_json_path) if snapshot_json_path is not None else None,
        "snapshot_html_path": str(snapshot_html_path) if snapshot_html_path is not None else None,
    }
    if as_json:
        _emit_json(payload)
    else:
        rate_text = "N/A" if report.detection_rate_pct is None else f"{report.detection_rate_pct:.2f}%"
        typer.echo("PLC-FAT-Gym — Test Quality Report")
        typer.echo(f"Scenario:       {_clean(report.scenario_id)}")
        if run_id is not None:
            typer.echo(f"Run ID:         {_clean(run_id)}")
        if created_at is not None:
            typer.echo(f"Created at:     {_clean(str(created_at))}")
        typer.echo(f"Backend:        {_clean(report.backend_name)} {_clean(report.backend_version)}")
        typer.echo(f"Reference:      {'PASSED' if report.reference_passed else 'NOT PASSED'}")
        typer.echo(f"Quality gate:   {status}")
        if failure_reasons:
            typer.echo("Gate failures:  " + ", ".join(_clean(reason) for reason in failure_reasons))
        typer.echo(f"Total samples:  {report.total_samples}")
        typer.echo(
            f"Detection rate: {rate_text} "
            f"({report.detected_count}/{report.valid_non_equivalent_count} valid non-equivalent defects, "
            f"missed={report.missed_count})"
        )
        typer.echo("Excluded from denominator:")
        typer.echo(f"  compile_error      {report.compile_error_count}")
        typer.echo(f"  equivalent_mutant  {report.equivalent_mutant_count}")
        typer.echo(f"  inconclusive       {report.inconclusive_count}")
        typer.echo(
            "Missed samples: " + (", ".join(report.missed_sample_ids) if report.missed_sample_ids else "none")
        )

        console = _console()
        table = Table(title="Defect Samples — strict denominator evaluation")
        for column in ("Sample ID", "Name", "Declared", "Observed", "Detected", "Outcome", "Failing cases"):
            table.add_column(column, overflow="fold")
        for item in report.items:
            table.add_row(
                _clean(item.sample_id),
                _clean(item.name),
                _clean(item.declared_category.value),
                _clean(item.observed_category.value),
                "YES" if item.detected else "NO",
                _clean(item.outcome.value),
                ", ".join(item.failing_test_cases) or "—",
            )
        console.print(table)
        if json_path is not None:
            typer.echo(f"Evidence JSON: {json_path}")
        if html_path is not None:
            typer.echo(f"HTML report:   {html_path}")
        if snapshot_json_path is not None:
            typer.echo(f"Snapshot JSON: {snapshot_json_path}")
        if snapshot_html_path is not None:
            typer.echo(f"Snapshot HTML: {snapshot_html_path}")
    raise typer.Exit(code=quality_exit_code(report))


# --------------------------------------------------------------------------- compare


def _archive_comparison_summary(engine: AcceptanceEngine, run_id_a: str, run_id_b: str) -> dict[str, Any]:
    def read(run_id: str, side: str) -> tuple[ScenarioRunReport, int]:
        try:
            report = engine.get_test_results(run_id)
            fingerprints = {
                "scenario_sha256": report.scenario_sha256,
                "program_sha256": report.program_sha256,
            }
            if any(not re.fullmatch(r"[0-9a-fA-F]{64}", value) for value in fingerprints.values()):
                raise ReportEvidenceError("invalid recorded SHA-256 fingerprint")
            checked = len(_load_traces(engine, report))
        except (_HANDLED_ERRORS + (OSError,)):
            # Strict evidence errors can include original paths or raw values.
            _fail(f"cannot verify the {side} archive; check result.json, SHA-256 fingerprints and saved traces", 2)
        # Hexadecimal case is not part of fingerprint identity. Do not change
        # the on-disk report or normalize the legacy comparison path.
        return report.model_copy(update={key: value.lower() for key, value in fingerprints.items()}), checked

    a, checked_a = read(run_id_a, "baseline")
    b, checked_b = read(run_id_b, "candidate")
    try:
        # Trace evidence was checked above. This summary reports recorded
        # verdict transitions only and does not compute raw I/O differences.
        comparison = RegressionEngine.compare(a, b)
    except ValueError:
        _fail("cannot compare archives without the same recorded scenario ID, contents and schema", 2)

    scope = comparison.comparison_scope
    assert scope is not None

    def side(report: ScenarioRunReport, checked: int) -> dict[str, Any]:
        return {
            "recorded_outcome": report.outcome.value,
            "passed_cases": report.passed_cases,
            "trace_cases_verified": checked,
        }

    setup_fields = ("backend_name", "backend_version", "scan_interval_ms", "seed")
    return {
        "kind": "virtual_acceptance_comparison",
        "schema_version": "1.0",
        "simulation_only": True,
        "a": side(a, checked_a),
        "b": side(b, checked_b),
        "comparison_scope": scope.model_dump(mode="json"),
        "passed_delta": comparison.passed_delta,
        "regression_count": len(comparison.regressions) if scope.shared_result_count else None,
        "fix_count": len(comparison.fixes) if scope.shared_result_count else None,
        "recorded_setup_differences": [
            field for field in setup_fields if getattr(a, field) != getattr(b, field)
        ],
        "same_recorded_program_fingerprint": a.program_sha256 == b.program_sha256,
    }


@app.command("compare")
def compare_command(
    ctx: typer.Context,
    run_id_a: str = typer.Argument(..., help="Baseline run id."),
    run_id_b: str = typer.Argument(..., help="Candidate run id."),
    as_json: bool = typer.Option(False, "--json", help="Emit machine-readable JSON, including trace differences."),
    summary_json: bool = typer.Option(
        False, "--summary-json", help="Strictly check both archives and emit counts without trace values.",
    ),
) -> None:
    """Compare two persisted runs for regressions, fixes and trace divergence."""

    if as_json and summary_json:
        _fail("choose either --json or --summary-json", 2)
    state = _state(ctx)
    if summary_json:
        with _make_engine(state) as engine:
            summary = _archive_comparison_summary(engine, run_id_a, run_id_b)
        _emit_json(summary)
        return

    comparison: Optional[RegressionReport] = None
    try:
        with _make_engine(state) as engine:
            comparison = engine.compare_runs(run_id_a, run_id_b)
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)

    assert comparison is not None
    data = comparison.model_dump(mode="json")
    if as_json:
        _emit_json(data)
        raise typer.Exit(code=0)

    typer.echo("PLC-FAT-Gym — Run Comparison (A = baseline, B = candidate)")
    typer.echo(f"Run A:         {comparison.run_id_a}  scenario={comparison.scenario_id_a}  outcome={comparison.outcome_a.value}")
    typer.echo(f"Run B:         {comparison.run_id_b}  scenario={comparison.scenario_id_b}  outcome={comparison.outcome_b.value}")
    scope = comparison.comparison_scope
    if scope is not None:
        for label, side in (("A", scope.a), ("B", scope.b)):
            selection = (
                "selection unknown" if side.selected_case_count is None else
                f"{side.selected_case_count}/{side.declared_case_count} selected"
            )
            typer.echo(
                f"Case scope {label}:  {side.case_scope} ({selection}); case results: {side.case_result_count}"
            )
        descriptions = {
            "comparable_case_scope": "Matching case scope",
            "shared_results_only": "Only shared case results are comparable",
            "not_comparable": "No shared case results; not comparable",
            "unknown_selection": "Original selection unknown; comparisons cover shared case results only",
        }
        typer.echo(f"Comparison:   {descriptions[scope.status]} (shared case results: {scope.shared_result_count})")

    incomplete_scope = scope is not None and scope.status != "comparable_case_scope"
    delta_note = " (raw totals, not a paired comparison)" if incomplete_scope else ""
    typer.echo(f"Passed delta:  {comparison.passed_delta:+d}{delta_note}")
    if scope is not None and scope.status == "not_comparable":
        typer.echo("Regressions:   n/a (no shared case results)")
        typer.echo("Fixes:         n/a (no shared case results)")
    else:
        shared_note = " (among shared case results)" if incomplete_scope else ""
        typer.echo("Regressions:   " + (", ".join(comparison.regressions) or "none") + shared_note)
        typer.echo("Fixes:         " + (", ".join(comparison.fixes) or "none") + shared_note)

    console = _console()
    table = Table(title="Per-test-case comparison")
    for column in ("Test Case", "Verdict A", "Verdict B", "Status", "Trace Diff"):
        table.add_column(column, overflow="fold")
    for entry in comparison.case_comparisons:
        verdict_a = entry.verdict_a.value if entry.verdict_a is not None else "—"
        verdict_b = entry.verdict_b.value if entry.verdict_b is not None else "—"
        if entry.trace_diff is None:
            diff_text = "n/a"
        elif entry.trace_diff.identical:
            diff_text = "identical"
        elif entry.trace_diff.first_divergence is not None:
            first = entry.trace_diff.first_divergence
            diff_text = f"scan {first.scan} {first.section}.{first.variable}"
        else:
            diff_text = "different"
        table.add_row(
            _clean(entry.test_case_id),
            verdict_a,
            verdict_b,
            _clean(entry.status),
            _clean(diff_text),
        )
    console.print(table)
    raise typer.Exit(code=0)


# --------------------------------------------------------------------------- report


@app.command("report")
def report_command(
    ctx: typer.Context,
    run_id: str = typer.Argument(..., help="Managed run id created by `run`."),
    format: str = typer.Option(
        "both", "--format",
        help="html, json, both (HTML + JSON), junit, or summary-json (read-only stdout).",
    ),
) -> None:
    """Export a persisted run, or inspect it without writing a file."""

    if format not in ("html", "json", "both", "junit", "summary-json"):
        _fail("--format must be one of: html, json, both, junit, summary-json", 2)

    state = _state(ctx)
    html_path: Optional[Path] = None
    junit_path: Optional[Path] = None
    json_path: Optional[Path] = None
    run_dir: Optional[Path] = None
    try:
        with _make_engine(state) as engine:
            report = engine.get_test_results(run_id)
            run_dir = resolve_within_root(engine.artifacts_dir, run_id)
            if not run_dir.is_dir():
                raise FileNotFoundError(f"run {run_id!r} not found under the artifacts root")
            traces = _load_traces(engine, report)
            if format == "summary-json":
                selected = report.selected_case_ids
                # Deliberate allowlist: never serialize the source report or its
                # paths, free-form diagnostics, test payloads, or input/output values.
                _emit_json({
                    "kind": "virtual_acceptance_summary",
                    "schema_version": "1.0",
                    "simulation_only": True,
                    "run_id": run_id,
                    "recorded_outcome": report.outcome.value,
                    "compilation_passed": report.compilation_passed,
                    "case_scope": report.case_scope,
                    "declared_case_count": report.declared_case_count,
                    "selected_case_count": len(selected) if selected is not None else None,
                    "case_results": len(report.test_results),
                    "passed_cases": report.passed_cases,
                    "failed_cases": report.failed_cases,
                    "error_cases": report.error_cases,
                    "unsupported_cases": report.unsupported_cases,
                    "inconclusive_cases": report.inconclusive_cases,
                    "trace_cases_verified": len(traces),
                })
                return
            if format == "junit":
                junit_path = export_junit_report(report, run_dir)
            if format in ("html", "both"):
                html_path = export_html_report(
                    report, resolve_within_root(run_dir, "report.html"), traces, strict=True
                )
            if format in ("json", "both"):
                json_path = export_json_report(
                    report, resolve_within_root(run_dir, "report.json"), traces, strict=True
                )
    except _HANDLED_ERRORS as exc:
        _fail(str(exc), 2)
    except OSError:
        if format == "summary-json":
            _fail("could not read saved evidence", 2)
        raise

    typer.echo(f"Run: {run_id}")
    typer.echo(f"Recorded outcome: {report.outcome.value} | {report.case_scope_summary()}")
    if junit_path is not None:
        typer.echo(f"JUnit report: {junit_path}")
    if html_path is not None:
        typer.echo(f"HTML report: {html_path}")
    if json_path is not None:
        typer.echo(f"JSON report: {json_path}")
    raise typer.Exit(code=0)


# --------------------------------------------------------------------------- mcp-serve


@app.command("mcp-serve")
def mcp_serve_command(
    ctx: typer.Context,
    scenarios_dir: Optional[Path] = typer.Option(
        None, "--scenarios-dir", help="Directory containing scenario sub-directories."
    ),
    artifacts_dir: Optional[Path] = typer.Option(
        None, "--artifacts-dir", help="Managed output root for runs, traces and reports."
    ),
) -> None:
    """Start the PLC-FAT-Gym MCP stdio server (official mcp 2.x MCPServer)."""

    state = _state(ctx)
    effective_scenarios = scenarios_dir if scenarios_dir is not None else state.scenarios_dir
    effective_artifacts = artifacts_dir if artifacts_dir is not None else state.artifacts_dir
    try:
        from .mcp_server.server import run_stdio_server
    except ImportError as exc:  # pragma: no cover - optional dependency path
        _fail(f"MCP server dependency is unavailable: {exc}", 2)
    run_stdio_server(scenarios_dir=effective_scenarios, artifacts_dir=effective_artifacts)


def _configure_stdio() -> None:
    """Use UTF-8 for inherited/legacy-encoded console streams.

    GitHub Actions on Windows enables ANSI colour through ``FORCE_COLOR`` while
    the test runner's stdout is a cp1252 pipe.  Rich then selects its legacy
    renderer for tables containing box-drawing characters, which fails on the
    original encoding.  UTF-8 keeps structured console output lossless there and
    in any other redirected legacy-encoded stream.
    """

    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        reconfigure = getattr(stream, "reconfigure", None)
        if not encoding or not callable(reconfigure):
            continue
        normalised = encoding.lower().replace("-", "").replace("_", "")
        if normalised == "utf8":
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (OSError, ValueError):
            # A replaced stream (for example a test capture object) may refuse
            # reconfiguration; continue with its current encoding.
            pass


def main() -> None:
    """Console-script entry point (configure stdio before Typer writes)."""

    _configure_stdio()
    app()


__all__ = ["app", "main"]


if __name__ == "__main__":  # pragma: no cover - module entry point
    main()
