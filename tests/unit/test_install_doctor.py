"""The diagnostic must only run the compiler's version subcommand (no VM)."""

import json
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from plc_fat_gym import doctor
from plc_fat_gym.backends import ironplc
from plc_fat_gym.cli import app

TOOLS = {"ironplcc": sys.executable, "ironplcmcp": sys.executable}
RUNNER = CliRunner()


@pytest.mark.parametrize(("output", "code", "status", "version"), [
    ("ironplcc version 0.241.0\n", 0, "ok", "0.241.0"),
    ("ironplcc version 0.242.0\n", 0, "version_mismatch", "0.242.0"),
    ("ironplcc version 0.241.0\n", 1, "version_nonzero", None),
    ("something else v0.241.0", 0, "version_unrecognized", None),
])
def test_version_probe_uses_only_trusted_compiler_version(monkeypatch, output, code, status, version):
    monkeypatch.setattr(doctor, "find_ironplc_binaries", lambda: TOOLS)
    calls = []

    def probe(args, **options):
        calls.append(args)
        assert options["timeout"] == 3 and options["stdin"] == subprocess.DEVNULL
        return subprocess.CompletedProcess(args, code, stdout=output)

    monkeypatch.setattr(doctor.subprocess, "run", probe)
    result = RUNNER.invoke(app, ["doctor", "--json"])
    assert result.exit_code == (0 if status == "ok" else 1), result.output
    payload = json.loads(result.stdout)
    assert calls == [[sys.executable, "version"]]
    assert payload["ironplc"]["status"] == status
    assert payload["ironplc"]["detected_version"] == version
    assert payload["ironplc"]["probe_exit_code"] == code
    assert payload["ok"] == (status == "ok")
    assert payload["scenarios"] == {"status": "ok", "validated": 5}
    assert payload["next_steps"] and sys.executable not in result.stdout


@pytest.mark.parametrize(("error", "status"), [
    (subprocess.TimeoutExpired("version", 3), "version_timeout"),
    (OSError("cannot start"), "version_start_error"),
])
def test_version_probe_reports_timeout_separately_from_unstartable(monkeypatch, error, status):
    monkeypatch.setattr(doctor, "find_ironplc_binaries", lambda: TOOLS)
    def probe(*args, **kwargs):
        raise error
    monkeypatch.setattr(doctor.subprocess, "run", probe)
    result = RUNNER.invoke(app, ["doctor"])
    assert result.exit_code == 1 and status in result.output and "Next:" in result.output


def test_missing_tools_offline_no_subprocess_or_artifacts(monkeypatch, tmp_path):
    # Isolate real adapter discovery from any installed tools, including CI.
    monkeypatch.setattr(ironplc, "_project_root", lambda: tmp_path)
    monkeypatch.setattr(ironplc.shutil, "which", lambda _: None)
    for var in ("PLC_FAT_GYM_IRONPLC_DIR", "LOCALAPPDATA", "ProgramFiles", "ProgramFiles(x86)"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: pytest.fail("no subprocess expected"))
    artifacts = tmp_path / "artifacts"
    result = RUNNER.invoke(app, ["--artifacts-dir", str(artifacts), "doctor", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["ironplc"]["status"] == "required_binary_missing"
    assert payload["ironplc"]["missing_required"] == ["ironplcc", "ironplcmcp"]
    assert "PLC_FAT_GYM_IRONPLC_DIR" in payload["next_steps"][0]
    assert not artifacts.exists()


@pytest.mark.parametrize("status", ["not_a_directory", "empty", "invalid_or_unreadable"])
def test_bad_scenarios_are_reported_independently(monkeypatch, tmp_path, status):
    root = tmp_path / "scenarios"
    if status != "not_a_directory":
        root.mkdir()
    if status == "invalid_or_unreadable":
        invalid = root / "sample"
        invalid.mkdir()
        (invalid / "scenario.yaml").write_text("not: valid", encoding="utf-8")
    monkeypatch.setattr(doctor, "find_ironplc_binaries", lambda: {})
    result = RUNNER.invoke(app, ["--scenarios-dir", str(root), "doctor", "--json"])
    assert result.exit_code == 1
    payload = json.loads(result.stdout)
    assert payload["scenarios"]["status"] == status
    assert payload["ironplc"]["status"] == "required_binary_missing"
    assert len(payload["next_steps"]) == 2


def test_unusable_runtime_component_reported_without_running(monkeypatch):
    monkeypatch.setattr(doctor, "find_ironplc_binaries", lambda: {"ironplcc": "cc", "ironplcmcp": "mcp"})
    monkeypatch.setattr(doctor.os, "access", lambda path, mode: path == "cc")
    monkeypatch.setattr(doctor.subprocess, "run", lambda *a, **kw: pytest.fail("no subprocess expected"))
    result = doctor._toolchain()
    assert result["status"] == "not_executable" and result["not_executable"] == ["ironplcmcp"]


def test_version_probe_only_inherits_minimal_environment(monkeypatch):
    for key in ("FAKE_MODEL_API_KEY", "HTTPS_PROXY", "SSH_AUTH_SOCK", "GITHUB_TOKEN"):
        monkeypatch.setenv(key, "fixture-sentinel")
    monkeypatch.setenv("SYSTEMROOT", "fixture-systemroot")

    def probe(args, **options):
        child = options["env"]
        assert child["SYSTEMROOT"] == "fixture-systemroot"
        assert set(child) <= {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "LANG", "LC_ALL"}
        assert "fixture-sentinel" not in child.values()
        return subprocess.CompletedProcess(args, 0, stdout="ironplcc version 0.241.0")

    monkeypatch.setattr(doctor.subprocess, "run", probe)
    assert doctor._version_probe(sys.executable) == ("ok", "0.241.0", 0)
