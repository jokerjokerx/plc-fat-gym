# PLC-FAT-Gym Architecture (V0.1.0, as-built)

> **Status:** as-built architecture of this source tree, with package metadata version
> `0.1.0`. The version identifies a source baseline, not a published release.
> It supersedes the earlier design baseline; where an older baseline, a design
> note, or an inline comment disagrees with this file, this file and the runtime behaviour
> win. **Virtual-only. Not a functional-safety certification tool.** See
> [safety-boundaries.md](safety-boundaries.md) for the normative boundary.

## 1. Purpose and scope

PLC-FAT-Gym is a headless, deterministic factory-acceptance test bench for IEC 61131-3
Structured Text programs. It takes a candidate ST program, an open YAML industrial
scenario (I/O contract, acceptance tests, and optional human-reviewed defect samples),
and a virtual PLC backend. It compiles and executes the candidate on the real IronPLC
v0.241.0 toolchain, evaluates deterministic assertions on per-scan trace data, and
produces structured evidence (JSON, JSONL traces, optional standalone HTML).

Non-goals: generating PLC programs, connecting to real PLCs or fieldbuses, hardware I/O,
firmware download, actuator writes, functional-safety certification, and multi-tenant
network service operation.

## 2. Layers and module map

```
src/plc_fat_gym/
├── __init__.py              public Python API exports, version, package disclaimer
├── cli.py                   Typer CLI `plc-fat-gym`
├── backends/
│   ├── base.py              BackendAdapter contract and backend-neutral models
│   ├── capabilities.py      BackendCapabilities descriptor
│   ├── ironplc.py           real IronPLC v0.241.0 adapter (MCP stdio client)
│   └── __init__.py          allowlisted backend registry
├── core/
│   ├── engine.py            AcceptanceEngine: run, suite, quality orchestration
│   ├── session.py           isolated run session, ExecutionLimits, sandbox paths
│   ├── clock.py             deterministic VirtualClock
│   └── io_mapping.py        sticky inputs, end-of-scan sampling, IEC type coercion
├── scenarios/
│   ├── schema.py            Pydantic v2 models (scenario/tests/defects, schema 1.0)
│   ├── loader.py            safe discovery/loading (repo checkout or package data)
│   └── validator.py         semantic validation and JSON Schema export
├── verification/
│   ├── assertions.py        Verdict, AcceptanceOutcome, assertion aggregation
│   ├── regression.py        run-to-run outcome/trace regression comparison
│   └── test_quality.py      defect-sample evaluation and strict detection rate
├── trace/
│   ├── recorder.py          JSONL trace writer with byte budget and SHA-256
│   ├── replay.py            trace loading/verification
│   └── diff.py              first-divergence trace diff
├── reports/
│   ├── json_report.py       result/report JSON models and serialization
│   └── html_report.py       escaped, self-contained HTML renderer
└── mcp_server/
    ├── server.py            MCP stdio server, tool schemas/descriptions
    ├── tools.py             service layer behind the MCP tools
    └── __main__.py          python -m plc_fat_gym.mcp_server entry point
```

Repository-level data and support directories:

```
scenarios/   5 built-in industrial scenarios (scenario.yaml, tests.yaml, reference.st,
             defective_examples/manifest.yaml and defect sources)
schemas/     3 exported JSON Schema files for the YAML formats
docs/        architecture, scenario format, MCP tools, backend adapter, safety, research
examples/    minimal virtual scan-trace demo
tests/       unit, integration, and end-to-end suites
```

