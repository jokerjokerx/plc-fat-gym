# Changelog

All notable changes to PLC-FAT-Gym are documented in this file.

The format follows Keep a Changelog principles, and versions use semantic versioning.

## [Unreleased]

## [0.1.1] - 2026-12-21

First versioned distribution since the untagged 0.1.0 source baseline. The wheel contains the virtual scenarios and reporting tools, not the external IronPLC compiler. No physical PLC or machinery is involved.

快速体验：下载 wheel 后可直接列出 5 个虚拟场景；传送带演示和锁定的依赖清单在源代码包中。

### Added

- Review two saved virtual runs without IronPLC or scenario files using `compare BASELINE_ID CANDIDATE_ID --summary-json`. It strictly checks both trace bundles and reports recorded outcomes, case scope, shared verdict-transition counts and recorded setup differences without exposing raw traces or writing files. Existing comparison outputs and exit codes are unchanged.
- Send virtual acceptance cases to a CI test dashboard with `plc-fat-gym run … --junit` or re-export a saved run with `plc-fat-gym report RUN_ID --format junit`. The original verdicts and exit codes stay unchanged. A run rejected before any case executes still reports a gate error, not a green empty suite. The default report remains HTML + JSON. ([#6](https://github.com/jokerjokerx/plc-fat-gym/pull/6))
- Inspect gaps in a scenario before running it: `plc-fat-gym show SCENARIO --coverage` (add `--json` for tooling) lists which outputs have explicit assertions, which BOOLs are checked in only one state, and which cases have none. This reads the written expectations; it does not measure executed code, prove defect detection, or contact a PLC. Plain `show` is unchanged. ([#7](https://github.com/jokerjokerx/plc-fat-gym/pull/7))
- Check an installation with `plc-fat-gym doctor` (or `doctor --json` for CI). It validates the scenario directory and probes the local compiler for the tested IronPLC version, 0.241.0. A passing check does not run a scenario or connect to hardware. ([#9](https://github.com/jokerjokerx/plc-fat-gym/pull/9))
- Review what was **selected**, not just what passed: new JSON, HTML and JUnit reports distinguish a full scenario from a selected subset and show the number of case results. An `ACCEPTED` subset is not whole-scenario acceptance. Older reports still load with scope **unknown**; their original verdicts are not recalculated. ([#13](https://github.com/jokerjokerx/plc-fat-gym/pull/13))
- Read an archived virtual run with `report RUN_ID --format summary-json` without creating or replacing files. The stdout summary preserves recorded scope and verdict, checks saved traces, and omits local paths and raw diagnostics.
- Compare archived runs with explicit case scopes and shared result counts. Disjoint runs are marked not comparable; existing verdicts, comparison fields and the exit contract are preserved.

### Documentation

- Open the fictional conveyor evidence directly from either README without installing PLC-FAT-Gym: seven paired case verdicts and the first differing scan from the verified virtual demo archives.
- Use the [archive review recipes](README.md#publish-acceptance-cases-to-a-ci-test-dashboard) for a source checkout or an unactivated wheel. The [virtual counter comparison](docs/virtual-counter-evidence.md) now records the normal, boundary and full-suite results and virtual workload for the same five known samples.
- Follow the wheel-install quick start in English or Chinese with an explicit virtual environment on Linux or Windows; no shell activation is required. ([#12](https://github.com/jokerjokerx/plc-fat-gym/pull/12))
- The README distinguishes offline PLC evidence from separate CAD and G-code checks; the three projects are not an integrated hardware-validation pipeline. ([#10](https://github.com/jokerjokerx/plc-fat-gym/pull/10))

### Security

- Isolate the IronPLC MCP child environment: pass only an allowlist (plus session-pinned `TEMP`/`TMP`/`TMPDIR`) instead of inheriting the full host environment, so API keys/proxies/SSH variables do not reach the toolchain process.
- Bound MCP stdio transport memory: 8 MiB stdout line limit, 8-item response queue, watchdog-style process-tree cleanup (POSIX process group / Windows `taskkill /T`), and pipe closure in `kill()`.
- Redact Windows and POSIX absolute paths from MCP error text while preserving URLs; keep the intentional managed-artifact-path contract documented in `docs/mcp-tools.md`.
- Cap retained compile containers at 8 and name `.iplc` artifacts with a short content hash; reject YAML documents over 1 MiB or with more than 100 alias events; reject required scenario files/manifests that resolve outside the scenario directory.
- Reject oversized ST source files from file metadata before CLI reads them into memory.

### Fixed

- The virtual conveyor workshop demo now distinguishes compilation failure from the intended assertion failure using the production acceptance engine. It keeps its no-archive default and can optionally save a fresh baseline/candidate pair for strict offline review; existing archive paths are refused.
- Refuse to read, compare, or re-export a saved run when its directory name differs from the recorded run ID. Misfiled results can no longer produce a successful HTML, JSON or JUnit export using a different directory’s traces. Existing exports are left intact.

- Saved traces no longer compare as identical when scan numbers or virtual timestamps differ despite identical I/O. A truncated trace now reports the first missing sample's actual scan rather than its row number. ([#5](https://github.com/jokerjokerx/plc-fat-gym/pull/5))
- `run_suite` no longer doubles the `suite_` prefix in persisted suite artifact directories.
- Align wall-clock timeout documentation/example with the 5.0 s implementation limit.

### Verification

- At [#7](https://github.com/jokerjokerx/plc-fat-gym/pull/7), the Linux / Python 3.12 suite passed 221 tests with IronPLC 0.241.0 (83.93% Python line coverage). In the virtual conveyor demo, an independent JUnit reader saw 7 cases and 2 failures for the faulty program; the reference passed 7/7 ([#6](https://github.com/jokerjokerx/plc-fat-gym/pull/6)). These are software-only checks, not evidence of hardware performance or certification.
- Windows and Ubuntu CI now launch the installed wheel's own CLI outside the checkout, verify packaged scenarios, and check that static assertion coverage works without IronPLC. ([#11](https://github.com/jokerjokerx/plc-fat-gym/pull/11))
- At [#13](https://github.com/jokerjokerx/plc-fat-gym/pull/13), Ubuntu / Python 3.12 passed 246 tests with IronPLC 0.241.0 (84.25% Python line coverage). The same faulty conveyor program passed the one selected virtual case (1/1) but failed the full scenario (5/7 passed); the reporting change did not change that verdict or test a real machine.

## 0.1.0 source baseline (untagged)

The notes below describe the earlier 0.1.0 source tree of the virtual-only IEC 61131-3 factory-acceptance test bench, not a tagged GitHub Release. All acceptance, test-quality, demo, and backend claims below are implemented against the real **IronPLC v0.241.0** toolchain; roadmap items are listed under "Not included".

### Added

#### Real virtual PLC backend

- `IronPLCBackend` driving the real `ironplcc`, `ironplcvm`, `ironplcmcp`, and `ironplcvmd` v0.241.0 toolchain through the `ironplcmcp` stdio JSON-RPC server.
- Real ST validation, compilation to `.iplc` bytecode containers, deterministic simulated-time execution, and per-scan trace conversion with typed I/O restoration.
- Compiled IEC 61131-3 deterministic per-scan stimulus harness because `ironplcmcp run` exposes no external per-scan input injection API in v0.241.0; source diagnostics are mapped back to original candidate line numbers.
- Honest capability descriptor and discovery via `PLC_FAT_GYM_IRONPLC_DIR`, project `.tools/ironplc`, and `PATH`; external interactive single-step IPC is explicitly unsupported (`supports_interactive_step_ipc = false`).

#### Open YAML scenario corpus (`schema_version: "1.0"`)

- Strict scenario directory format: `scenario.yaml`, `tests.yaml`, optional `reference.st`, and `defective_examples/manifest.yaml`.
- Pydantic v2 validation with unknown-field rejection, duplicate YAML-key rejection, safe filename/identifier/device-name checks, `environment.supported_scan_intervals` (declared allowed scan periods; unlisted requests rejected), and JSON Schema export/validation (`schemas/scenario.schema.json`, `schemas/tests.schema.json`, `schemas/defects_manifest.schema.json`).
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
- `AssertionEngine`, `RegressionEngine` (run-to-run outcome, per-case flips, and first trace divergence), and `TestQualityEngine` with strict `Detection Rate = Detected / Valid_Non_Equivalent` denominator separation for compile errors, equivalent mutants, and inconclusive samples. Test-quality classification is observation-first (compile failure or rejection outranks the manifest declaration) and per-sample items report `observed_case_ids` and `declaration_matches_observation`.
- Deterministic JSONL trace recorder with byte budget, trace replay and diff utilities, SHA-256 fingerprints of scenario/program/trace evidence, persisted `result.json`, per-case `traces/<test_case_id>.jsonl`, combined `trace.jsonl`, and escaped standalone HTML acceptance/test-quality reports.

#### Interfaces

- Python public API exported from `plc_fat_gym`: `AcceptanceEngine`, `AssertionEngine`, `RegressionEngine`, `TestQualityEngine`, backend registry, verdict/outcome models, and errors.
- Typer CLI entry point `plc-fat-gym`:
  `version`, `scenarios`, `show`, `backends`, `validate`, `compile`, `run`, `quality`, `compare`, `report`, `mcp-serve`.
- Official MCP Python SDK stdio server exposing **13** tools: `list_scenarios`, `get_scenario`, `get_io_schema`, `list_backends`, `validate_program`, `compile_program`, `run_scenario`, `run_suite`, `get_test_results`, `get_trace`, `compare_runs`, `export_report`, `evaluate_test_quality`. Tool inputs are limited to managed scenario IDs, candidate sources, and run IDs; no `host`/`ip`/`port`/`url`/`endpoint` parameters exist.
- Virtual scan-trace demo `examples/minimal_fat_demo.py`: `conveyor_sorting_001` defective `missing_sensor_fault_handler.st` evaluates to 5/7 `REJECTED` (both `tc05_sensor_fault_alarm` and `tc06_fault_recovery` catch the scan-5 sensor fault), and `reference.st` evaluates to 7/7 `ACCEPTED`, verified on real IronPLC v0.241.0.
- End-to-end tests covering core, verification, real IronPLC backend integration, CLI/MCP/report layers.

#### Security, documentation, and open-source governance

- Normative [docs/safety-boundaries.md](docs/safety-boundaries.md) defining pure-virtual red lines, untrusted AI program isolation, current resource limits, and certification disclaimers.
- Bilingual README ([README.md](README.md), [README.zh-CN.md](README.zh-CN.md)) with verified corpus counts, honest implemented-vs-roadmap sections, three interfaces, CLI/MCP usage, and real demo output.
- [LICENSE](LICENSE) (MIT, 2026 PLC-FAT-Gym Contributors) with third-party dependency notices; [SECURITY.md](SECURITY.md); [CONTRIBUTING.md](CONTRIBUTING.md); `.gitignore`.
- `Dockerfile` based on `python:3.12-slim` with pinned IronPLC v0.241.0 Linux musl release, checksum verification, `uv sync --frozen --no-dev`, and non-root runtime; isolated `docker-compose.yml` with `read_only`, `no-new-privileges:true`, dropped capabilities, `network_mode: none`, and only an `artifacts` volume.
- GitHub Actions CI workflow `.github/workflows/ci.yml` for Ubuntu and Windows with Python 3.12 and 3.13 + `uv`: installs the matching IronPLC v0.241.0 release (SHA-256 on Linux, SHA-512 on Windows), validates all scenarios and JSON Schemas, checks core boundaries (no MCP SDK import in core layers and no real PLC/network-scanning dependencies), builds the wheel and smoke-checks packaged data outside the checkout, runs `pytest --cov=plc_fat_gym --cov-report=term-missing --cov-fail-under=80`, and runs the virtual scan-trace demo.
- Repository ignores `.venv/`, caches, coverage output, `artifacts/`, local `.tools/` toolchains, and `.iplc` build artifacts.

### Fixed (pre-release hardening, 2026-12-17)

- Packaging: the wheel now force-includes `scenarios/`, `schemas/`, and `docs/` under `plc_fat_gym/_data/`; `ScenarioLoader` falls back to that packaged data, so an installed wheel outside the source checkout still lists 5 scenarios / 40 test cases / 26 defects. `docs/architecture.md` is rewritten as the V0.1.0 as-built architecture and superseded design-baseline claims were removed from the baseline docs.
- Dependency declaration: the runtime requirement is `mcp>=2.0,<3` (the server uses the v2 `MCPServer` API), matching `uv.lock` (2.3.0).
- Supply chain: Windows CI (PowerShell `Get-FileHash -Algorithm SHA512`) and the README now verify the SHA-512 digest found in the release's `.sha256` file for the Windows IronPLC installer; Linux/Docker continue to verify the tarball SHA-256.
- Docker: the image creates `/app/artifacts` owned by the non-root runtime user so the Compose named volume is writable, and defines a health check (`plc-fat-gym scenarios`).
- Safety declarations: package docstring/PyPI description, CLI help/version, MCP tool descriptions, HTML footer, and both READMEs state the virtual-only / not-functional-safety boundary; safety documentation now lists current limits and residual risks (same-user child process, no cgroup/RLIMIT memory cap, tag-pinned Actions).
- CI: triggers on `master` and `main`, runs Python 3.12 and 3.13, builds the wheel and checks packaged data from outside the checkout, and records the tag-pinned Actions reproducibility risk (not yet externally executed in GitHub Actions; no standalone lint job is configured yet).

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
- PLC-FAT-Gym hard limits: 1,000 scans, 60,000 ms simulated duration, 5 s wall-clock timeout, 8 MiB trace budget, and 256 KiB candidate source size.
- IronPLC supports one `PROGRAM` instance per container; stateful candidates with standard FB instances should use `PROGRAM Main`; some FB candidate patterns trigger upstream codegen `P9999`.
- Complex composite TIME literals such as `T#1s500ms` are rejected by IronPLC v0.241.0; use `T#1500ms`.
- Trace values for structs, arrays, FB instances, and references are not directly rendered by IronPLC; scenarios use elementary I/O types.
