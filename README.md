# PLC-FAT-Gym

**An open-source, reproducible virtual commissioning and acceptance testing framework for AI-generated PLC programs.**

[简体中文](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Scenario Format](docs/scenario-format.md) · [MCP Tools](docs/mcp-tools.md) · [Safety Boundaries](docs/safety-boundaries.md)

> **What a failed test looks like:** Two conveyor programs compile. With the same virtual inputs, the defective one passes **5/7**: at scan 5 the conveyor is still on when it should be off. The reference passes **7/7**. [View the evidence](docs/virtual-conveyor-report.md) · [Run the demo](#quick-start) · [See the script](examples/minimal_fat_demo.py)

[![CI](https://github.com/jokerjokerx/plc-fat-gym/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jokerjokerx/plc-fat-gym/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)
![IronPLC v0.241.0](https://img.shields.io/badge/IronPLC-v0.241.0-6f42c1.svg)
![Scenario schema v1.0](https://img.shields.io/badge/scenario%20schema-v1.0-blue.svg)
[![GitHub Release](https://img.shields.io/github/v/release/jokerjokerx/plc-fat-gym)](https://github.com/jokerjokerx/plc-fat-gym/releases)

> **Virtual-only. Not a functional-safety certification tool.**
> PLC-FAT-Gym executes candidate IEC 61131-3 Structured Text programs only inside isolated virtual software PLC backends. It is not certified or assessed under IEC 61508, IEC 62061, ISO 13849, or any other functional-safety standard, and it is not a substitute for hardware-in-the-loop (HIL) testing, certified safety PLCs, or on-site FAT/SAT. See [Safety & Certification Boundary](#safety--certification-boundary).

PLC-FAT-Gym is an independent, headless acceptance bench for IEC 61131-3 Structured Text (ST) programs, aimed at AI agents, control-program evaluators, and industrial-automation training. It does **not** generate PLC code or replace a PLC IDE. Instead, it gives a candidate program a deterministic, reproducible acceptance verdict against an open YAML industrial case corpus, using a real software PLC toolchain, per-scan evidence, and a strict test-quality metric.

The "FAT" in the name means **virtual Factory Acceptance Testing** over simulated I/O and virtual time. No real PLC, fieldbus, actuator, or physical hardware is contacted, discovered, programmed, or written to.

## At a Glance

| Area | What is actually implemented in V0.1.0 |
|---|---|
| Real PLC backend | **IronPLC v0.241.0** (`ironplcc`, `ironplcvm`, `ironplcmcp`, `ironplcvmd`); validation, compilation, and execution are performed by the real toolchain and VM |
| Stimulus model | Compiled IEC 61131-3 deterministic per-scan stimulus harness; external interactive step IPC is **not** implemented and is reported as unsupported |
| Open case corpus | **5** industrial scenarios, **40** independent acceptance test cases, **26** human-curated defect samples |
| Defect corpus | **23** valid non-equivalent defects, **2** compile-error samples, **1** equivalent mutant; strict denominator for `Detection Rate` |
| Deterministic acceptance | Five-state verdicts (`PASS`, `FAIL`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE`) and five aggregate outcomes (`ACCEPTED`, `REJECTED`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE`); no LLM participates in pass/fail decisions |
| Evidence | Per-scan JSONL traces, SHA-256 fingerprints, `result.json`, standalone HTML reports, trace replay/diff, and run-to-run regression comparison |
| Interfaces | Decoupled Python API (`AcceptanceEngine`), Typer CLI (`plc-fat-gym`), and an official MCP Python SDK stdio server exposing **13** tools |
| Dependencies | No paid LLM API dependency; no real industrial hardware dependency; pure virtual execution |
| License | MIT for the project; IronPLC, the MCP Python SDK, and runtime dependencies are OSI-compatible; no GPL or non-OSI source is included |

## Where PLC-FAT-Gym Fits

We build on, and are grateful to, a strong existing body of open industrial-automation work. The comparison below is a positioning statement, not a claim that prior projects are deficient. See [docs/research.md](docs/research.md) for the dated evidence snapshot and links.

| Project | Its primary focus | Relationship to PLC-FAT-Gym |
|---|---|---|
| **IronPLC** | MIT IEC 61131-3 compiler, bytecode VM, and MCP toolchain | The real V0.1 execution backend. PLC-FAT-Gym adds an acceptance/scenario layer, deterministic harness, evidence chain, and test-quality evaluation above it; it does not replace IronPLC. |
| **SemaPLC** | Agentic IDE that turns natural language into PLC programs and verifies them | Complementary, not a competitor for code generation. PLC-FAT-Gym accepts candidate ST programs from any generator and supplies an independent, versioned FAT benchmark and test-quality metric. |
| **OpenPLC** | Open-source software PLC runtime (GPL-3.0; Runtime v4 also offers a commercial license) | Planned as a V0.2+ external, process/container-isolated backend only. It is not shipped, linked, or vendored in the V0.1 MIT core. |
| **Salman** | Rust deterministic ST workbench with virtual clock, YAML tests, and golden traces | Shares our respect for determinism and YAML-driven tests, but is a single self-contained runtime workbench. PLC-FAT-Gym standardizes an open industrial FAT case format, adapter boundary, evidence chain, and defect-detection metric. |
| **Open Industry Project** | Browser/desktop 3D warehouse and manufacturing simulator with a built-in PLC subset | Complementary virtual-commissioning and visualization ecosystem. PLC-FAT-Gym is intentionally headless, lightweight, and focused on deterministic PLC-program acceptance. |
| **Botrail** | Robot-cell virtual commissioning and FAT-style test cases (source-available, non-OSI license) | Its virtual-commissioning/FAT model was a useful conceptual reference. We do not reuse its code or text, and we focus on generic IEC 61131-3 ST programs under an MIT-licensed, headless YAML benchmark. |
| **IEC 61131-3 Conformance Traces** | Runtime-agnostic language-semantics conformance suite with per-scan expected traces (CC0-1.0) | Inspired our per-scan trace discipline and provenance caution. It tests language/runtime semantics; PLC-FAT-Gym tests industrial control requirements and also evaluates the quality of the acceptance tests themselves. |
| **IEC 61131-3 ST/SCL Mutation Generator** | Research prototype for heuristic ST/SCL mutation generation | Useful conceptual catalog of mutation operators. We do not reuse its unlicensed code; V0.1 relies on human-curated defects and separates compile errors, equivalent mutants, and inconclusive samples from the detection-rate denominator. |

## Architecture

PLC-FAT-Gym is split into four decoupled layers. The core depends only on the Python API and the `BackendAdapter` contract; MCP protocol imports are confined to the `mcp_server` package.

```mermaid
flowchart TB
    subgraph ACCESS["1 · Access Layer"]
        SDK["Python API<br/>AcceptanceEngine"]
        CLI["Typer CLI<br/>plc-fat-gym"]
        MCPS["MCP stdio server<br/>13 tools"]
    end

    subgraph CORE["2 · Acceptance and Verification Core"]
        SCN["Scenario loader<br/>Pydantic + JSON Schema"]
        ENG["AcceptanceEngine<br/>Session · IOMapper · VirtualClock"]
        VER["Verification<br/>Assertions · Regression · Test Quality"]
        EVD["Evidence<br/>JSONL traces · JSON/HTML reports"]
    end

    subgraph ADAPTER["3 · Backend Adapter Layer"]
        PROTO["BackendAdapter<br/>capabilities · validate · compile<br/>reset · execute · read_trace · close"]
    end

    subgraph RUNTIME["4 · Virtual PLC Runtime Layer"]
        IRON["V0.1 · IronPLC v0.241.0<br/>ironplcc + ironplcmcp / VM"]
        FUTURE["V0.2+ Roadmap · OpenPLC<br/>PLCSIM Advanced · CODESYS"]
    end

    SDK --> ENG
    CLI --> ENG
    MCPS --> ENG
    SCN --> ENG
    ENG --> VER
    ENG --> EVD
    VER --> EVD
    ENG --> PROTO
    PROTO --> IRON
    PROTO -. "planned adapters" .-> FUTURE
```

### Core capabilities

- **Real software PLC execution, honestly bounded.** IronPLC validates and compiles ST into real `.iplc` bytecode containers and runs them in its deterministic VM with simulated time. External per-scan input injection is not available from `ironplcmcp run`, so the adapter compiles a deterministic IEC 61131-3 stimulus harness around the candidate program. External interactive single-step IPC is explicitly reported as unsupported (`supports_interactive_step_ipc = false`).
- **Open, versioned YAML industrial cases.** Each case is a directory containing `scenario.yaml`, `tests.yaml`, an optional `reference.st`, and an optional `defective_examples/manifest.yaml`. Unknown YAML keys and duplicate keys are rejected; Pydantic v2 models and exported JSON Schema (`scenario schema v1.0`) validate every case.
- **Deterministic five-state acceptance.** Assertions evaluate frozen inputs and end-of-scan outputs on a virtual clock. Verdicts are deterministic and never delegated to an LLM. Compilation success is never treated as functional acceptance.
- **Reproducible evidence chain.** Runs write per-case and combined JSONL traces, canonical SHA-256 fingerprints, `result.json`, and optional self-contained HTML reports. Traces can be replayed, diffed, and compared across runs for regressions or improvements.
- **Observation-first test-quality evaluation.** `TestQualityEngine` runs the reference program and every reviewed defect sample, classifies the observed outcome before consulting the declared category, and computes `Detection Rate = Detected / Valid_Non_Equivalent`. Compile errors, equivalent mutants, and inconclusive executions are reported in separate buckets and never enter the denominator.

### Deterministic acceptance semantics

| Level | Values | Notes |
|---|---|---|
| Per-test-case `Verdict` | `PASS`, `FAIL`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE` | `FAIL` means assertions were evaluated on a complete trace and at least one failed. `ERROR` covers compile/runtime/trace/infrastructure errors; `UNSUPPORTED` covers missing backend capabilities; `INCONCLUSIVE` means no decisive expected behavior was available. |
| Scenario `AcceptanceOutcome` | `ACCEPTED`, `REJECTED`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE` | Aggregate priority: compile failure → `REJECTED` (`compile_failed`); empty suite → `INCONCLUSIVE`; any `UNSUPPORTED`; any `FAIL` → `REJECTED`; any `ERROR`; any `INCONCLUSIVE`; all `PASS` → `ACCEPTED`. |

### Test-quality semantics

The bundled corpus contains **26** reviewed defect samples across five scenarios: **23** valid non-equivalent defects, **2** compile-error samples, and **1** equivalent mutant.

```text
Detection Rate = Detected_Valid_Non_Equivalent / Valid_Non_Equivalent
               = Detected / 23          # for the V0.1.0 corpus, never / 26
```

`compile_error`, `equivalent_mutant`, and `inconclusive` samples are displayed separately and excluded from both numerator and denominator. A zero-sized valid-defect set yields `null`, not `0.0`.

Observations outrank manifest declarations: a failed compilation is `compile_error` regardless of the declared category; a `REJECTED` outcome is a detected `valid_non_equivalent` sample even if it was declared `equivalent_mutant` or `compile_error`; an `ACCEPTED` declared `equivalent_mutant` stays `equivalent_mutant` (the passing cases are the equivalence evidence); other `ACCEPTED` samples are missed `valid_non_equivalent` defects. Per-sample items include `observed_case_ids` and `declaration_matches_observation`.

[Reproduce the virtual counter comparison](docs/virtual-counter-evidence.md): on five fixed, known defects, two normal cases detected **2/5**, while five boundary cases matched the full nine-case suite at **5/5**. The evidence records the actual virtual workload, not execution speed.

## Built-in Industrial Scenarios

All five scenarios are simulation-only (`simulation_only: true`) and use the `iec61131-3-ed2` dialect on IronPLC v0.241.0.

Scan-interval support is declared per scenario in `environment.supported_scan_intervals`: `traffic_light_003`, `multi_conveyor_005`, and `conveyor_sorting_001` are pinned to `[10]` ms, while `motor_start_stop_001` and `auto_counter_004` accept any legal interval (1–10000 ms). A request for an unlisted interval is rejected before execution (CLI exit code 2).

| Scenario ID | Title | Category | Difficulty | Test cases | Defect samples |
|---|---|---|---|---:|---:|
| `motor_start_stop_001` | Motor Start-Stop with Latch and E-Stop | `basic_control` | beginner | 8 | 5 |
| `auto_counter_004` | Sensor Pulse Auto-Counter with Batch-Full Control | `counting` | beginner | 9 | 5 |
| `traffic_light_003` | Intersection Traffic Light State Machine | `state_machine` | intermediate | 8 | 5 |
| `multi_conveyor_005` | Multi-Stage Conveyor Sequential Start/Stop | `sequential_control` | intermediate | 8 | 5 |
| `conveyor_sorting_001` | Automated Conveyor Sorting Line Control | `sorting` | advanced | 7 | 6 |
| **Total** | | | | **40** | **26** |

## Quick Start

### Prerequisites

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** for environment and command execution
- **IronPLC v0.241.0** binaries (`ironplcc` and `ironplcmcp` are required; `ironplcvm` and `ironplcvmd` are included in the official release). The adapter looks in `PLC_FAT_GYM_IRONPLC_DIR`, then `.tools/ironplc`, then `PATH`.

**Check your installation:** `uv run plc-fat-gym doctor` checks the scenario files and the two required tools in the same trusted local IronPLC installation. Use `--json` in CI; exit 0 means these checks match the tested **0.241.0** setup, not that a program passed. Exit 1 includes next steps for missing tools, a failed/timed-out version probe, a version mismatch, or an empty/invalid scenario directory. Set `PLC_FAT_GYM_IRONPLC_DIR` to the trusted install folder or use `--scenarios-dir DIR` before `doctor`. The check only invokes `ironplcc version` (3-second timeout); it does not launch MCP/VM, compile a program, install software, or connect to a device.

#### Install IronPLC v0.241.0

**Linux x86_64 (musl release tarball):**

```bash
mkdir -p .tools/ironplc &&
  curl -fsSL -o /tmp/ironplcc-x86_64-linux-musl.tar.gz \
    https://github.com/ironplc/ironplc/releases/download/v0.241.0/ironplcc-x86_64-linux-musl.tar.gz &&
  echo "7339d862d137def67c401647236cd4417557ee8c19f0891f5ce7faaab33c6449  /tmp/ironplcc-x86_64-linux-musl.tar.gz" | sha256sum -c - &&
  tar -xzf /tmp/ironplcc-x86_64-linux-musl.tar.gz -C .tools/ironplc &&
  chmod +x .tools/ironplc/ironplcc .tools/ironplc/ironplcvm .tools/ironplc/ironplcmcp .tools/ironplc/ironplcvmd &&
  export PLC_FAT_GYM_IRONPLC_DIR="$PWD/.tools/ironplc"
```

Paste the block as written so extraction runs only after download and checksum verification succeed.

**macOS:** download the matching `ironplcc-x86_64-macos.tar.gz` or `ironplcc-aarch64-macos.tar.gz` asset from the same `v0.241.0` release, extract it into `.tools/ironplc`, make the binaries executable, and export `PLC_FAT_GYM_IRONPLC_DIR="$PWD/.tools/ironplc"`.

**Windows x86_64 (PowerShell):**

```powershell
New-Item -ItemType Directory -Force -Path .tools/ironplc/downloads | Out-Null
curl.exe -fsSL -o .tools/ironplc/downloads/ironplcc-x86_64-windows.exe `
  "https://github.com/ironplc/ironplc/releases/download/v0.241.0/ironplcc-x86_64-windows.exe"
$expectedSha512 = "018A77942AA4975E07164B18B44F50505EBDC8BB6EEBEB0F78EF9339B69EAADB46B993E10367EA32284908D275E8EB48A9AEFFB5263551957191D154DF0190DD"
$actual = (Get-FileHash .tools/ironplc/downloads/ironplcc-x86_64-windows.exe -Algorithm SHA512).Hash
if ($actual -ne $expectedSha512) { throw "IronPLC Windows asset SHA-512 mismatch: $actual" }
$installDir = Join-Path (Get-Location) ".tools\ironplc"
Start-Process -FilePath (Resolve-Path .tools/ironplc/downloads/ironplcc-x86_64-windows.exe) `
  -ArgumentList "/S /D=$installDir" -Wait
$env:PLC_FAT_GYM_IRONPLC_DIR = $installDir
```

The Windows asset is an NSIS installer. Silent installation requires no administrator rights; do not launch it without `/S`, or it will open a GUI wizard. The release's `.sha256` file for this asset actually contains a SHA-512 digest (128 hex characters); the snippet pins that value and fails on mismatch.

### Install from a built wheel

From the checkout root, run the same commands in **Linux/macOS shell or Windows PowerShell**. Choose an unused sibling directory (`../plc-fat-wheel` below). No shell activation, administrator access or PATH edit is needed. If you already have the wheel, place it in a new folder outside the checkout, open a shell there and start at `uv venv`. Get the wheel from [GitHub Releases](https://github.com/jokerjokerx/plc-fat-gym/releases). The filename below is for version 0.1.1; substitute your wheel’s actual filename.

```text
uv build --wheel --out-dir ../plc-fat-wheel
cd ../plc-fat-wheel
uv venv --python 3.12 .venv
uv pip install --python .venv ./plc_fat_gym-0.1.1-py3-none-any.whl
uv run --no-project --python .venv plc-fat-gym scenarios
```

The last command should list five virtual scenarios, even without IronPLC. The first install normally downloads Python dependencies; an offline setup needs those dependencies in advance. For a toolchain check, replace `scenarios` with `doctor`. If you installed IronPLC under the checkout's `.tools`, keep `PLC_FAT_GYM_IRONPLC_DIR` set to the **absolute** installation directory in this shell. Return to the checkout root before running the source examples below.

The wheel bundles the five scenarios, three JSON Schemas, and the documentation under `plc_fat_gym/_data/`, so an installation outside the source checkout still lists 5 scenarios / 40 test cases / 26 defect samples. IronPLC remains an external toolchain and is discovered as described above. The runtime dependency on the MCP Python SDK is `mcp>=2.0,<3` (a standalone install may resolve newer compatible versions; the source checkout locks 2.3.0 in `uv.lock`); the server uses the v2 `MCPServer` API.

### Install and run the virtual scan-trace demo

```bash
uv sync --python 3.12
uv run python examples/minimal_fat_demo.py
```

Verified output on the real backend (abridged):

```text
Scenario: conveyor_sorting_001 - 自动化分拣传送带综合控制
Suite   : 7 acceptance test cases
Backend : real ironplc 0.241.0 (iec61131-3-ed2)

=== Step 1: defective candidate (missing_sensor_fault_handler) ===
Compile: OK
  [PASS] tc01_normal_start
  [PASS] tc02_normal_stop
  [PASS] tc03_material_sorting
  [PASS] tc04_material_counting
  [FAIL] tc05_sensor_fault_alarm  <- scan 5: Conveyor expected False, got True
  [FAIL] tc06_fault_recovery  <- scan 5: Conveyor expected False, got True
  [PASS] tc07_repeated_start
5/7 PASS
Result: REJECTED
First failure: tc05_sensor_fault_alarm @ scan 5: Conveyor expected False, got True

=== Step 2: fixed reference implementation ===
Compile: OK
  [PASS] tc01_normal_start
  [PASS] tc02_normal_stop
  [PASS] tc03_material_sorting
  [PASS] tc04_material_counting
  [PASS] tc05_sensor_fault_alarm
  [PASS] tc06_fault_recovery
  [PASS] tc07_repeated_start
7/7 PASS
Result: ACCEPTED

```

With no flags, the demo writes no archive. The two `Compile: OK` lines matter: the script stops if either example fails to compile, rather than treating a compiler rejection as the intended assertion failure.

To give a reviewer the two virtual runs without asking them to install IronPLC, generate the workshop pair on your machine:

```bash
uv run python examples/minimal_fat_demo.py --archive-dir demo-evidence
```

Choose a new directory. The script refuses to replace an existing path and prints the baseline and candidate run IDs only after reopening both saved results, matching them to the actual runs and checking their traces. If the demo stops early, a newly created directory may contain a partial run, not a verified pair. Copy the full directory with both run folders intact. The reviewer can use [the offline pair command](#review-two-saved-runs-offline) with those two IDs and no IronPLC or scenario files. Full archives can contain local artifact paths; use the counts-only summary for public sharing. This is a fictional virtual teaching example, not a real conveyor test.

### Python API

```python
from pathlib import Path
from plc_fat_gym import AcceptanceEngine

source = Path("scenarios/conveyor_sorting_001/reference.st").read_text(encoding="utf-8")

with AcceptanceEngine() as engine:
    report = engine.run_scenario("conveyor_sorting_001", source, program_id="reference")
    print(report.outcome, f"{report.passed_cases}/{report.total_cases}")

    quality = engine.evaluate_test_quality("conveyor_sorting_001")
    print(quality.detected_count, quality.valid_non_equivalent_count, quality.detection_rate)
```

### CLI

```bash
uv run plc-fat-gym --help
uv run plc-fat-gym scenarios
uv run plc-fat-gym show conveyor_sorting_001
uv run plc-fat-gym backends

uv run plc-fat-gym validate scenarios/conveyor_sorting_001/reference.st --scenario conveyor_sorting_001
uv run plc-fat-gym compile scenarios/conveyor_sorting_001/reference.st --scenario conveyor_sorting_001

# Defective candidate: 5/7 PASS, Result: REJECTED, non-zero exit
uv run plc-fat-gym run conveyor_sorting_001 \
  scenarios/conveyor_sorting_001/defective_examples/missing_sensor_fault_handler.st

# Reference: 7/7 PASS, Result: ACCEPTED, with optional HTML report
uv run plc-fat-gym run conveyor_sorting_001 \
  scenarios/conveyor_sorting_001/reference.st --html

uv run plc-fat-gym quality conveyor_sorting_001
uv run plc-fat-gym compare <run_id_a> <run_id_b>
uv run plc-fat-gym report <run_id> --format both
uv run plc-fat-gym mcp-serve
```

Each persisted run is stored under `artifacts/<run_id>/` with `result.json`, combined `trace.jsonl`, and per-case `traces/<test_case_id>.jsonl` files. `run` prints a structured acceptance report; `quality` prints the strict-denominator test-quality report and writes an immutable snapshot under `artifacts/quality/<scenario_id>/runs/<quality_run_id>/quality_report.json` (plus `quality_report.html` with `--html`), along with the compatibility `quality_report.{json,html}` view under `artifacts/quality/<scenario_id>/`. `quality` exits 0 when the quality gate passes, 1 when it fails, and 2 on invalid input/evidence errors.

`compare` shows both recorded case scopes and how many case results are shared. Matching full suites or matching subsets can have comparable **case scope**; it does not imply identical inputs, backend versions or provenance. If nothing is shared, the comparison is not comparable, rather than “no regressions.” With overlap, verdict changes refer only to the shared case results. Older selections remain unknown. In `compare --json`, read `comparison_scope` alongside `passed_delta`, which remains the difference between the raw pass totals. Exit 0 means the comparison was generated, not that a run passed.

### Review a suite before running a candidate

`uv run plc-fat-gym show conveyor_sorting_001 --coverage` lists which declared outputs appear in `expect:`, how often, and in which cases. The bundled conveyor suite checks `FaultAlarm` 114 times across 7 cases and expects both `false` and `true`. Use `--json` to find unasserted outputs, BOOL outputs expected in just one state, or stimulus-only cases when reviewing your own suite.

This is a **static inventory**: an initial value, an input change or time passing is not an assertion. A repeated expectation counts once per written check; one case is listed once per output. A one-state BOOL may be intentional. These counts do not measure code coverage or certify behavior. No virtual runtime is required; use `run` and `quality` to execute the program and assess defect detection.

### Publish acceptance cases to a CI test dashboard

Add `--junit` to a run, e.g. `uv run plc-fat-gym run conveyor_sorting_001 scenarios/conveyor_sorting_001/reference.st --junit`. Point your CI's JUnit importer at `artifacts/*/junit.xml` in a **fresh artifacts directory for each job**, and publish even if the run exits non-zero. Each assertion failure shows the scan, signal, expected and actual values. The XML is a summary; keep the original JSON and trace files as evidence. Raw JSON can include absolute local artifact paths. Before sharing it, review and redact a separate copy; keep the originals intact.

**Read the scope next to the outcome.** A virtual run limited through the MCP/API to one passing case can legitimately say `ACCEPTED` for that selection while the full scenario fails. New reports record the original scenario size, selected case IDs and full/subset scope. For example, “Selected subset only: 1/7; case results: 1” is not a full 7-case acceptance. Compilation can fail before any results exist. Older evidence without these fields is marked **scope unknown**, not reconstructed from today's scenario files.

`run` still returns 0 only for an accepted program. Unsupported and inconclusive cases appear as skipped with their original verdict. If the run was not accepted but has no case failure/error (for example, compilation failed before any cases ran), a synthetic `acceptance_gate` error keeps CI from displaying a false green. For an existing run, `uv run plc-fat-gym report <run_id> --format junit` verifies its saved evidence and exports the same XML without rerunning the program. Its exit code reports **export success**, not program acceptance. A failed re-export leaves an older XML untouched: only collect a historical XML if the re-export succeeded.

To inspect a saved run in a **read-only archive**, use the command for your install:

```bash
# From the source checkout
uv run plc-fat-gym --artifacts-dir "ARCHIVE" report RUN_ID --format summary-json
# From the wheel install folder above, without activating .venv
uv run --no-project --python .venv plc-fat-gym --artifacts-dir "ARCHIVE" report RUN_ID --format summary-json
```

`ARCHIVE` is the directory that contains the original `RUN_ID` folder. This command checks the saved trace files, prints one JSON object to stdout, and writes nothing. It does not need IronPLC or the original scenario. The summary omits original paths, diagnostics and trace values. Exit 0 means the summary was generated; read `recorded_outcome` and `case_scope` (including `unknown` on older records) separately. Failed reads or trace checks exit 2 and print no summary. `trace_cases_verified` counts checked case traces, not independently trusted or signed evidence.

**Copy the full original `RUN_ID/` directory** for strict review. You may move the archive root, but keep each run folder’s original name: reading, comparing or exporting a run fails if the folder name does not match the ID in `result.json`. Keep `result.json` and, when present, the aggregate `trace.jsonl` plus the recorded per-case files in `traces/`. If only the aggregate remains, `AcceptanceEngine.get_trace()` with a case ID can still replay available rows, but that does not mean the archive passes the strict summary or export checks.

### Review two saved runs offline

Put both original run directories under the same archive root. Compare the baseline (A) with the candidate (B) without rerunning either:

```bash
uv run --offline plc-fat-gym --artifacts-dir "ARCHIVE" compare BASELINE_ID CANDIDATE_ID --summary-json
```

For a wheel install, replace `uv run --offline plc-fat-gym` with `uv run --offline --no-project --python .venv plc-fat-gym`. No IronPLC or original scenario files are needed. The command checks each run's saved per-case and aggregate traces against its own record. It reports both recorded outcomes, scope, checked trace counts and the number of regressions/fixes among shared cases (`null` if there are none to pair). `passed_delta` is still the difference between raw pass totals. For example, if A passed two cases and B passed the one they share, the raw delta is −1 and the regression count is 0.

`recorded_setup_differences` lists any differing backend name/version, scan interval or seed; an empty list is not proof of identical environments. `same_recorded_program_fingerprint` compares the saved program fingerprints, not the correctness of either program. The summary excludes source, local paths, diagnostics, run IDs, case names and raw trace values. It writes no files. Exit 0 means a comparison was generated, not that either run passed or that the archives are authenticated. The saved scenario and program fingerprints must each be 64 hexadecimal digits. Missing or inconsistent evidence, invalid fingerprints, or differing scenario identity/content/schema exits 2 with no JSON. Use ordinary `compare --json` for detailed trace differences; it is not a substitute for the strict summary checks. The two JSON options cannot be combined.

### Docker (isolated, offline runtime)

```bash
docker compose build
docker compose run --rm plc-fat-gym scenarios
```

The runtime image installs the official Linux IronPLC v0.241.0 release, runs as a non-root user, and exposes no network service. The Compose profile uses `network_mode: none`, a read-only root filesystem, `no-new-privileges:true`, dropped capabilities, and a writable `artifacts` volume only.

## MCP Server

PLC-FAT-Gym exposes an official MCP Python SDK (v2, `mcp>=2.0,<3`; locked 2.3.0) server over stdio. The **13 tools** are:

| Group | Tools |
|---|---|
| Discovery | `list_scenarios`, `get_scenario`, `get_io_schema`, `list_backends` |
| Program checks | `validate_program`, `compile_program` |
| Execution and evidence | `run_scenario`, `run_suite`, `get_test_results`, `get_trace`, `compare_runs`, `export_report` |
| Test quality | `evaluate_test_quality` |

MCP tools accept managed scenario IDs, program source text, and run IDs only. They accept no `host`, `ip`, `port`, `url`, or `endpoint` parameters and never contact external PLCs. See [docs/mcp-tools.md](docs/mcp-tools.md) for complete schemas and error handling.

Example MCP client configuration (replace the absolute path with your checkout; forward slashes work on Windows):

```json
{
  "mcpServers": {
    "plc-fat-gym": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/to/plc-fat-gym",
        "run",
        "plc-fat-gym",
        "mcp-serve"
      ],
      "env": {
        "PLC_FAT_GYM_IRONPLC_DIR": "/absolute/path/to/plc-fat-gym/.tools/ironplc"
      }
    }
  }
}
```

## Implemented vs. Roadmap and Honest Limitations

### Implemented in V0.1.0

- Real IronPLC v0.241.0 backend: validation, compilation to `.iplc`, simulated-time execution, deterministic per-scan trace conversion, honest capability reporting.
- Scenario schema v1.0, strict duplicate-key rejection, Pydantic + JSON Schema validation, and 5 complete scenarios / 40 test cases / 26 defect samples.
- `AcceptanceEngine`, `AssertionEngine`, `RegressionEngine`, `TestQualityEngine`, deterministic virtual clock, sticky inputs, end-of-scan output sampling, typed comparisons, float tolerances, and sandboxed isolated runs.
- JSONL trace recorder/replay/diff with SHA-256 fingerprints; JSON and escaped standalone HTML evidence reports.
- Python API, Typer CLI (`version`, `scenarios`, `show`, `doctor`, `backends`, `validate`, `compile`, `run`, `quality`, `compare`, `report`, `mcp-serve`), and MCP stdio server with 13 tools.
- CI workflow (Ubuntu and Windows, Python 3.12 and 3.13) with real IronPLC installation (SHA-256 on Linux, SHA-512 on Windows), scenario/schema validation, core boundary static checks, coverage-gated tests, packaged-data wheel smoke checks, and the virtual scan-trace demo. CI configuration is verified locally only where stated; Docker/CI execution requires the hosted environment.

### Not implemented / Roadmap

| Item | Status in V0.1.0 | Plan |
|---|---|---|
| External interactive per-scan single-step IPC | **Not implemented**; `supports_interactive_step_ipc = false` | No fabricated support; revisit only with a verified IronPLC variable-access path |
| OpenPLC backend | Not shipped | V0.2+ roadmap: external process/container only, loopback/isolated, GPL boundary preserved |
| PLCSIM Advanced backend | Not shipped | V0.3 roadmap stub/design |
| CODESYS backend | Not shipped | V0.4 roadmap stub/design |
| Automated random mutation generation | Not included in the scored corpus | Candidate exploration only; scored defects remain human-reviewed and classified |
| Real PLC / fieldbus / hardware I/O | **Never planned** | Prohibited by the project's pure-virtual red lines |
| Functional-safety certification | **Not certified and never claimed** | Out of scope; use certified tools and qualified engineers for safety systems |

### Known V0.1 backend limits

- **No native per-scan external stimulus API:** IronPLC `ironplcmcp run` rejects `stimuli` in v0.241.0. PLC-FAT-Gym compiles a deterministic IEC 61131-3 harness around the candidate instead; inputs change at compiled scan boundaries, with no mid-run external feedback loop.
- **IronPLC runtime limits:** up to 1,000 trace samples, 64 tracked variables, 60,000 ms simulated time, and 5,000 ms server wall clock per `execute`. PLC-FAT-Gym's own hard limits are 1,000 scans, 60,000 ms simulated duration, 5 s wall-clock timeout (aligned with the IronPLC MCP cap), 8 MiB trace budget, and 256 KiB candidate source size. Limits fail closed; traces are never silently truncated.
- **Single PROGRAM per container:** IronPLC currently runs one `PROGRAM` instance per container. Stateful candidates using standard function blocks (for example `TON`, `CTU`) should use `PROGRAM Main`; `FUNCTION_BLOCK` candidates containing internal FB instances can hit IronPLC codegen `P9999`. Composite time literals such as `T#1s500ms` are rejected by the parser; use `T#1500ms`.
- **Trace type coverage:** IronPLC trace values cannot directly render structs, arrays, FB instances, or references; design scenario I/O around elementary types.

## Safety & Certification Boundary

> **PLC-FAT-Gym is a virtual commissioning research and training acceptance infrastructure for AI agents. It executes candidate IEC 61131-3 Structured Text programs only in isolated virtual software PLC backends and evaluates deterministic scenario assertions. It is NOT certified, assessed, or approved under IEC 61508, IEC 62061, ISO 13849, or any other functional safety standard. It must not be used to design, validate, approve, or release any safety-related control system or safety function. It is not a substitute for hardware-in-the-loop (HIL) testing, certified safety PLCs, factory acceptance testing (FAT), or site acceptance testing (SAT) on real industrial sites.**

Key boundaries (full normative text in [docs/safety-boundaries.md](docs/safety-boundaries.md)):

- **Pure virtual only:** no connection to production PLCs, fieldbuses, real actuators, serial/USB devices, or hardware programming/download paths. No `--host`, `--plc-ip`, `--url`, or scan/discovery functionality exists.
- **Untrusted AI code:** candidate ST programs are treated as untrusted input. Each run uses an isolated temporary session, safe filename/identifier validation, size and time limits, output/trace ceilings, and structured diagnostics. HTML reports escape untrusted content.
- **No safety approval:** `ACCEPTED` is software-behavior evidence for one pinned virtual backend, dialect, scenario version, and time line. It says nothing about real machinery, other compilers/dialects, HIL, SIL/PL claims, or site safety.

## Documentation

| Document | Purpose |
|---|---|
| [docs/research.md](docs/research.md) | Dated ecosystem research, competitor/literature comparison, license compatibility analysis, and evidence index |
| [docs/architecture.md](docs/architecture.md) | As-built V0.1.0 architecture: module map, layer contracts, limits, and packaging |
| [docs/backend-adapter.md](docs/backend-adapter.md) | Real IronPLC v0.241.0 backend verification, capability probes, harness design, and adapter API |
| [docs/scenario-format.md](docs/scenario-format.md) | Scenario schema v1.0, YAML layout, assertion/test semantics, and defect-category rules |
| [docs/mcp-tools.md](docs/mcp-tools.md) | All 13 MCP tools, inputs, outputs, error handling, limits, and client setup |
| [docs/safety-boundaries.md](docs/safety-boundaries.md) | Normative pure-virtual red lines, untrusted-code isolation, and certification disclaimers |

### Related checks outside the PLC

PLC-FAT-Gym checks a program's behavior scan by scan. If your change is in a different file, use a separate tool:

- [STEP-Diff](https://github.com/jokerjokerx/stepdiff) compares two STEP assemblies to locate changed parts and surface deviations.
- [CNC-Gate](https://github.com/jokerjokerx/cnc-gate) checks a G-code file against a machine profile and reports diagnostics by line, without running a machine.

## Contributing, Security, and License

Contributions of new industrial scenarios, human-reviewed defect samples, adapters, and documentation are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request, follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and report security issues privately as described in [SECURITY.md](SECURITY.md).

The change history is in [CHANGELOG.md](CHANGELOG.md). PLC-FAT-Gym is released under the [MIT License](LICENSE); third-party dependency attributions are documented in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). For cross-tool evidence indexing (without merging tools or issuing a unified green light), see [docs/shared-evidence-index.md](docs/shared-evidence-index.md).
