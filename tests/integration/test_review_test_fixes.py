"""Independent regression / negative-control tests added by the test-quality review (task-9).

These tests intentionally avoid mocking the behaviour under test:

* the weak-suite negative control drives the REAL IronPLC backend through the real MCP
  JSON-RPC stdio transport;
* protocol failure paths are exercised against a tiny stdio JSON-RPC peer, not by
  monkeypatching ``_McpClient`` internals;
* the missing-toolchain path is verified through the public backend methods.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from plc_fat_gym.backends.base import CompiledProgram, ExecutionRequest
from plc_fat_gym.backends.ironplc import (
    IronPLCBackend,
    IronPlcDiscovery,
    _McpClient,
    _McpError,
    _McpTimeout,
    discover_ironplc,
)
from plc_fat_gym.core import AcceptanceEngine
from plc_fat_gym.verification import AcceptanceOutcome, TestQualityEngine
from plc_fat_gym.verification.test_quality import DefectCategory

ROOT = Path(__file__).resolve().parents[2]
MOTOR_SCENARIO = "motor_start_stop_001"
IRONPLC_AVAILABLE = discover_ironplc().available
requires_ironplc = pytest.mark.skipif(
    not IRONPLC_AVAILABLE,
    reason="IronPLC toolchain not installed; real-backend negative control skipped (no false pass)",
)


# ---------------------------------------------------------------------------------------------
# H-1: real backend + genuinely weak suite must show missed non-equivalent mutants
# ---------------------------------------------------------------------------------------------


def _copy_weak_suite(tmp_path: Path) -> Path:
    """Copy the motor scenario and shrink it to a suite that cannot catch the defects."""
    source = ROOT / "scenarios" / MOTOR_SCENARIO
    target = tmp_path / "scenarios" / MOTOR_SCENARIO
    shutil.copytree(source, target)

    tests_doc = yaml.safe_load((target / "tests.yaml").read_text(encoding="utf-8"))
    tests_doc["test_cases"] = [
        case for case in tests_doc["test_cases"] if case["id"] == "tc01_initial_state"
    ]
    (target / "tests.yaml").write_text(
        yaml.safe_dump(tests_doc, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )

    manifest_path = target / "defective_examples" / "manifest.yaml"
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    keep = {"missing_latch", "syntax_error_sample", "equivalent_refactor"}
    manifest["defects"] = [d for d in manifest["defects"] if d["id"] in keep]
    manifest_path.write_text(
        yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return target


@requires_ironplc
def test_quality_weak_suite_negative_control_misses_valid_mutant(tmp_path: Path) -> None:
    """The current suite catches nothing; quality must report 0% with a strict denominator.

    Only ``tc01_initial_state`` is kept: all inputs false, Motor/Fault false.  The
    ``missing_latch`` mutant has the same initial outputs, so the weak suite accepts it.
    """
    _copy_weak_suite(tmp_path)
    engine = AcceptanceEngine(
        scenarios_dir=tmp_path / "scenarios",
        artifacts_dir=tmp_path / "artifacts",
    )
    try:
        report = engine.evaluate_test_quality(
            MOTOR_SCENARIO, backend="ironplc", scan_interval_ms=10, seed=42
        )
    finally:
        engine.close()

    assert report.backend_name == "ironplc"
    assert report.backend_version not in ("", "unavailable")
    assert report.reference_passed is True
    assert report.reference_outcome == AcceptanceOutcome.ACCEPTED
    assert report.total_samples == 3
    # strict denominator: compile error and declared-equivalent samples are excluded
    assert report.valid_non_equivalent_count == 1
    assert report.compile_error_count == 1
    assert report.equivalent_mutant_count == 1
    # ... and the weak suite misses the only valid non-equivalent mutant
    assert report.detected_count == 0
    assert report.missed_count == 1
    assert report.missed_sample_ids == ["missing_latch"]
    assert report.detection_rate == 0.0
    assert report.detection_rate_pct == 0.0

    missed = next(item for item in report.items if item.sample_id == "missing_latch")
    assert missed.declared_category == DefectCategory.VALID_NON_EQUIVALENT
    assert missed.observed_category == DefectCategory.VALID_NON_EQUIVALENT
    assert missed.detected is False
    assert missed.outcome == AcceptanceOutcome.ACCEPTED
    assert missed.failing_test_cases == []


# ---------------------------------------------------------------------------------------------
# M-3: missing toolchain is an honest UNSUPPORTED report, never a false pass
# ---------------------------------------------------------------------------------------------


def test_missing_toolchain_is_reported_not_silently_passed() -> None:
    backend = IronPLCBackend()
    try:
        backend._discovery = IronPlcDiscovery(binaries={}, version="unavailable", available=False)
        caps = backend.capabilities()
        assert caps.available is False
        assert caps.supports_compilation is False
        assert caps.supports_validation is False
        assert caps.supports_per_scan_trace is False

        validation = backend.validate("PROGRAM Main\nEND_PROGRAM\n")
        assert validation.ok is False
        assert validation.backend_version == "unavailable"
        assert any(d.code == "IRONPLC_NOT_FOUND" for d in validation.diagnostics)

        compiled = backend.compile("PROGRAM Main\nEND_PROGRAM\n")
        assert compiled.ok is False
        assert any(d.code == "IRONPLC_NOT_FOUND" for d in compiled.diagnostics)

        execution = backend.execute(
            CompiledProgram(
                ok=True,
                program_id="candidate",
                program_name="Main",
                source_code="PROGRAM Main\nEND_PROGRAM\n",
                source_sha256="0" * 64,
                backend_name="ironplc",
                backend_version="unavailable",
            ),
            ExecutionRequest(scan_interval_ms=10, total_scans=5, inputs={}, outputs={}),
        )
        assert execution.status == "UNSUPPORTED"
        assert execution.termination_reason == "backend_unavailable"
        assert any(d.code == "IRONPLC_NOT_FOUND" for d in execution.diagnostics)
    finally:
        backend.close()


# ---------------------------------------------------------------------------------------------
# M-5: TestQualityEngine.evaluate is a staticmethod; the empty-bundle path must not NameError
# ---------------------------------------------------------------------------------------------


class _EmptyScenarioEngine:
    def __init__(self) -> None:
        self._caps = [
            type("Cap", (), {"backend_name": "ironplc", "backend_version": "9.9.9-test"})()
        ]

    def get_scenario(self, scenario_id: str):
        return type(
            "Bundle",
            (),
            {"reference_source": None, "defects_manifest": None, "defective_sources": {}},
        )()

    def list_backends(self):
        return self._caps


def test_quality_evaluate_empty_bundle_does_not_raise_nameerror() -> None:
    """Regression for ``self._probe_backend_version`` inside a @staticmethod (NameError)."""
    report = TestQualityEngine.evaluate(_EmptyScenarioEngine(), "empty_scenario")
    assert report.scenario_id == "empty_scenario"
    assert report.backend_name == "ironplc"
    assert report.backend_version == "9.9.9-test"
    assert report.reference_passed is False
    assert report.total_samples == 0
    assert report.valid_non_equivalent_count == 0
    assert report.detected_count == 0
    assert report.detection_rate is None
    assert report.detection_rate_pct is None
    assert report.missed_sample_ids == []


# ---------------------------------------------------------------------------------------------
# M-1: MCP transport fault injection through a real stdio JSON-RPC peer
# ---------------------------------------------------------------------------------------------

_FAKE_MCP_SERVER = r'''
import json
import sys
import time

mode = sys.argv[1] if len(sys.argv) > 1 else "timeout"


def send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        req = json.loads(line)
    except Exception:
        continue
    method = req.get("method")
    rid = req.get("id")
    if method == "initialize":
        if mode == "init_error":
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": "init boom"}})
            continue
        send({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "serverInfo": {"name": "fake-ironplc", "version": "0.0.0"},
            },
        })
        continue
    if method == "notifications/initialized":
        continue
    if method != "tools/call":
        continue
    if mode == "timeout":
        time.sleep(60)
        continue
    if mode == "exit":
        sys.stdout.close()
        sys.exit(0)
    if mode == "error":
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "tool lost"}})
        continue
    if mode == "is_error":
        send({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"isError": True, "content": [{"type": "text", "text": "{\"ok\": false}"}]},
        })
        continue
    if mode == "non_json":
        send({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"isError": False, "content": [{"type": "text", "text": "not json at all"}]},
        })
        continue
    if mode == "no_text":
        send({"jsonrpc": "2.0", "id": rid, "result": {"isError": False, "content": []}})
        continue
    if mode == "garbage_then_ok":
        sys.stdout.write("### not-json chatter\n")
        sys.stdout.flush()
        send({
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"isError": False, "content": [{"type": "text", "text": "{\"ok\": true}"}]},
        })
        continue
    if mode == "oversize_line":
        sys.stdout.write("x" * 4096 + "\n")
        sys.stdout.flush()
        continue
'''


def _write_fake_launcher(
    tmp_path: Path, script: Path, mode: str, *, stem: str | None = None
) -> Path:
    """Write a platform-native launcher for the fake MCP peer."""

    name = stem or f"fake_mcp_{mode}"
    if os.name == "nt":
        launcher = tmp_path / f"{name}.cmd"
        launcher.write_text(
            f'@echo off\r\n"{sys.executable}" "{script}" {mode}\r\n', encoding="utf-8"
        )
        return launcher
    launcher = tmp_path / f"{name}.sh"
    launcher.write_text(
        "#!/bin/sh\n"
        f"exec {shlex.quote(sys.executable)} {shlex.quote(str(script))} {shlex.quote(mode)}\n",
        encoding="utf-8",
    )
    launcher.chmod(0o755)
    return launcher


def _start_fake_client(tmp_path: Path, mode: str) -> _McpClient:
    script = tmp_path / "fake_mcp_peer.py"
    if not script.exists():
        script.write_text(_FAKE_MCP_SERVER, encoding="utf-8")
    launcher = _write_fake_launcher(tmp_path, script, mode)
    client = _McpClient(str(launcher), str(tmp_path))
    client.ensure_started(timeout=10.0)
    return client


def test_mcp_client_call_timeout_raises_mcp_timeout(tmp_path: Path) -> None:
    client = _start_fake_client(tmp_path, "timeout")
    try:
        with pytest.raises(_McpTimeout, match="Timed out waiting for IronPLC MCP response"):
            client.call_tool("run", {"container_id": "x"}, timeout=0.25)
    finally:
        client.kill()


@pytest.mark.parametrize(
    ("mode", "fragment"),
    [
        ("init_error", "MCP initialize failed"),
        ("error", "MCP tool 'run' error"),
        ("is_error", "MCP tool 'run' failed"),
        ("non_json", "returned non-JSON text"),
        ("no_text", "returned no text content"),
        ("exit", "closed stdout while waiting for 'tools/call'"),
    ],
)
def test_mcp_client_protocol_failures_surface(tmp_path: Path, mode: str, fragment: str) -> None:
    if mode == "init_error":
        script = tmp_path / "fake_mcp_peer.py"
        script.write_text(_FAKE_MCP_SERVER, encoding="utf-8")
        launcher = _write_fake_launcher(
            tmp_path, script, "init_error", stem="fake_mcp_init"
        )
        client = _McpClient(str(launcher), str(tmp_path))
        try:
            with pytest.raises(_McpError, match=fragment):
                client.ensure_started(timeout=10.0)
        finally:
            client.kill()
        return

    client = _start_fake_client(tmp_path, mode)
    try:
        with pytest.raises(_McpError, match=fragment):
            client.call_tool("run", {"container_id": "x"}, timeout=5.0)
    finally:
        client.kill()


def test_mcp_client_ignores_unrelated_non_json_lines(tmp_path: Path) -> None:
    client = _start_fake_client(tmp_path, "garbage_then_ok")
    try:
        assert client.call_tool("check", {}, timeout=5.0) == {"ok": True}
    finally:
        client.kill()


def test_mcp_client_rejects_oversized_response_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("plc_fat_gym.backends.ironplc.MAX_MCP_LINE_BYTES", 1024)
    client = _start_fake_client(tmp_path, "oversize_line")
    try:
        with pytest.raises(_McpError, match="exceeded the 1024-byte limit"):
            client.call_tool("check", {}, timeout=5.0)
        assert client.proc is None
    finally:
        client.kill()


# ---------------------------------------------------------------------------------------------
# H-05: CLI enforces the scenario's supported scan interval instead of emitting a bogus
# "reference REJECTED" quality report at an unsupported scan interval
# ---------------------------------------------------------------------------------------------

_QUALITY_DIR = "quality"
_TRAFFIC_SCENARIO = "traffic_light_003"
_SUPPORTED_SCAN_MS = 10


def _run_quality_cli(tmp_path: Path, scan_interval_ms: int) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "plc_fat_gym.cli",
            "--artifacts-dir",
            str(tmp_path),
            "quality",
            _TRAFFIC_SCENARIO,
            "--scan-interval-ms",
            str(scan_interval_ms),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


@requires_ironplc
def test_quality_cli_rejects_unsupported_scan_interval(tmp_path: Path) -> None:
    """H-05: scan interval 20ms must fail fast; no misleading quality report may be produced."""
    completed = _run_quality_cli(tmp_path, 20)
    output = completed.stdout + "\n" + completed.stderr

    assert completed.returncode != 0, f"quality command accepted unsupported 20ms interval:\n{output}"
    assert "[10]" in output or "10 ms" in output or "10ms" in output, output
    lowered = output.lower()
    assert (
        "仅支持" in output
        or "only supports" in lowered
        or "only supports" in lowered.replace("支持", "")
        or ("supported" in lowered and "scan" in lowered)
    ), f"no explicit supported-scan-interval explanation in output:\n{output}"
    assert "Test Quality Report" not in output, f"misleading report was emitted:\n{output}"
    assert "NOT PASSED" not in output, f"misleading reference verdict was emitted:\n{output}"
    assert "REJECTED" not in output, f"misleading defect report was emitted:\n{output}"
    assert not (tmp_path / _QUALITY_DIR / _TRAFFIC_SCENARIO / "quality_report.json").exists(), (
        "an unsupported scan interval still wrote a quality_report.json"
    )


@requires_ironplc
def test_quality_cli_accepts_supported_scan_interval(tmp_path: Path) -> None:
    completed = _run_quality_cli(tmp_path, _SUPPORTED_SCAN_MS)
    output = completed.stdout + "\n" + completed.stderr
    assert completed.returncode == 0, output
    assert re.search(r"Reference:\s+PASSED", output), output
    assert "Test Quality Report" in output, output

    report_path = tmp_path / _QUALITY_DIR / _TRAFFIC_SCENARIO / "quality_report.json"
    assert report_path.exists(), f"missing quality_report.json:\n{output}"
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["scenario_id"] == _TRAFFIC_SCENARIO
    assert payload["reference_passed"] is True
    assert payload["backend_name"] == "ironplc"
    assert payload["backend_version"] not in ("", "unavailable")
