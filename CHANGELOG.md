# Changelog

All notable changes to PLC-FAT-Gym are documented in this file.

The format follows Keep a Changelog principles, and versions use semantic versioning.

## [0.1.0] - 2026-12-16

First public V0.1.0 release of the virtual-only IEC 61131-3 factory-acceptance test bench. All acceptance, test-quality, demo, and backend claims below are implemented against the real **IronPLC v0.241.0** toolchain; roadmap items are listed under "Not included".

### Added

#### Real virtual PLC backend

- `IronPLCBackend` driving the real `ironplcc`, `ironplcvm`, `ironplcmcp`, and `ironplcvmd` v0.241.0 toolchain through the `ironplcmcp` stdio JSON-RPC server.
- Real ST validation, compilation to `.iplc` bytecode containers, deterministic simulated-time execution, and per-scan trace conversion with typed I/O restoration.
- Compiled IEC 61131-3 deterministic per-scan stimulus harness because `ironplcmcp run` exposes no external per-scan input injection API in v0.241.0; source diagnostics are mapped back to original candidate line numbers.
- Honest capability descriptor and discovery via `PLC_FAT_GYM_IRONPLC_DIR`, project `.tools/ironplc`, and `PATH`; external interactive single-step IPC is explicitly unsupported (`supports_interactive_step_ipc = false`).

#### Open YAML scenario corpus (`schema_version: "1.0"`)

- Strict scenario directory format: `scenario.yaml`, `tests.yaml`, optional `reference.st`, and `defective_examples/manifest.yaml`.
- Pydantic v2 validation with unknown-field rejection, duplicate YAML-key rejection, safe filename/identifier/device-name checks, and JSON Schema export/validation (`schemas/scenario.schema.json`, `schemas/tests.schema.json`, `schemas/defects_manifest.schema.json`).
- **5** simulation-only industrial scenarios, **40** independent acceptance test cases, and **26** human-reviewed defect samples:
  - `motor_start_stop_001` — Motor Start-Stop with Latch and E-Stop: 8 cases, 5 defect samples.
  - `auto_counter_004` — Sensor Pulse Auto-Counter with Batch-Full Control: 9 cases, 5 defect samples.
  - `traffic_light_003` — Intersection Traffic Light State Machine: 8 cases, 5 defect samples.
  - `multi_conveyor_005` — Multi-Stage Conveyor Sequential Start/Stop: 8 cases, 5 defect samples.
  - `conveyor_sorting_001` — Automated Conveyor Sorting Line Control: 7 cases, 6 defect samples.
- Defect corpus composition: **23** valid non-equivalent defects, **2** compile-error samples, and **1** equivalent mutant; all manually reviewed and classified for strict-denominator quality evaluation.

#### Acceptance, verification, and evidence

- `AcceptanceEngine` core facade with isolated per-run temp sessions, safe source staging, deterministic virtual clock, sticky input timeline, end-of-scan output sampling, strict typed comparison, float/TIME tolerances, and hard execution limits.
- Five-state test verdicts (`PASS`, `FAIL`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE`) and five-state scenario outcomes (`ACCEPTED`, `REJECTED`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE`). Compile failure is reported as `REJECTED` with `compile_failed`; compile success never implies acceptance. No LLM participates in decisions.
- `AssertionEngine`, `RegressionEngine` (run-to-run outcome, per-case flips, and first trace divergence), and `TestQualityEngine` with strict `Detection Rate = Detected / Valid_Non_Equivalent` denominator separation for compile errors, equivalent mutants, and inconclusive samples.
- Deterministic JSONL trace recorder with byte budget, trace replay and diff utilities, SHA-256 fingerprints of scenario/program/trace evidence, persisted `result.json`, per-case `traces/<test_case_id>.jsonl`, combined `trace.jsonl`, and escaped standalone HTML acceptance/test-quality reports.

#### Interfaces

- Python public API exported from `plc_fat_gym`: `AcceptanceEngine`, `AssertionEngine`, `RegressionEngine`, `TestQualityEngine`, backend registry, verdict/outcome models, and errors.
- Typer CLI entry point `plc-fat-gym`:
  `scenarios`, `show`, `backends`, `validate`, `compile`, `run`, `quality`, `compare`, `report`, `mcp-serve`.
