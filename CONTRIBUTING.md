# Contributing to PLC-FAT-Gym

Thanks for helping improve PLC-FAT-Gym. The project is a **pure-virtual acceptance bench** for IEC 61131-3 Structured Text programs. Contributions are welcome in five main areas: industrial scenarios, human-reviewed defect samples, backend adapters, verification/reporting code, and documentation.

## Non-Negotiable Rules

Before contributing, read [docs/safety-boundaries.md](docs/safety-boundaries.md) and [SECURITY.md](SECURITY.md). Every contribution must preserve these invariants:

1. **No real PLC or hardware access.** Never add real PLC connection parameters, fieldbus scanning/control, firmware download, real actuator writes, or hardware I/O driver code. `FAT` here means virtual acceptance only.
2. **Never fabricate simulation results.** Do not mock IronPLC outputs, hardcode PASS/FAIL verdicts, silently skip assertions, or claim a capability the backend does not implement. Missing capability must surface as `UNSUPPORTED`; missing evidence must surface as `ERROR` or `INCONCLUSIVE` as defined by the models.
3. **No LLM in verdicts.** `AssertionEngine`, `RegressionEngine`, and `TestQualityEngine` are deterministic. Do not call an LLM, network service, or wall-clock heuristic to decide PASS/FAIL or defect classification.
4. **Keep the layers decoupled.** `import mcp` is allowed only under `src/plc_fat_gym/mcp_server/`. Core, adapter, verification, trace, scenario, and report modules must not import the MCP SDK or concrete MCP server code.
5. **License compatibility.** Contributions are accepted under the MIT License. Do not copy code/text from GPL, source-available, or unlicensed repositories into this repository. Future external GPL backends must remain process/container-isolated and documented with their own notices.
6. **Real evidence only.** Use the real pinned IronPLC v0.241.0 toolchain in integration tests and demos. Do not invent hashes, offsets, versions, coverage numbers, or pass rates.

## Development Setup

