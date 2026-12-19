"""Run on stdin from an empty directory using the wheel's own Python."""

import json
import os
from importlib.metadata import version
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
from tempfile import TemporaryDirectory

import plc_fat_gym
from plc_fat_gym import AcceptanceEngine
from plc_fat_gym.scenarios import ScenarioLoader


def cli(*args, env=None, expected=0, error_text=None):
    child = subprocess.run(
        [entrypoint, *args], capture_output=True, encoding="utf-8", env=env,
        stdin=subprocess.DEVNULL, timeout=45,
    )
    assert child.returncode == expected, f"installed CLI {args} exited {child.returncode}, expected {expected}"
    if error_text is not None:
        assert error_text in child.stderr, "installed CLI did not report the expected evidence error"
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

# Create one real virtual archive with the installed package, then review it
# without a discoverable compiler or the original scenario directory.
with TemporaryDirectory(dir=Path.cwd(), prefix="archived-review-") as tmp:
    work = Path(tmp)
    archive = work / "archive"
    case_id = "tc02_enable_single_count"
    scenario = "auto_counter_004"
    source = ScenarioLoader().load_scenario(scenario).reference_source
    assert source is not None
    with AcceptanceEngine(artifacts_dir=archive) as engine:
        saved = engine.run_scenario(scenario, source, test_case_ids=[case_id])
    assert saved.outcome.value == "ACCEPTED" and saved.passed_cases == 1

    def snapshot(root):
        return {p.relative_to(root): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in root.rglob("*") if p.is_file()}

    def review_args(root):
        return ("--artifacts-dir", root, "--scenarios-dir", work / "no-scenario",
                "report", saved.run_id, "--format", "summary-json")

    before = snapshot(archive)
    summary = json.loads(cli(*review_args(archive), env=no_tools))
    assert summary["recorded_outcome"] == "ACCEPTED" and summary["case_scope"] == "subset"
    assert summary["selected_case_count"] == 1 and summary["trace_cases_verified"] == 1

    incomplete = work / "incomplete-copy"
    shutil.copytree(archive, incomplete)
    (incomplete / saved.run_id / "traces" / f"{case_id}.jsonl").unlink()
    incomplete_before = snapshot(incomplete)
    assert cli(*review_args(incomplete), env=no_tools, expected=2, error_text="missing trace file") == ""
    assert snapshot(archive) == before and snapshot(incomplete) == incomplete_before

assert not Path("artifacts").exists()
print("Installed wheel: 5 scenarios, 40 cases, 26 defects; doctor, offline coverage and archive review verified.")