**Packaging:** the wheel is built from `src/plc_fat_gym` plus force-included data at
`plc_fat_gym/_data/scenarios`, `plc_fat_gym/_data/schemas`, and `plc_fat_gym/_data/docs`
(see `pyproject.toml`). A source checkout uses the repository directories directly; an
installed wheel resolves bundled scenarios and schemas from the `_data` package data
(through the scenario loader/validator's package-resource lookup). The bundled corpus is
therefore available to `plc-fat-gym` commands and the Python API outside the checkout.

### Layer responsibilities

1. **Access layer** — `cli.py`, `mcp_server/`, the exported Python API in `__init__.py`,
   and `examples/`. Access code parses user input, calls `AcceptanceEngine` or the MCP
   tool service, and formats structured results. The MCP Python SDK is imported only
   inside `mcp_server`; CLI and core code never import it.
2. **Acceptance and verification core** — `core/`, `scenarios/`, `verification/`,
   `trace/`, and `reports/`. It owns the scenario models, deterministic execution,
   trace/evidence handling, verdict semantics, and report generation. It depends on the
   backend only through `BackendAdapter` and the backend-neutral models in
   `backends/base.py`.
3. **Backend adapter layer** — `backends/base.py` defines the contract; `ironplc.py`
   is the single allowlisted implementation. It isolates IronPLC command-line and MCP
   stdio details, path staging, and capability probing.
4. **Virtual runtime** — the external IronPLC v0.241.0 toolchain (`ironplcc`,
   `ironplcvm`, `ironplcmcp`, `ironplcvmd`). It is downloaded/installed separately, pinned
   by version and verified by checksum in deployment documentation and CI. Future
   backends remain roadmap items and are not shipped.

## 3. Scenario data model (`schema_version: "1.0"`)

A scenario directory contains `scenario.yaml` (required), `tests.yaml` (required),
`:file:`reference.st` (optional), and `defective_examples/manifest.yaml` (optional).
All YAML mappings reject unknown and duplicate keys; Pydantic models set
`extra="forbid"`. See [scenario-format.md](scenario-format.md) for field-level detail.

- **`ScenarioSpec`** — `schema_version: Literal["1.0"] = "1.0"`, `id` matching
  `^[a-z0-9][a-z0-9_-]{1,63}$`, `name`/`name_en`, `description`/`description_en`,
  `category`, `difficulty` (`beginner` default, `intermediate`, `advanced`),
  `environment`, `inputs`, `outputs`, `requirements`.
- **I/O types** — 18 supported IEC names: `BOOL`, `SINT`, `INT`, `DINT`, `LINT`,
  `USINT`, `UINT`, `UDINT`, `ULINT`, `REAL`, `LREAL`, `BYTE`, `WORD`, `DWORD`, `LWORD`,
  `TIME`, `STRING`, `WSTRING` (case-insensitive input, stored uppercase).
- **`EnvironmentSpec`** — `simulation_only` must be `true`; `scan_interval_ms` default
  `10` (1..10000); `duration_ms` default `1000` (1..60000); `max_scans` optional (1..1000);
  `dialect` default `iec61131-3-ed2`; `supported_scan_intervals: list[int] | None = None`.
  `None` keeps the general 1..10000 range; a non-empty list declares the exact scan
  intervals the scenario's timing assertions support (the traffic-light, multi-conveyor,
  and conveyor-sorting scenarios declare `[10]`). `run`/`quality` reject an explicit
  `--scan-interval-ms` outside the declared list with a clear error and non-zero exit
  rather than silently producing a misleading `REJECTED`.
- **Effective max scans** — `max_scans` if set, otherwise
  `min(1000, max(1, duration_ms // scan_interval_ms))`.
- **`ScenarioTestSuite` / `TestCaseSpec`** — `test_cases` (at least one, unique IDs);
  each case has `category` (`normal` default, `fault`, `boundary`, `recovery`,
  `initialization`), optional `scan_interval_ms`, optional `total_scans`, and `steps`
  (at least one). `TestStepSpec` has `scan >= 0`, `set` (inputs), `expect` (outputs),
  optional `tolerance`.
- **`DefectsManifest` / `DefectSampleSpec`** — reviewed defect samples with safe
  single-level `file` names, `id`, descriptions, `category`
  (`valid_non_equivalent` default, `compile_error`, `equivalent_mutant`,
  `inconclusive`), `defect_type`, target requirements, and `reviewed_by`.
- **Validation** — `ScenarioValidator` checks Pydantic parsing, cross-field semantics
  (I/O references, strictly increasing scans, scan bounds, requirement references, file
  containment/existence, unique IDs) and exports the three JSON Schema files under
  `schemas/`. Exported schemas and runtime models are kept in sync.

Bundled corpus: 5 scenarios, 40 acceptance test cases, 26 reviewed defect samples
(23 valid non-equivalent, 2 compile-error, 1 equivalent mutant), all
`simulation_only: true`.

## 4. Execution and evidence flow

1. `AcceptanceEngine` is constructed with optional scenario/artifact directories and
   exposes context-manager cleanup. It loads scenarios through the loader and resolves
   the requested backend through the allowlist.
2. A run creates an isolated temporary session directory and stages a bounded copy of
   the candidate source. Logical IDs and filenames are validated before any filesystem
   or backend use.
3. The backend adapter validates/compiles the candidate to its runtime artifact. A
   compile failure produces `REJECTED` with `termination_reason="compile_failed"`;
   compilation is never equated with functional acceptance.
4. For each test case the engine calls `backend.reset()`, maps the scenario I/O and the
   sticky input timeline into an `ExecutionRequest`, and asks the adapter to execute
   exactly the requested scans. Inputs persist until changed; trace rows record the
   inputs applied and outputs sampled at end of scan on the deterministic virtual clock.
5. The trace is converted to typed rows and checked against assertions. Missing trace
   rows, truncated traces, compile/runtime errors, and unsupported capabilities are
   surfaced through the verdict/outcome models, never silently treated as `PASS`.
6. Evidence is persisted under the artifact directory for the run (default
   `artifacts/<run_id>/`): `result.json`, a combined `trace.jsonl`, per-case
   `traces/<test_case_id>.jsonl`, and optional `report.json`/`report.html`; SHA-256
   fingerprints identify scenario, candidate program, and traces. Quality runs write an
   immutable `quality_report.json` (and optional `.html`) snapshot under
   `artifacts/quality/<scenario_id>/runs/<quality_run_id>/`, then a compatible "latest"
   view under `artifacts/quality/<scenario_id>/`. The `quality` CLI exits 0 only when
   the reference is accepted and all strict-denominator gates pass, 1 when the quality
   gate fails, and 2 for invalid input/evidence errors. HTML reports are escaped and
   self-contained; they reference no scripts or external resources.
7. Temporary session files and backend child processes are cleaned up on success,
   failure, timeout, and cancellation.

**Replay is not strict archive review.** For case replay, the SDK and MCP can use the aggregate trace when the per-case file is unavailable. Strict summary and report export instead check the saved evidence together, so keep the original run directory and both recorded trace forms. No live backend or current scenario is needed to review a saved archive.

### Adapter contract

`BackendAdapter` (`backends/base.py`) has seven abstract methods:

```python
capabilities() -> BackendCapabilities
validate(source_code: str, inputs=None, outputs=None) -> ValidationResult
compile(source_code: str, program_id: str = "candidate", inputs=None, outputs=None) -> CompiledProgram
reset() -> None
execute(compiled: CompiledProgram, request: ExecutionRequest) -> BackendExecutionResult
read_trace(start_scan: int = 0, end_scan: int | None = None) -> list[ScanTraceRow]
close() -> None
```

Companion models: `ValidationResult`, `CompiledProgram`, `ExecutionRequest`
(`scan_interval_ms`, `total_scans`, inputs/outputs, `stimulus`, `seed`,
`timeout_seconds`), `BackendExecutionResult` (status `OK`/`COMPILE_ERROR`/
`RUNTIME_ERROR`/`TIMEOUT`/`UNSUPPORTED`, `completed_scans`, trace, diagnostics),
`ScanTraceRow`, and `Diagnostic`. Adapters report capabilities honestly and fail closed.

### IronPLC v0.241.0 adapter

The adapter locates the binaries via `PLC_FAT_GYM_IRONPLC_DIR`, then `.tools/ironplc`,
then `PATH`, and talks to `ironplcmcp` over stdio JSON-RPC. Because v0.241.0 has no
external per-scan input-injection API, the adapter compiles a deterministic IEC 61131-3
stimulus harness around the candidate and executes that with the real VM, then maps
trace values back to original candidate line numbers. External interactive single-step
IPC is reported unsupported (`supports_interactive_step_ipc = false`). See
[backend-adapter.md](backend-adapter.md) for probes and observed evidence.

### Limits

| Control | Value |
|---|---|
| IronPLC MCP execute limits | 1,000 trace samples, 64 tracked variables, 60,000 ms simulated time, 5,000 ms server wall clock |
| `ExecutionLimits.hard_max_scans` | 1,000 scans |
| `ExecutionLimits.hard_max_duration_ms` | 60,000 ms |
| `ExecutionLimits.wall_clock_timeout_s` | 5.0 s default (configurable, >0 and <=5.0 s) |
| `ExecutionLimits.max_trace_bytes` | 8 MiB |
| `ExecutionLimits.max_source_bytes` | 256 KiB |
| Backend variable/trace rendering | elementary types only; structs, arrays, FB instances, and references are not rendered |
| Program model | one `PROGRAM` instance per container |

Scan interval priority: explicit API/CLI parameter > per-case `scan_interval_ms` >
scenario `environment.scan_interval_ms`; an explicit interval must also satisfy the
scenario's `supported_scan_intervals` declaration. Limits fail closed.

## 5. Verification semantics

### Verdict and outcome

Per-test-case `Verdict`: `PASS`, `FAIL`, `ERROR`, `UNSUPPORTED`, `INCONCLUSIVE`.
Scenario `AcceptanceOutcome`: `ACCEPTED`, `REJECTED`, `ERROR`, `UNSUPPORTED`,
`INCONCLUSIVE`.

Aggregation priority (`verification/assertions.py`):

1. Compilation failed → `REJECTED` (`compile_failed`).
2. No test cases → `INCONCLUSIVE`.
3. Any `UNSUPPORTED` → `UNSUPPORTED`.
4. Any `FAIL` → `REJECTED`.
5. Any `ERROR` → `ERROR`.
6. Any `INCONCLUSIVE` → `INCONCLUSIVE`.
7. All cases `PASS` → `ACCEPTED`.

A case with no `expect` steps is `INCONCLUSIVE`. A missing trace row for an expected
scan produces `ERROR` with an assertion failure of type `TRACE`. Type comparison is
strict: BOOL only compares with bool, integer types reject bool, REAL/LREAL use
`abs(a-b) <= max(abs_tol, rel_tol*max(|a|,|b|))` (defaults `1e-4`/`1e-4`), TIME is
coerced to integer milliseconds (including IEC literals such as `T#50ms`), and strings
compare exactly. No LLM or network service participates in decisions.

### Test-quality evaluation

`TestQualityEngine` evaluates the reference program and every reviewed defect sample on
the real backend. Observations outrank declarations:

1. Compilation failure → `compile_error`, not detected (regardless of the manifest
   declaration).
2. Otherwise a `REJECTED` outcome → `valid_non_equivalent`, detected (even when the
   manifest declared `equivalent_mutant` or `compile_error`); the declaration
   mismatch is preserved as evidence.
3. Otherwise an `ACCEPTED` outcome: a declared `equivalent_mutant` is classified
   `equivalent_mutant`, not detected (accepted test cases are the equivalence
   evidence); all other declared categories are missed `valid_non_equivalent` samples.
4. Otherwise (`ERROR`/`UNSUPPORTED`/`INCONCLUSIVE`) → `inconclusive`, not detected.

Only observed `valid_non_equivalent` samples enter the numerator/denominator:
`Detection Rate = Detected / Valid_Non_Equivalent` (never `/ 26`). A zero denominator
yields `null`, not `0.0`. Compile errors, equivalent mutants, and inconclusive samples
are reported separately. Per-sample items carry `observed_case_ids` and
`declaration_matches_observation` so declarations can be reviewed against evidence.

## 6. Interfaces

### CLI (`plc-fat-gym`)

Commands: `scenarios`, `show`, `backends`, `validate`, `compile`, `run`, `quality`,
`compare`, `report`, `mcp-serve`, and `version`. `--scenarios-dir` and `--artifacts-dir`
are global options; defaults are the bundled scenarios (repository `scenarios/` or the
wheel's package data) and `./artifacts`. `run` exits zero only for `ACCEPTED` and
non-zero for `REJECTED`/`ERROR`/`UNSUPPORTED`/`INCONCLUSIVE`. `version` prints the
package version and certification-boundary disclaimer; `--help` ends with the same
disclaimer. The MCP entry point is `mcp-serve` (stdio, no network listener).

### MCP server

The official MCP Python SDK (2.x) stdio server exposes 13 tools:

- Discovery: `list_scenarios`, `get_scenario`, `get_io_schema`, `list_backends`
- Program checks: `validate_program`, `compile_program`
- Execution/evidence: `run_scenario`, `run_suite`, `get_test_results`, `get_trace`,
  `compare_runs`, `export_report`
- Test quality: `evaluate_test_quality`

Inputs are limited to managed scenario IDs, candidate source text, and run/program
identifiers; no `host`, `ip`, `port`, `url`, or `endpoint` parameters exist. Tool
descriptions end with the abbreviated safety/certification boundary. See
[mcp-tools.md](mcp-tools.md) for schemas and error behaviour.

## 7. Security, isolation, and boundary

- **Pure virtual:** the only backend allowlist entry is `ironplc`; no real PLC,
  fieldbus, hardware I/O, firmware download, or actuator-write path exists. CLI, Python
  API, and MCP schemas expose no real-target parameters.
- **Untrusted candidates:** ST source is staged as a bounded copy inside an isolated
  temporary session; identifiers/filenames are validated against traversal, absolute
  paths, separators, control characters, and reserved device names; subprocesses get a
  minimal environment; sandbox paths are checked with `Path.resolve()` and must remain
  inside the session root. Cleanup kills backend processes and removes temporary files.
- **Fail closed:** source, scan, duration, wall-clock, and trace-size limits are enforced;
  truncated or missing evidence cannot become `ACCEPTED`; failures surface as structured
  statuses/diagnostics.
- **Output handling:** reports escape untrusted text; HTML is self-contained; console
  and JSON outputs are structured. Diagnostics may echo bounded candidate text and must
  be treated as untrusted when rendered elsewhere.
- **No functional-safety claim:** the normative disclaimer is in
  [safety-boundaries.md](safety-boundaries.md) and appears in README, CLI help/version,
  MCP tool descriptions, package docstring/PyPI description, and HTML report footers.
  `ACCEPTED` is software-behaviour evidence for one pinned backend, dialect, scenario
  version, and simulated timeline only — not a safety approval.

## 8. Packaging, CI, and documentation

- `pyproject.toml`: Hatchling build; wheel packages `src/plc_fat_gym` and force-includes
  `scenarios`, `schemas`, and `docs` under `plc_fat_gym/_data/`; the `plc-fat-gym`
  console script targets `plc_fat_gym.cli:main`; runtime dependency `mcp>=2.0,<3` matches
  the 2.x `MCPServer` API used by the server.
- CI (`.github/workflows/ci.yml`) runs on pushes to `master`/`main` and pull requests on
  Ubuntu and Windows, with Python 3.12 and 3.13. It installs IronPLC v0.241.0 and verifies
  the downloaded asset (Linux SHA-256, Windows SHA-512 from the release `.sha256`
  asset), validates schemas/scenarios/corpus counts, runs the static boundary guard and
  coverage-gated tests (`--cov-fail-under=80`), and runs the virtual scan-trace demo. The
  build-related smoke checks include building the wheel and confirming package data;
  Actions are referenced by tags with the residual reproducibility risk documented in
  SECURITY.md.
- Known CI limitations: CI is configuration code and is not executed by local test runs;
  action pins and Docker build execution need maintainer verification on GitHub/host.
- Documentation map: [scenario-format.md](scenario-format.md) (format and semantics),
  [backend-adapter.md](backend-adapter.md) (IronPLC probe evidence), [mcp-tools.md](mcp-tools.md)
  (MCP API), [safety-boundaries.md](safety-boundaries.md) (normative boundary),
  [research.md](research.md) (dated ecosystem and license research).