- Official MCP Python SDK stdio server exposing **13** tools: `list_scenarios`, `get_scenario`, `get_io_schema`, `list_backends`, `validate_program`, `compile_program`, `run_scenario`, `run_suite`, `get_test_results`, `get_trace`, `compare_runs`, `export_report`, `evaluate_test_quality`. Tool inputs are limited to managed scenario IDs, candidate sources, and run IDs; no `host`/`ip`/`port`/`url`/`endpoint` parameters exist.
- Closed-loop demo `examples/minimal_fat_demo.py`: `conveyor_sorting_001` defective `missing_sensor_fault_handler.st` evaluates to 6/7 `REJECTED`, and `reference.st` evaluates to 7/7 `ACCEPTED`, verified on real IronPLC v0.241.0.
- End-to-end tests covering core, verification, real IronPLC backend integration, CLI/MCP/report layers.

#### Security, documentation, and open-source governance

- Normative [docs/safety-boundaries.md](docs/safety-boundaries.md) defining pure-virtual red lines, untrusted AI program isolation, and certification disclaimers; corrected one wording typo on line 97 (`不向宿主机外发送数据`).
- Bilingual README ([README.md](README.md), [README.zh-CN.md](README.zh-CN.md)) with verified corpus counts, honest implemented-vs-roadmap sections, three interfaces, CLI/MCP usage, and real demo output.
- [LICENSE](LICENSE) (MIT, 2026 PLC-FAT-Gym Contributors) with third-party dependency notices; [SECURITY.md](SECURITY.md); [CONTRIBUTING.md](CONTRIBUTING.md); `.gitignore`.
- `Dockerfile` based on `python:3.12-slim` with pinned IronPLC v0.241.0 Linux musl release, checksum verification, `uv sync --frozen --no-dev`, and non-root runtime; isolated `docker-compose.yml` with `read_only`, `no-new-privileges:true`, dropped capabilities, `network_mode: none`, and only an `artifacts` volume.
- GitHub Actions CI workflow `.github/workflows/ci.yml` for Ubuntu and Windows with Python 3.12 + `uv`: installs the matching IronPLC v0.241.0 release, validates all scenarios and JSON Schemas, checks core boundaries (no MCP SDK import in core layers and no real PLC/network-scanning dependencies), runs `pytest --cov=plc_fat_gym --cov-report=term-missing --cov-fail-under=80`, and runs the closed-loop demo.
- Repository ignores `.venv/`, caches, coverage output, `artifacts/`, local `.tools/` toolchains, and `.iplc` build artifacts.

### Not included in V0.1.0

- External interactive per-scan step IPC for IronPLC — explicitly unsupported, not simulated.
- OpenPLC backend (V0.2+ roadmap, external isolated process/container only; GPL code is not included in this MIT repository).
- PLCSIM Advanced backend (V0.3 roadmap) and CODESYS backend (V0.4 roadmap) — not shipped.
- Automated random mutation generation for the scored defect corpus; only human-reviewed classified samples enter the detection-rate denominator.
- Any real PLC connection, real fieldbus/hardware I/O, firmware download, or actuator write capability — permanently prohibited by the virtual-only boundary.
- Functional-safety certification or assessment under IEC 61508, IEC 62061, ISO 13849, or any other standard; PLC-FAT-Gym is not a substitute for HIL, certified safety PLCs, or real on-site FAT/SAT.
- A hosted multi-user service or authenticated network transport; the MCP server is local stdio only.

### Known backend and execution limits

- IronPLC v0.241.0 MCP run limits: 1,000 trace samples, 64 tracked variables, 60,000 ms simulated time, and 5,000 ms wall clock per execute.
- PLC-FAT-Gym hard limits: 1,000 scans, 60,000 ms simulated duration, 15 s wall-clock timeout, 8 MiB trace budget, and 256 KiB candidate source size.
- IronPLC supports one `PROGRAM` instance per container; stateful candidates with standard FB instances should use `PROGRAM Main`; some FB candidate patterns trigger upstream codegen `P9999`.
- Complex composite TIME literals such as `T#1s500ms` are rejected by IronPLC v0.241.0; use `T#1500ms`.
- Trace values for structs, arrays, FB instances, and references are not directly rendered by IronPLC; scenarios use elementary I/O types.
