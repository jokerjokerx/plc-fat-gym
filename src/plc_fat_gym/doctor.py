"""Read-only installation checks. No backend, simulator or device is started."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .backends.ironplc import find_ironplc_binaries
from .scenarios import ScenarioLoader

TESTED_IRONPLC_VERSION = "0.241.0"
_REQUIRED = ("ironplcc", "ironplcmcp")
# Absolute executable + "version" needs neither search paths nor user credentials.
_VERSION_ENV_ALLOWLIST = ("SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "LANG", "LC_ALL")


def _version_probe(compiler: str) -> tuple[str, str | None, int | None]:
    """Only ask the already-discovered local compiler for its version."""
    try:
        result = subprocess.run(
            [compiler, "version"], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            encoding="utf-8", errors="replace", timeout=3, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={key: val for key in _VERSION_ENV_ALLOWLIST
                 if (val := os.environ.get(key)) is not None},
        )
    except subprocess.TimeoutExpired:
        return "version_timeout", None, None
    except OSError:
        return "version_start_error", None, None
    if result.returncode != 0:
        return "version_nonzero", None, result.returncode
    match = re.search(r"^ironplcc\s+version\s+([0-9][\w.+-]*)\s*$", result.stdout, re.I | re.M)
    if not match:
        return "version_unrecognized", None, 0
    version = match.group(1)
    return ("ok" if version == TESTED_IRONPLC_VERSION else "version_mismatch"), version, 0


def _toolchain() -> dict[str, Any]:
    found = find_ironplc_binaries()
    missing = [name for name in _REQUIRED if name not in found]
    not_executable = [
        name for name in _REQUIRED if name in found and not os.access(found[name], os.X_OK)
    ]
    version = exit_code = None
    if missing:
        status = "required_binary_missing"
    elif not_executable:
        status = "not_executable"
    else:
        status, version, exit_code = _version_probe(found["ironplcc"])
    return {
        "status": status, "tested_version": TESTED_IRONPLC_VERSION,
        "detected_version": version, "probe_exit_code": exit_code,
        "missing_required": missing, "not_executable": not_executable,
    }


def _scenario_check(scenarios_dir: Path | None) -> dict[str, Any]:
    try:
        loader = ScenarioLoader(scenarios_dir)
        if not loader.scenarios_dir.is_dir():
            return {"status": "not_a_directory", "validated": 0}
        scenarios = loader.list_scenarios()
    except (OSError, ValueError):
        return {"status": "invalid_or_unreadable", "validated": None}
    return {"status": "ok" if scenarios else "empty", "validated": len(scenarios)}


def check_installation(scenarios_dir: Path | None = None) -> dict[str, Any]:
    """Check the pinned setup; do not modify it, install tools, or claim a run passed."""
    toolchain = _toolchain()
    scenarios = _scenario_check(scenarios_dir)
    steps = []
    status = toolchain["status"]
    if status == "required_binary_missing":
        steps.append(
            f"Install the tested IronPLC {TESTED_IRONPLC_VERSION} release (README: Quick Start), "
            "or point PLC_FAT_GYM_IRONPLC_DIR at a trusted folder containing ironplcc and ironplcmcp."
        )
    elif status == "not_executable":
        steps.append("Check execution permissions for the listed IronPLC tools.")
    elif status == "version_mismatch":
        steps.append(f"Use IronPLC {TESTED_IRONPLC_VERSION} to match CI; other versions have not been verified.")
    elif status != "ok":
        steps.append("Run ironplcc version in the trusted installation and check the compiler output and permissions.")
    if scenarios["status"] != "ok":
        steps.append("Use --scenarios-dir DIR before the command; run scenarios with the same directory for details.")
    ok = not steps
    if ok:
        steps.append("Run plc-fat-gym scenarios to choose a virtual scenario.")
    return {"ok": ok, "ironplc": toolchain, "scenarios": scenarios, "next_steps": steps}
