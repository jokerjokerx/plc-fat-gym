"""Integration tests for the real IronPLC backend adapter.

ZERO mocks: every test drives the deployed IronPLC v0.241.0 binaries through
``IronPLCBackend`` (which talks to the real ``ironplcmcp`` server and the real IronPLC VM).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from plc_fat_gym.backends import get_backend, list_backends
from plc_fat_gym.backends.base import (
    BackendExecutionResult,
    CompiledProgram,
    ExecutionRequest,
    IOVarSpec,
    ScanTraceRow,
    StimulusEvent,
    ValidationResult,
)
from plc_fat_gym.backends.capabilities import BackendCapabilities, StimulusMode
from plc_fat_gym.backends.ironplc import IronPLCBackend, discover_ironplc


# ---------------------------------------------------------------------------------------------
# Fixtures / candidate ST sources
# ---------------------------------------------------------------------------------------------

MOTOR_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    VAR
        Run : BOOL;
    END_VAR

    IF Start THEN
        Run := TRUE;
    END_IF;
    IF Stop THEN
        Run := FALSE;
    END_IF;
    Motor := Run;
END_PROGRAM

CONFIGURATION cfg
    RESOURCE res ON PLC
        TASK main_task(INTERVAL := T#100ms, PRIORITY := 1);
        PROGRAM main_inst WITH main_task : Main;
    END_RESOURCE
END_CONFIGURATION
"""