Requirements: Python 3.12+, `uv`, and IronPLC v0.241.0 (`ironplcc` + `ironplcmcp`). See the [README](README.md#quick-start) for platform installation commands.

```bash
uv sync --python 3.12
uv run pytest -q
uv run pytest --cov=plc_fat_gym --cov-report=term-missing --cov-fail-under=80
uv run python examples/minimal_fat_demo.py
uv build
uv pip install dist/plc_fat_gym-0.1.1-py3-none-any.whl
plc-fat-gym scenarios
```

The demo must end with `Closed-loop check: REJECTED -> ACCEPTED` on the real backend.
The wheel bundles `scenarios/`, `schemas/`, and `docs/` under `plc_fat_gym/_data/` (declared as
`force-include` in `pyproject.toml`); verify `plc-fat-gym scenarios` lists 5 scenarios from a
directory outside the checkout. Python 3.12 is the primary test version; CI additionally runs 3.13.

## Contributing an Industrial Scenario

Each scenario lives in `scenarios/<scenario_id>/` and uses `schema_version: "1.0"`:

```text
scenarios/<scenario_id>/
├── scenario.yaml                 # ScenarioSpec, I/O contract, requirements
├── tests.yaml                    # independently isolated TestCaseSpec entries
├── reference.st                  # optional reference ST program
└── defective_examples/
    ├── manifest.yaml             # DefectsManifest entries
    └── <defect_file>.st          # one ST file per manifest item
```

Follow these requirements:

- IDs use `^[a-z0-9][a-z0-9_-]{1,63}$`; filenames must be single-level safe names with no separators, traversal, control characters, or Windows reserved device names.
- Set `environment.simulation_only: true`. Scenario I/O must fit the supported IEC elementary types and IronPLC trace limits. The scan interval, total scans, and duration must stay within hard limits (1,000 scans, 60,000 ms simulated duration).
- Declare `environment.supported_scan_intervals` when the scenario is only valid at specific scan periods. The list must be unique, contain legal intervals (1–10000 ms), and include the scenario's default `scan_interval_ms`; the engine rejects requested and per-case intervals outside the list. If the field is omitted (`null`), any legal interval is accepted.
- Declare stable Chinese/English names and descriptions, explicit `inputs`, `outputs`, `requirements`, and `test_cases` with unique IDs. Test `steps` must have strictly increasing `scan` values and each `scan` must be below the effective max scans.
- `set` keys may only reference declared inputs; `expect` keys may only reference declared outputs. Use `tolerance` only where floating-point or TIME comparison needs it.
- Every test must be **independent**: the engine calls `backend.reset()` before each case. Do not rely on state leaking between cases.
- Each test case should cover meaningful normal, fault, boundary, recovery, or initialization behavior. Any test case with no `expect` steps is `INCONCLUSIVE`, not PASS.
- Include a `reference.st` that passes every acceptance case and record provenance/review details. Use the real backend to confirm both the reference and defective candidates.
- Validate your new scenario before submitting:

```bash
uv run plc-fat-gym validate scenarios/<scenario_id>/reference.st --scenario <scenario_id>
uv run plc-fat-gym run <scenario_id> scenarios/<scenario_id>/reference.st
uv run plc-fat-gym quality <scenario_id>
```

## Contributing Human-Reviewed Defect Samples

The test-quality corpus is **not** an automatic mutation dump. Every manifest entry requires human review and one of four declared categories:

| Category | Meaning | Enters `Detection Rate` denominator? |
|---|---|---|
| `valid_non_equivalent` | Semantically different from the reference and expected to be rejected by a correct acceptance suite | **Yes** |
| `compile_error` | Fails real IronPLC validation/compilation; tests compile diagnostics, not functional detection | No |
| `equivalent_mutant` | Observationally equivalent to the reference under the scenario; no acceptance suite can detect it | No |
| `inconclusive` | Cannot be established as equivalent or non-equivalent with available observability | No |

Rules for new defect samples:

- Keep each `file` inside `defective_examples/`, matching its manifest entry. Do not reuse one file for multiple entries.
- For a `valid_non_equivalent` entry, document the defect class (`defect_type`), targeted requirements, and human rationale in the sample description/manifest; the sample must be rejected by at least one acceptance case on the real backend. Record the reviewer sign-off (`reviewed_by`).
- Classifications are observation-first: a compile failure is scored `compile_error` even if declared otherwise, and a `REJECTED` outcome is scored as a detected `valid_non_equivalent` defect even if declared `equivalent_mutant` or `compile_error`. The report's `observed_category`, `observed_case_ids`, and `declaration_matches_observation` show the evidence; review mismatches rather than hiding them.
- Do not silently re-label an unexpected compile failure as a valid defect. The evaluation engine classifies compile failures as `compile_error`; fix the sample or corpus classification deliberately.
- `equivalent_mutant` must be genuinely behavior-equivalent under the scenario's observable I/O; do not use this bucket to hide missed defects.
- `inconclusive` must not be used as a default for untested samples. The denominator is `valid_non_equivalent_count` only; keeping categories honest is the entire point of the metric.

## Contributing a Backend Adapter

PLC-FAT-Gym currently ships one real backend: `IronPLCBackend` in `src/plc_fat_gym/backends/ironplc.py`. New backends must implement the abstract contract in `src/plc_fat_gym/backends/base.py`.

### Required methods

```python
class MyBackend(BackendAdapter):
    def capabilities(self) -> BackendCapabilities: ...
    def validate(self, source_code, inputs=None, outputs=None) -> ValidationResult: ...
    def compile(self, source_code, program_id="candidate", inputs=None, outputs=None) -> CompiledProgram: ...
    def reset(self) -> None: ...
    def execute(self, compiled, request: ExecutionRequest) -> BackendExecutionResult: ...
    def read_trace(self, start_scan: int = 0, end_scan: int | None = None) -> list[ScanTraceRow]: ...
    def close(self) -> None: ...
```

### Adapter checklist

1. **Report capabilities honestly.** Every `supports_*` flag and `StimulusMode` must reflect what the adapter actually implements for the pinned runtime version. List every unsupported feature in `unsupported_features` and notes. Never advertise `supports_interactive_step_ipc=True` unless a real external per-scan input API is verified end to end.
2. **Fail closed.** If the backend cannot provide per-scan stimulus, per-scan trace, a required type, or deterministic execution, report `UNSUPPORTED` or raise/return the defined unsupported result. Do not fabricate missing scan rows, interpolate synthetic outputs, or truncate traces while claiming completion.
3. **Use the shared models.** Return `ValidationResult`, `CompiledProgram`, `BackendExecutionResult`, `Diagnostic`, and `ScanTraceRow` from `plc_fat_gym.backends.base`. Diagnostics should carry backend codes and source line/column when the toolchain provides them.
4. **Execute deterministically.** Simulated time and scan intervals must be explicit. `execute` must run exactly the requested scan count or return a non-OK status with `termination_reason` and diagnostics. Inputs are sticky until changed; outputs are sampled at end of scan. `reset()` must make the next run equivalent to a cold start.
5. **Respect isolation.** Stay inside adapter-owned temporary directories, pass minimal environment variables to child processes, clean subprocesses/temp artifacts in `close()` (idempotent), and do not open listening ports or reach non-loopback/external targets. No real PLC/hardware connections.
6. **Register explicitly.** Add the backend to `src/plc_fat_gym/backends/__init__.py` (`_AVAILABLE_BACKENDS`, `get_backend`, `list_backends`). The runtime parameter is an allowlisted adapter ID, never an arbitrary module import path.
7. **Keep licenses safe.** MIT-compatible dependencies are preferred. GPL runtimes must remain external processes/containers without source copying or linking into the MIT core.
8. **Add tests.** Include unit tests for capabilities/failure mapping plus integration tests against the real pinned runtime. Tests must exercise compile failure, unsupported capability, deterministic rerun, trace integrity, and cleanup.

For IronPLC-specific behavior and test evidence, see [docs/backend-adapter.md](docs/backend-adapter.md). For design contracts, see [docs/architecture.md](docs/architecture.md).

## Code and Test Standards

- Target Python 3.12+, use type annotations, Pydantic v2 models, and deterministic serialization (`sort_keys=True`, UTF-8).
- Keep candidate-facing text/HTML escaped; never render raw diagnostics into HTML without escaping.
- Preserve safety limits: source size (256 KiB), scans (1,000), simulated duration (60,000 ms), wall clock (5 s, aligned with the IronPLC MCP cap), trace bytes (8 MiB). Do not add flags to disable limits in released defaults.
- Add tests for every behavior change. Prefer real-backend integration tests for IronPLC behavior; mocks are only for error-path unit tests and must not be presented as backend-execution evidence.
- CI runs scenario/schema validation, the boundary static guard, wheel/package-data smoke checks, `uv run pytest --cov=plc_fat_gym --cov-report=term-missing --cov-fail-under=80` (Python 3.12 and 3.13), and the minimal demo; it also verifies the Windows IronPLC installer SHA-512. All must pass. Actions are currently tag-pinned; do not change a pinned tool version without updating `uv.lock`/hashes and the docs.
- Keep docs and README claims aligned with the code. If a capability is a stub, roadmap item, or unsupported feature, label it that way.
- Use focused commits/PRs with a clear problem statement, changes, verification commands/output, and any limitations.

## Pull Request Checklist

- [ ] The change preserves the pure-virtual red lines and does not add real PLC/hardware/network target capability.
- [ ] New scenario or defect sample is validated and tested on real IronPLC v0.241.0.
- [ ] Defect samples are human-reviewed and classified with the strict denominator rules.
- [ ] `import mcp` remains confined to `mcp_server`; core/adapter layers stay clean.
- [ ] Tests added/updated; coverage requirement passes; `examples/minimal_fat_demo.py` still closes `REJECTED -> ACCEPTED`.
- [ ] README / docs / CHANGELOG updated for user-visible changes.
- [ ] No GPL/source-available/unlicensed code copied in; third-party notices updated if dependencies change.
- [ ] Security-sensitive changes follow [SECURITY.md](SECURITY.md).

By contributing, you agree that your contributions are licensed under the project's [MIT License](LICENSE).
