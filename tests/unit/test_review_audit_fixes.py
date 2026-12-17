"""Regression tests for confirmed external-audit findings.

These target the local hardening fixes that are easy to regress:
child-process environment isolation, error-path redaction, bounded YAML/loader
inputs, single-prefixed suite artifact paths, CLI source-size precheck, and the
bounded container/artifact lifecycle in the IronPLC adapter.
"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import plc_fat_gym.backends.ironplc as ironplc_module
from plc_fat_gym.backends.ironplc import (
    IronPLCBackend,
    IronPlcDiscovery,
    _HarnessPlan,
    _SourceMap,
    _child_environment,
)
from plc_fat_gym.core import AcceptanceEngine
from plc_fat_gym.mcp_server.tools import PlcFatGymTools
from plc_fat_gym.scenarios.loader import MAX_SCENARIO_FILE_BYTES, ScenarioLoader
from plc_fat_gym.scenarios.validator import (
    MAX_YAML_ALIASES,
    MAX_YAML_TEXT_BYTES,
    ScenarioValidationError,
    safe_load_yaml_no_duplicates,
)

ROOT = Path(__file__).resolve().parents[2]
MOTOR_SCENARIO = "motor_start_stop_001"


def _copy_motor_scenario(tmp_path: Path) -> Path:
    source = ROOT / "scenarios" / MOTOR_SCENARIO
    target = tmp_path / "scenarios" / MOTOR_SCENARIO
    shutil.copytree(source, target)
    return target


def test_child_environment_uses_allowlist_and_pins_temp_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workdir = tmp_path / "session"
    workdir.mkdir()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secret")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid")
    monkeypatch.setenv("LANG", "C.UTF-8")

    env = _child_environment(str(workdir))

    assert env["TEMP"] == env["TMP"] == env["TMPDIR"] == str(workdir)
    assert env.get("LANG") == "C.UTF-8"
    assert "OPENAI_API_KEY" not in env
    assert "GITHUB_TOKEN" not in env
    assert "HTTPS_PROXY" not in env


def test_scrub_redacts_posix_absolute_paths_but_not_relative_paths(tmp_path: Path) -> None:
    tool = object.__new__(PlcFatGymTools)
    artifacts = (tmp_path / "artifacts").resolve()
    tool._engine = SimpleNamespace(artifacts_dir=artifacts, scenarios_dir=tmp_path / "scenarios")  # type: ignore[assignment]
    raw = (
        f"cannot read {artifacts}/run/result.json; /etc/passwd; "
        "C:\\Users\\secret.txt; relative/path.yaml; https://example.com/docs"
    )

    cleaned = tool._scrub(raw)

    assert str(artifacts) not in cleaned
    assert "/etc/passwd" not in cleaned
    assert "C:\\Users\\secret.txt" not in cleaned
    assert "<managed-root>" in cleaned
    assert "<path>" in cleaned
    assert "relative/path.yaml" in cleaned
    assert "https://example.com/docs" in cleaned


def test_yaml_alias_and_text_size_limits() -> None:
    at_limit = "anchor: &a 1\n" + "".join(
        f"k{index}: *a\n" for index in range(MAX_YAML_ALIASES)
    )
    parsed = safe_load_yaml_no_duplicates(at_limit)
    assert len(parsed) == MAX_YAML_ALIASES + 1

    too_many = at_limit + "extra: *a\n"
    with pytest.raises(ScenarioValidationError, match="too many YAML aliases"):
        safe_load_yaml_no_duplicates(too_many)

    too_big = "a: " + "x" * MAX_YAML_TEXT_BYTES
    with pytest.raises(ScenarioValidationError, match="exceeds the 1048576-byte limit"):
        safe_load_yaml_no_duplicates(too_big)


def test_loader_rejects_symlinked_required_file_outside_scenario(tmp_path: Path) -> None:
    target = _copy_motor_scenario(tmp_path)
    outside = tmp_path / "outside_tests.yaml"
    shutil.copy2(target / "tests.yaml", outside)
    (target / "tests.yaml").unlink()
    try:
        (target / "tests.yaml").symlink_to(outside)
    except OSError as exc:  # e.g. Windows without symlink privilege
        pytest.skip(f"symlinks are unavailable in this environment: {exc}")

    loader = ScenarioLoader(tmp_path / "scenarios")
    with pytest.raises(ScenarioValidationError, match="resolves outside scenario directory"):
        loader.load_scenario(MOTOR_SCENARIO)


def test_loader_rejects_oversized_scenario_file(tmp_path: Path) -> None:
    target = _copy_motor_scenario(tmp_path)
    (target / "tests.yaml").write_text(
        "x" * (MAX_SCENARIO_FILE_BYTES + 1), encoding="utf-8"
    )
    loader = ScenarioLoader(tmp_path / "scenarios")
    with pytest.raises(ScenarioValidationError, match="file exceeds the 1048576-byte limit"):
        loader.load_scenario(MOTOR_SCENARIO)


def test_suite_artifact_dir_does_not_double_prefix(tmp_path: Path) -> None:
    scenarios = tmp_path / "scenarios"
    scenarios.mkdir()
    engine = AcceptanceEngine(scenarios_dir=scenarios, artifacts_dir=tmp_path / "artifacts")
    try:
        suite = engine.run_suite([], save_artifacts=True)
    finally:
        engine.close()

    assert suite.suite_id.startswith("suite_")
    assert not suite.suite_id.startswith("suite_suite_")
    assert Path(suite.artifact_dir).name == suite.suite_id
    assert Path(suite.suite_json_path).parent == Path(suite.artifact_dir)
    assert Path(suite.suite_json_path).is_file()


def test_cli_validate_rejects_oversized_source_before_reading(tmp_path: Path) -> None:
    oversized = tmp_path / "too_large.st"
    oversized.write_bytes(b"x" * (256 * 1024 + 1))
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "plc_fat_gym.cli",
            "--artifacts-dir",
            str(tmp_path / "artifacts"),
            "validate",
            str(oversized),
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    output = completed.stdout + "\n" + completed.stderr

    assert completed.returncode == 2, output
    assert "exceeds the 262144-byte limit" in output
    assert "262145 bytes" in output


def test_compile_bounds_retained_containers_and_content_addresses_artifacts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        ironplc_module,
        "_build_harness",
        lambda source_code, inputs, outputs, stimulus: _HarnessPlan(
            composed_source=source_code,
            source_map=_SourceMap([]),
            program_name="Main",
            pou_kind="program",
            scan_var="__scan",
            inputs={},
            outputs={},
            internals=[],
            trace_vars=[],
        ),
    )
    backend = IronPLCBackend(ironplc_dir=str(tmp_path / "unused-toolchain"))
    backend._discovery = IronPlcDiscovery(
        binaries={"ironplcmcp": "unused"}, version="0.0.0-test", available=True
    )
    workdir = tmp_path / "work"
    workdir.mkdir()
    backend._workdir = str(workdir)
    dropped: list[str] = []

    class _FakeClient:
        alive = True

        def call_tool(self, name: str, arguments: dict[str, object], timeout: float = 15.0) -> dict[str, object]:
            if name == "container_drop":
                dropped.append(str(arguments["container_id"]))
            return {}

        def kill(self) -> None:
            self.alive = False

    backend._client = _FakeClient()  # type: ignore[assignment]
    compile_calls = 0

    def fake_call_tool(name: str, arguments: dict[str, object], timeout: float = 15.0) -> dict[str, object]:
        nonlocal compile_calls
        assert name == "compile"
        payload = f"container-{compile_calls}".encode("utf-8")
        container_id = f"container-{compile_calls}"
        compile_calls += 1
        return {
            "ok": True,
            "diagnostics": [],
            "container_id": container_id,
            "container_base64": base64.b64encode(payload).decode("ascii"),
            "tasks": [],
        }

    monkeypatch.setattr(backend, "_call_tool", fake_call_tool)
    source = "PROGRAM Main\nEND_PROGRAM\n"
    try:
        compiled = [backend.compile(source, program_id="candidate") for _ in range(10)]
        assert all(item.ok for item in compiled)
        assert backend._container_ids == [f"container-{index}" for index in range(2, 10)]
        assert dropped == ["container-0", "container-1"]

        artifact_paths = [Path(item.artifact_path) for item in compiled if item.artifact_path]
        assert len(artifact_paths) == 10
        assert len({path.name for path in artifact_paths}) == 10
        for index, path in enumerate(artifact_paths):
            assert path.is_file()
            assert (path.parent / path.name).name.startswith("candidate_")
            assert path.suffix == ".iplc"
            assert path.read_bytes() == f"container-{index}".encode("utf-8")
    finally:
        backend.close()