TIMER_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
        RunLamp : BOOL;
        Elapsed : TIME;
    END_VAR
    VAR
        Running : BOOL;
        tOn : TON;
    END_VAR

    IF Start THEN
        Running := TRUE;
    END_IF;
    IF Stop THEN
        Running := FALSE;
    END_IF;

    tOn(IN := Running, PT := T#50ms);
    RunLamp := tOn.Q;
    Elapsed := tOn.ET;
    Motor := Running AND tOn.Q;
END_PROGRAM
"""

COUNTER_ST = """PROGRAM Main
    VAR_INPUT
        CLK : BOOL;
        RESET : BOOL;
        PV : INT;
    END_VAR
    VAR_OUTPUT
        CV : INT;
        Q : BOOL;
        Rising : BOOL;
    END_VAR
    VAR
        r : R_TRIG;
        c : CTU;
    END_VAR

    r(CLK := CLK);
    c(CU := r.Q, R := RESET, PV := PV);
    CV := c.CV;
    Q := c.Q;
    Rising := r.Q;
END_PROGRAM
"""

SYNTAX_ERROR_ST = """PROGRAM Main
    VAR
        x : INT;
    END_VAR
    x := ;
END_PROGRAM
"""

TYPE_ERROR_ST = """PROGRAM Main
    VAR
        x : INT;
        b : BOOL;
    END_VAR
    x := b;
END_PROGRAM
"""

PURE_FB_ST = """FUNCTION_BLOCK Main
    VAR_INPUT
        A : BOOL;
        B : BOOL;
    END_VAR
    VAR_OUTPUT
        Y : BOOL;
    END_VAR
    VAR
        State : BOOL;
    END_VAR

    IF A THEN
        State := TRUE;
    END_IF;
    IF B THEN
        State := FALSE;
    END_IF;
    Y := State;
END_FUNCTION_BLOCK
"""


def motor_io() -> tuple[dict[str, IOVarSpec], dict[str, IOVarSpec]]:
    inputs = {
        "Start": IOVarSpec(name="Start", var_type="BOOL"),
        "Stop": IOVarSpec(name="Stop", var_type="BOOL"),
    }
    outputs = {"Motor": IOVarSpec(name="Motor", var_type="BOOL")}
    return inputs, outputs


def timer_io() -> tuple[dict[str, IOVarSpec], dict[str, IOVarSpec]]:
    inputs = {
        "Start": IOVarSpec(name="Start", var_type="BOOL"),
        "Stop": IOVarSpec(name="Stop", var_type="BOOL"),
    }
    outputs = {
        "Motor": IOVarSpec(name="Motor", var_type="BOOL"),
        "RunLamp": IOVarSpec(name="RunLamp", var_type="BOOL"),
        "Elapsed": IOVarSpec(name="Elapsed", var_type="TIME"),
    }
    return inputs, outputs


def counter_io() -> tuple[dict[str, IOVarSpec], dict[str, IOVarSpec]]:
    inputs = {
        "CLK": IOVarSpec(name="CLK", var_type="BOOL"),
        "RESET": IOVarSpec(name="RESET", var_type="BOOL"),
        "PV": IOVarSpec(name="PV", var_type="INT", initial=3),
    }
    outputs = {
        "CV": IOVarSpec(name="CV", var_type="INT"),
        "Q": IOVarSpec(name="Q", var_type="BOOL"),
        "Rising": IOVarSpec(name="Rising", var_type="BOOL"),
    }
    return inputs, outputs


def motor_request() -> ExecutionRequest:
    inputs, outputs = motor_io()
    return ExecutionRequest(
        scan_interval_ms=10,
        total_scans=20,
        inputs=inputs,
        outputs=outputs,
        stimulus=[
            StimulusEvent(scan=2, set_values={"Start": True}),
            StimulusEvent(scan=4, set_values={"Start": False}),
            StimulusEvent(scan=10, set_values={"Stop": True}),
            StimulusEvent(scan=12, set_values={"Stop": False}),
        ],
    )


def timer_request() -> ExecutionRequest:
    inputs, outputs = timer_io()
    return ExecutionRequest(
        scan_interval_ms=10,
        total_scans=40,
        inputs=inputs,
        outputs=outputs,
        stimulus=[
            StimulusEvent(scan=2, set_values={"Start": True}),
            StimulusEvent(scan=4, set_values={"Start": False}),
            StimulusEvent(scan=30, set_values={"Stop": True}),
        ],
    )


def counter_request() -> ExecutionRequest:
    inputs, outputs = counter_io()
    stimulus: list[StimulusEvent] = []
    for scan in (2, 4, 6, 8, 10):
        stimulus.append(StimulusEvent(scan=scan, set_values={"CLK": True}))
        stimulus.append(StimulusEvent(scan=scan + 1, set_values={"CLK": False}))
    stimulus.append(StimulusEvent(scan=12, set_values={"RESET": True}))
    stimulus.append(StimulusEvent(scan=13, set_values={"RESET": False}))
    return ExecutionRequest(
        scan_interval_ms=10,
        total_scans=16,
        inputs=inputs,
        outputs=outputs,
        stimulus=stimulus,
    )


@pytest.fixture()
def backend():
    b = IronPLCBackend()
    try:
        yield b
    finally:
        b.close()


# ---------------------------------------------------------------------------------------------
# Capabilities & registry
# ---------------------------------------------------------------------------------------------


def test_capabilities_report_real_toolchain_and_honest_unsupported():
    discovery = discover_ironplc()
    assert discovery.available is True

    with get_backend("ironplc") as b:
        assert isinstance(b, IronPLCBackend)
        caps = b.capabilities()
        assert isinstance(caps, BackendCapabilities)

        # real deployed version, cross-checked against the actual binary
        probe = subprocess.run(
            [discovery.binaries["ironplcc"], "version"],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        real_version = re.search(r"version\s+(\S+)", probe.stdout).group(1)  # type: ignore[union-attr]
        assert caps.backend_version == real_version
        assert caps.backend_version != "unavailable"
        assert re.match(r"^\d+\.\d+\.\d+$", caps.backend_version)

        assert caps.backend_name == "ironplc"
        assert caps.available is True
        assert caps.dialect == "iec61131-3-ed2"

        for key in ("ironplcc", "ironplcvm", "ironplcmcp", "ironplcvmd"):
            assert key in caps.binary_paths
            assert Path(caps.binary_paths[key]).is_file()

        assert caps.supports_validation is True
        assert caps.supports_compilation is True
        assert caps.supports_explicit_scan_interval is True
        assert caps.supports_simulated_time is True
        assert caps.supports_deterministic_stimulus is True
        assert caps.supports_continuous_state is True
        assert caps.supports_per_scan_trace is True
        # honest: IronPLC has no external per-scan interactive memory injection API
        assert caps.supports_interactive_step_ipc is False
        assert caps.stimulus_mode == StimulusMode.COMPILED_IEC_HARNESS
        assert caps.stimulus_mode == "compiled_iec_harness"

        assert set(("BOOL", "INT", "DINT", "REAL", "TIME")).issubset(set(caps.supported_types))
        assert set(("TON", "TOF", "TP", "CTU", "CTD", "R_TRIG", "F_TRIG")).issubset(
            set(caps.supported_standard_fbs)
        )
        assert len(caps.unsupported_features) >= 3
        assert any("interactive_step_ipc" in item for item in caps.unsupported_features)
        assert len(caps.notes) >= 1


def test_registry_get_backend_and_list_backends():
    b = get_backend()
    assert isinstance(b, IronPLCBackend)
    b.close()

    caps_list = list_backends()
    assert len(caps_list) >= 1
    iron = next(c for c in caps_list if c.backend_name == "ironplc")
    assert iron.available is True
    assert iron.backend_version != "unavailable"

    with pytest.raises(ValueError):
        get_backend("not-a-real-backend")


# ---------------------------------------------------------------------------------------------
# Validation & compilation
# ---------------------------------------------------------------------------------------------


def test_validate_and_compile_valid_program(backend: IronPLCBackend):
    inputs, outputs = motor_io()

    raw = backend.validate(MOTOR_ST)
    assert isinstance(raw, ValidationResult)
    assert raw.ok is True
    assert raw.diagnostics == []
    assert raw.backend_name == "ironplc"
    assert raw.backend_version == backend.capabilities().backend_version

    with_io = backend.validate(MOTOR_ST, inputs=inputs, outputs=outputs)
    assert with_io.ok is True, with_io.diagnostics
    assert with_io.diagnostics == []

    compiled = backend.compile(MOTOR_ST, "motor_v1", inputs=inputs, outputs=outputs)
    assert isinstance(compiled, CompiledProgram)
    assert compiled.ok is True, compiled.diagnostics
    assert compiled.program_id == "motor_v1"
    assert compiled.program_name == "Main"
    assert compiled.backend_name == "ironplc"
    assert compiled.backend_version == backend.capabilities().backend_version
    assert compiled.source_code == MOTOR_ST
    assert compiled.source_sha256 == hashlib.sha256(MOTOR_ST.encode("utf-8")).hexdigest()
    assert compiled.container_id is not None
    assert compiled.artifact_path is not None
    artifact = Path(compiled.artifact_path)
    assert artifact.is_file()
    assert artifact.suffix == ".iplc"
    assert artifact.stat().st_size > 0
    assert compiled.diagnostics == []

    # candidate logic is untouched; configuration was blanked out; harness scan var injected
    composed = compiled.metadata["composed_source"]
    assert "IF Start THEN\n        Run := TRUE;\n    END_IF;" in composed
    assert "CONFIGURATION" not in composed
    assert "INTERVAL := T#100ms" not in composed
    assert compiled.metadata["scan_var"] in composed
    assert compiled.metadata["program_name"] == "Main"
    assert compiled.metadata["pou_kind"] == "program"


def test_validate_syntax_error_reports_real_line(backend: IronPLCBackend):
    result = backend.validate(SYNTAX_ERROR_ST)
    assert result.ok is False
    assert result.diagnostics
    error = result.diagnostics[0]
    assert error.severity == "error"
    assert error.code == "P0002"
    assert error.line == 5
    assert error.column == 10
    assert "Syntax error" in error.message


def test_validate_type_error_reports_real_line(backend: IronPLCBackend):
    result = backend.validate(TYPE_ERROR_ST)
    assert result.ok is False
    assert result.diagnostics
    error = result.diagnostics[0]
    assert error.severity == "error"
    assert error.code == "P4035"
    assert error.line == 6
    assert error.column == 10
    assert "does not match" in error.message

    # schema-level validation is enforced before/with the harness compile
    inputs, outputs = motor_io()
    bad_type = backend.validate(
        MOTOR_ST,
        inputs={"Start": IOVarSpec(name="Start", var_type="INT"), "Stop": inputs["Stop"]},
        outputs=outputs,
    )
    assert bad_type.ok is False
    assert any(d.code == "FAT_IO_TYPE_MISMATCH" for d in bad_type.diagnostics)

    undeclared = backend.validate(
        MOTOR_ST,
        inputs={"Bogus": IOVarSpec(name="Bogus", var_type="BOOL")},
        outputs=outputs,
    )
    assert undeclared.ok is False
    assert any(d.code == "FAT_IO_UNDECLARED" for d in undeclared.diagnostics)


def test_compile_failure_returns_diagnostics(backend: IronPLCBackend):
    compiled = backend.compile(TYPE_ERROR_ST, "bad_program")
    assert compiled.ok is False
    assert compiled.artifact_path is None
    assert compiled.container_id is None
    assert compiled.diagnostics
    assert compiled.diagnostics[0].code == "P4035"
    assert compiled.diagnostics[0].line == 6


# ---------------------------------------------------------------------------------------------
# Deterministic multi-scan execution
# ---------------------------------------------------------------------------------------------


def test_motor_latch_over_20_scans(backend: IronPLCBackend):
    inputs, outputs = motor_io()
    compiled = backend.compile(MOTOR_ST, "motor_latch", inputs=inputs, outputs=outputs)
    assert compiled.ok is True, compiled.diagnostics

    result = backend.execute(compiled, motor_request())
    assert isinstance(result, BackendExecutionResult)
    assert result.status == "OK", result.diagnostics
    assert result.termination_reason == "completed"
    assert result.backend_name == "ironplc"
    assert result.backend_version == backend.capabilities().backend_version
    assert result.scan_interval_ms == 10
    assert result.completed_scans == 20
    assert result.diagnostics == []
    assert len(result.trace) == 20

    trace = result.trace
    assert [row.scan for row in trace] == list(range(20))
    assert [row.timestamp_ms for row in trace] == [scan * 10 for scan in range(20)]

    # scan 0/1 stopped -> scan 2 Start=True starts & latches -> scan 4 Start=False stays running
    # -> scan 10 Stop=True stops -> scan 12 Stop=False stays stopped
    expected_motor = (
        [False] * 2  # scans 0..1
        + [True] * 8  # scans 2..9 (Start at 2, latched after Start drops at 4)
        + [False] * 10  # scans 10..19 (Stop at 10 stays latched off)
    )
    assert [row.outputs["Motor"] for row in trace] == expected_motor

    # inputs are applied per scan and persist until the next stimulus event
    assert [row.inputs["Start"] for row in trace] == [False] * 2 + [True] * 2 + [False] * 16
    assert [row.inputs["Stop"] for row in trace] == [False] * 10 + [True] * 2 + [False] * 8
    for row in trace:
        assert isinstance(row, ScanTraceRow)
        assert set(row.inputs) == {"Start", "Stop"}
        assert set(row.outputs) == {"Motor"}
        # plain VAR internals are traced too (elementary BOOL)
        assert row.internals["Run"] == row.outputs["Motor"]


def test_ton_timer_advances_in_simulated_time_across_scans(backend: IronPLCBackend):
    inputs, outputs = timer_io()
    compiled = backend.compile(TIMER_ST, "timer_case", inputs=inputs, outputs=outputs)
    assert compiled.ok is True, compiled.diagnostics

    result = backend.execute(compiled, timer_request())
    assert result.status == "OK", result.diagnostics
    assert result.completed_scans == 40
    assert len(result.trace) == 40
    trace = result.trace

    # TON PT := T#50ms with 10ms scan interval; Running becomes TRUE at scan 2.
    # Elapsed is converted from the IEC literal (e.g. "T#50ms") to integer milliseconds.
    for row in trace:
        s = row.scan
        if s < 2:
            expected_elapsed = 0
            expected_q = False
        elif s < 7:
            expected_elapsed = (s - 2) * 10
            expected_q = False
        elif s < 30:
            expected_elapsed = 50
            expected_q = True
        else:
            expected_elapsed = 0  # Stop at scan 30 resets the TON
            expected_q = False
        assert row.outputs["Elapsed"] == expected_elapsed, row
        assert row.outputs["RunLamp"] is expected_q, row
        assert row.outputs["Motor"] is expected_q, row
    # Q flips precisely on the 5th 10 ms scan after IN went TRUE (scan 2 -> scan 7)
    assert trace[6].outputs["Elapsed"] == 40
    assert trace[6].outputs["RunLamp"] is False
    assert trace[7].outputs["Elapsed"] == 50
    assert trace[7].outputs["RunLamp"] is True
    assert trace[29].outputs["RunLamp"] is True
    assert trace[30].outputs["RunLamp"] is False
    assert trace[30].outputs["Elapsed"] == 0


def test_edge_triggered_counter_with_r_trig_and_ctu(backend: IronPLCBackend):
    inputs, outputs = counter_io()
    compiled = backend.compile(COUNTER_ST, "counter_case", inputs=inputs, outputs=outputs)
    assert compiled.ok is True, compiled.diagnostics

    result = backend.execute(compiled, counter_request())
    assert result.status == "OK", result.diagnostics
    assert result.completed_scans == 16
    trace = result.trace
    assert len(trace) == 16

    expected_cv = (
        [0, 0]  # scans 0..1
        + [1, 1]  # scans 2..3
        + [2, 2]  # scans 4..5
        + [3, 3]  # scans 6..7
        + [4, 4]  # scans 8..9
        + [5, 5]  # scans 10..11
        + [0, 0, 0, 0]  # scans 12..15 after RESET
    )
    assert [row.outputs["CV"] for row in trace] == expected_cv
    # R_TRIG.Q pulses only on rising edges (scans 2, 4, 6, 8, 10)
    assert [row.outputs["Rising"] for row in trace] == [
        scan in (2, 4, 6, 8, 10) for scan in range(16)
    ]
    # CTU PV := 3 (provided via IOVarSpec.initial) -> Q true from CV == 3 until reset
    assert [row.outputs["Q"] for row in trace] == [6 <= scan <= 11 for scan in range(16)]
    # input initial value is visible in the input trace for every scan
    assert all(row.inputs["PV"] == 3 for row in trace)
    assert all(isinstance(row.outputs["CV"], int) for row in trace)
    assert all(isinstance(row.outputs["Rising"], bool) for row in trace)


def test_determinism_reset_then_reexecute_is_identical(backend: IronPLCBackend):
    inputs, outputs = timer_io()
    compiled = backend.compile(TIMER_ST, "timer_determinism", inputs=inputs, outputs=outputs)
    assert compiled.ok is True, compiled.diagnostics
    request = timer_request()

    first = backend.execute(compiled, request)
    assert first.status == "OK", first.diagnostics
    first_dump = [row.model_dump() for row in first.trace]
    assert len(first_dump) == 40

    backend.reset()
    assert backend.read_trace() == []

    second = backend.execute(compiled, request)
    assert second.status == "OK", second.diagnostics
    second_dump = [row.model_dump() for row in second.trace]
    assert second_dump == first_dump  # 100% field-for-field identical after reset()

    # a brand-new backend process reproduces the exact same trace
    with IronPLCBackend() as fresh:
        fresh_compiled = fresh.compile(TIMER_ST, "timer_determinism", inputs=inputs, outputs=outputs)
        assert fresh_compiled.ok is True
        fresh_result = fresh.execute(fresh_compiled, request)
        assert fresh_result.status == "OK", fresh_result.diagnostics
        assert [row.model_dump() for row in fresh_result.trace] == first_dump


def test_read_trace_half_open_range(backend: IronPLCBackend):
    inputs, outputs = motor_io()
    compiled = backend.compile(MOTOR_ST, "motor_trace", inputs=inputs, outputs=outputs)
    result = backend.execute(compiled, motor_request())
    assert result.status == "OK", result.diagnostics

    everything = backend.read_trace()
    assert len(everything) == 20
    assert [row.scan for row in everything] == list(range(20))

    segment = backend.read_trace(start_scan=2, end_scan=8)
    assert [row.scan for row in segment] == [2, 3, 4, 5, 6, 7]
    assert len(segment) == 6
    assert segment == everything[2:8]

    assert [row.scan for row in backend.read_trace(start_scan=15)] == [15, 16, 17, 18, 19]
    assert [row.scan for row in backend.read_trace(start_scan=18, end_scan=100)] == [18, 19]
    assert backend.read_trace(start_scan=5, end_scan=5) == []
    assert backend.read_trace(start_scan=10, end_scan=3) == []

    # returned rows are copies — mutating a returned row does not corrupt the stored trace
    segment[0].outputs["Motor"] = False
    assert backend.read_trace(2, 3)[0].outputs["Motor"] is True


# ---------------------------------------------------------------------------------------------
# Edge cases & error reporting
# ---------------------------------------------------------------------------------------------


def test_execute_handles_zero_scans_invalid_stimulus_and_limits(backend: IronPLCBackend):
    inputs, outputs = motor_io()
    compiled = backend.compile(MOTOR_ST, "motor_edges", inputs=inputs, outputs=outputs)
    assert compiled.ok is True

    zero = backend.execute(
        compiled,
        ExecutionRequest(scan_interval_ms=10, total_scans=0, inputs=inputs, outputs=outputs),
    )
    assert zero.status == "OK"
    assert zero.completed_scans == 0
    assert zero.trace == []

    negative_stim = backend.execute(
        compiled,
        ExecutionRequest(
            scan_interval_ms=10,
            total_scans=5,
            inputs=inputs,
            outputs=outputs,
            stimulus=[StimulusEvent(scan=-1, set_values={"Start": True})],
        ),
    )
    assert negative_stim.status == "COMPILE_ERROR"
    assert any(d.code == "FAT_STIM_SCAN" for d in negative_stim.diagnostics)

    undeclared_input = backend.execute(
        compiled,
        ExecutionRequest(
            scan_interval_ms=10,
            total_scans=5,
            inputs={"Ghost": IOVarSpec(name="Ghost", var_type="BOOL")},
            outputs=outputs,
        ),
    )
    assert undeclared_input.status == "COMPILE_ERROR"
    assert any(d.code == "FAT_IO_UNDECLARED" for d in undeclared_input.diagnostics)

    too_many_scans = backend.execute(
        compiled,
        ExecutionRequest(scan_interval_ms=10, total_scans=1001, inputs=inputs, outputs=outputs),
    )
    assert too_many_scans.status == "UNSUPPORTED"
    assert any(d.code == "IRONPLC_LIMIT_SCANS" for d in too_many_scans.diagnostics)

    failed_compile = backend.compile(TYPE_ERROR_ST, "bad_for_exec")
    assert failed_compile.ok is False
    not_run = backend.execute(failed_compile, motor_request())
    assert not_run.status == "COMPILE_ERROR"
    assert not_run.termination_reason == "compile_failed"
    assert not_run.completed_scans == 0
    assert not_run.trace == []
    assert not_run.diagnostics[0].code == "P4035"


def test_function_block_candidate_is_wrapped_and_executed(backend: IronPLCBackend):
    inputs = {
        "A": IOVarSpec(name="A", var_type="BOOL"),
        "B": IOVarSpec(name="B", var_type="BOOL"),
    }
    outputs = {"Y": IOVarSpec(name="Y", var_type="BOOL")}

    validated = backend.validate(PURE_FB_ST, inputs=inputs, outputs=outputs)
    assert validated.ok is True, validated.diagnostics

    compiled = backend.compile(PURE_FB_ST, "pure_fb", inputs=inputs, outputs=outputs)
    assert compiled.ok is True, compiled.diagnostics
    assert compiled.metadata["pou_kind"] == "function_block"
    assert compiled.metadata["program_name"] == "Main"

    result = backend.execute(
        compiled,
        ExecutionRequest(
            scan_interval_ms=10,
            total_scans=8,
            inputs=inputs,
            outputs=outputs,
            stimulus=[
                StimulusEvent(scan=1, set_values={"A": True}),
                StimulusEvent(scan=2, set_values={"A": False}),
                StimulusEvent(scan=5, set_values={"B": True}),
            ],
        ),
    )
    assert result.status == "OK", result.diagnostics
    assert [row.outputs["Y"] for row in result.trace] == [
        False, True, True, True, True, False, False, False
    ]
    assert [row.scan for row in result.trace] == list(range(8))


# ---------------------------------------------------------------------------------------------
# Regression: IOVarSpec.initial must apply ONLY on scan 0, never on later scans
# ---------------------------------------------------------------------------------------------

INITIAL_PERSIST_PROGRAM_ST = """PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Mode : BOOL;
    END_VAR
    VAR_OUTPUT
        EchoStart : BOOL;
        EchoMode : BOOL;
    END_VAR

    EchoStart := Start;
    EchoMode := Mode;
END_PROGRAM
"""

INITIAL_PERSIST_FB_ST = """FUNCTION_BLOCK Main
    VAR_INPUT
        Start : BOOL;
        Mode : BOOL;
    END_VAR
    VAR_OUTPUT
        EchoStart : BOOL;
        EchoMode : BOOL;
    END_VAR

    EchoStart := Start;
    EchoMode := Mode;
END_FUNCTION_BLOCK
"""


def _initial_persistence_request() -> ExecutionRequest:
    inputs = {
        "Start": IOVarSpec(name="Start", var_type="BOOL", initial=False),
        "Mode": IOVarSpec(name="Mode", var_type="BOOL", initial=True),
    }
    outputs = {
        "EchoStart": IOVarSpec(name="EchoStart", var_type="BOOL"),
        "EchoMode": IOVarSpec(name="EchoMode", var_type="BOOL"),
    }
    return ExecutionRequest(
        scan_interval_ms=10,
        total_scans=8,
        inputs=inputs,
        outputs=outputs,
        stimulus=[
            StimulusEvent(scan=2, set_values={"Start": True}),
            StimulusEvent(scan=6, set_values={"Start": False}),
        ],
    )


def _assert_initial_persistence_trace(result: BackendExecutionResult) -> None:
    assert result.status == "OK", result.diagnostics
    assert len(result.trace) == 8
    # initial=False on scans 0..1; stimulus scan=2 sets TRUE and it PERSISTS through 3, 4, 5;
    # explicit stimulus at scan=6 sets FALSE which persists through scan 7.
    expected_start = [False, False, True, True, True, True, False, False]
    assert [row.inputs["Start"] for row in result.trace] == expected_start
    assert [row.outputs["EchoStart"] for row in result.trace] == expected_start
    # initial=True (Mode is never touched by stimulus) stays TRUE for every scan.
    assert [row.inputs["Mode"] for row in result.trace] == [True] * 8
    assert [row.outputs["EchoMode"] for row in result.trace] == [True] * 8


def test_initial_applies_only_at_scan_zero_and_stimulus_persists(backend: IronPLCBackend):
    """Regression for unconditional initial assignments resetting inputs on every scan."""
    request = _initial_persistence_request()
    compiled = backend.compile(
        INITIAL_PERSIST_PROGRAM_ST,
        "initial_persist_program",
        request.inputs,
        request.outputs,
    )
    assert compiled.ok is True, compiled.diagnostics

    # harness must guard the initial-value block with the scan counter
    composed = compiled.metadata["composed_source"]
    assert "IF __fatgym_scan = 0 THEN" in composed

    result = backend.execute(compiled, request)
    _assert_initial_persistence_trace(result)

    # a scan-0 StimulusEvent must override the initial value in scan 0 (initial runs first)
    override_request = ExecutionRequest(
        scan_interval_ms=10,
        total_scans=4,
        inputs=request.inputs,
        outputs=request.outputs,
        stimulus=[StimulusEvent(scan=0, set_values={"Start": True})],
    )
    override = backend.execute(compiled, override_request)
    assert override.status == "OK", override.diagnostics
    assert [row.inputs["Start"] for row in override.trace] == [True, True, True, True]
    assert [row.outputs["EchoStart"] for row in override.trace] == [True, True, True, True]


def test_initial_applies_only_at_scan_zero_for_function_block_candidate(backend: IronPLCBackend):
    """Same regression on the FUNCTION_BLOCK wrapper branch of the harness generator."""
    request = _initial_persistence_request()
    compiled = backend.compile(
        INITIAL_PERSIST_FB_ST,
        "initial_persist_fb",
        request.inputs,
        request.outputs,
    )
    assert compiled.ok is True, compiled.diagnostics
    assert compiled.metadata["pou_kind"] == "function_block"

    composed = compiled.metadata["composed_source"]
    assert "IF __fatgym_scan = 0 THEN" in composed

    result = backend.execute(compiled, request)
    _assert_initial_persistence_trace(result)

    override_request = ExecutionRequest(
        scan_interval_ms=10,
        total_scans=4,
        inputs=request.inputs,
        outputs=request.outputs,
        stimulus=[StimulusEvent(scan=0, set_values={"Start": True})],
    )
    override = backend.execute(compiled, override_request)
    assert override.status == "OK", override.diagnostics
    assert [row.inputs["Start"] for row in override.trace] == [True, True, True, True]
    assert [row.outputs["EchoStart"] for row in override.trace] == [True, True, True, True]
