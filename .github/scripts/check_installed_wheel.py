"""Run on stdin from an empty directory using the wheel's own Python."""

import json
import os
from importlib.metadata import version
from pathlib import Path
import subprocess
import sys
import sysconfig

import plc_fat_gym
from plc_fat_gym.scenarios import ScenarioLoader


def cli(*args, env=None, expected=0):
    child = subprocess.run(
        [entrypoint, *args], capture_output=True, encoding="utf-8", env=env,
        stdin=subprocess.DEVNULL, timeout=45,
    )
    assert child.returncode == expected, f"installed CLI {args} exited {child.returncode}, expected {expected}"
    return child.stdout


checkout = Path(sys.argv[1]).resolve()
prefix = Path(sys.prefix).resolve()
package = (Path(sysconfig.get_path("purelib")) / "plc_fat_gym").resolve()
assert not prefix.is_relative_to(checkout) and not Path.cwd().resolve().is_relative_to(checkout)
assert Path(plc_fat_gym.__file__).resolve().parent == package
assert ScenarioLoader().scenarios_dir.resolve() == package / "_data" / "scenarios"
entrypoint = Path(sysconfig.get_path("scripts")) / ("plc-fat-gym.exe" if os.name == "nt" else "plc-fat-gym")
assert entrypoint.is_file() and entrypoint.is_relative_to(prefix)
assert cli("version").splitlines()[0] == f"plc-fat-gym {version('plc-fat-gym')}"

# The same no-activation launcher shown in both READMEs, from outside the checkout.
from_uv = subprocess.run(
    ["uv", "run", "--no-project", "--python", ".venv", "plc-fat-gym", "scenarios", "--json"],
    env={**os.environ, "UV_OFFLINE": "1"}, stdin=subprocess.DEVNULL,
    capture_output=True, encoding="utf-8", timeout=45, check=True,
)
scenarios = json.loads(from_uv.stdout)
assert len(scenarios) == 5
assert sum(s["test_case_count"] for s in scenarios) == 40
assert sum(s["defect_sample_count"] for s in scenarios) == 26

ready = json.loads(cli("doctor", "--json"))
assert ready["ok"] and ready["ironplc"]["detected_version"] == "0.241.0"
assert ready["scenarios"] == {"status": "ok", "validated": 5}

# An absolute wheel entrypoint works with discovery's PATH, explicit override and
# Windows install-directory hints removed. No system installation is modified.
system_keys = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL"}
no_tools = {k: v for k, v in os.environ.items() if k.upper() in system_keys}
no_tools.update(PATH="", PYTHONUTF8="1")
missing = json.loads(cli("doctor", "--json", env=no_tools, expected=1))
assert not missing["ok"] and missing["ironplc"]["status"] == "required_binary_missing"
inventory = json.loads(cli("show", "conveyor_sorting_001", "--coverage", "--json", env=no_tools))
assert inventory["kind"] == "static_output_assertions"
alarm = next(row for row in inventory["outputs"] if row["output"] == "FaultAlarm")
assert alarm["expected_bool_values"] == [False, True] and alarm["assertion_count"] >= 2
assert not Path("artifacts").exists()
print("Installed wheel: 5 scenarios, 40 cases, 26 defect samples; doctor and runtime-free coverage verified.")
