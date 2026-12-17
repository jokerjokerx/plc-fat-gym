# Security Policy

## Supported Versions

| Version | Security fixes |
|---|---|
| `0.1.x` | Yes — current V0.1 line |
| Earlier / unreleased snapshots | No |

## Reporting a Vulnerability

Please report suspected vulnerabilities **privately**; do not open a public issue with exploit details.

1. Use this repository's **Report a vulnerability** flow under the GitHub **Security** tab (private vulnerability reporting); if that is unavailable, contact the repository owner privately through their GitHub profile.
2. Include: affected version/commit, operating system, a minimal reproduction, the exact command or API call, observed output, and the security boundary you believe is crossed.
3. Do not attach real plant data, credentials, private keys, or production network details. PLC-FAT-Gym is a pure-virtual test bench and only needs local synthetic fixtures.
4. Allow maintainers to reproduce, triage, and prepare a fix before public disclosure. We aim to acknowledge reports on a best-effort basis; this is a community project without a guaranteed response SLA.

When the report is verified, we will coordinate a fix, regression test, changelog entry, and credit (if desired) before disclosure. Reports about third-party components such as IronPLC should also be sent to their upstream maintainers.

## Security Model and Boundaries

### Pure-virtual red lines

PLC-FAT-Gym is designed for **isolated virtual software PLC backends only**:

- It does not connect to real PLCs, fieldbuses (Modbus, PROFINET, EtherCAT, EtherNet/IP, OPC UA production endpoints, S7, SLMP, ADS), serial/USB devices, or physical actuators.
- It provides no hardware download/flashing path and no real-I/O driver access.
- Scenario schema v1.0, the Python API, CLI, and MCP tools accept no real target address parameters (`host`, `ip`, `port`, `url`, `endpoint`). Backends are resolved through an explicit allowlist (`ironplc` currently).
- `docker-compose.yml` runs with `network_mode: none`, a read-only root filesystem, dropped capabilities, `no-new-privileges:true`, and only an `artifacts` volume writable. The image creates `/app/artifacts` owned by the non-root runtime user so the named volume is writable.

The normative boundary is [docs/safety-boundaries.md](docs/safety-boundaries.md).

### Untrusted candidate programs

AI-generated or externally supplied IEC 61131-3 Structured Text is treated as **untrusted input**:

- No direct host filesystem paths are accepted for candidate files; logical names and identifiers are validated against traversal, separators, control characters, and Windows reserved device names.
- Each acceptance run executes in an isolated temp session with bounded candidate source size and cleanup of MCP child processes/temporary artifacts.
- Hard limits cap scans (1,000), simulated duration (60,000 ms), wall-clock timeout (5 s, aligned with the IronPLC MCP cap), candidate source (256 KiB), and trace size (8 MiB); MCP trace responses are capped at 1,000 rows and error messages at 600 characters. Limit failures are reported as errors or unsupported outcomes; traces are never silently truncated and presented as complete. There is no OS-level cgroup/RLIMIT memory cap on the IronPLC child process in V0.1 (see `docs/safety-boundaries.md`).
- The IronPLC MCP child receives an allow-listed environment with session-pinned `TEMP`/`TMP`/`TMPDIR` rather than inheriting the caller's environment; its stdout line (8 MiB) and response queue (8 items) are bounded, and timeout/close clean up the process tree and pipes. MCP error text redacts Windows/POSIX absolute paths; managed evidence paths under `artifacts_dir` remain an intentional local-only contract.
- Trace rows and report content are schema-validated. Console/JSON output is structured; HTML reports escape untrusted candidate names, diagnostics, values, and failures.
- Candidate compilation and execution happen inside the external IronPLC toolchain; no Python `exec`/`eval` is used to interpret candidate ST.

### Supply chain and release integrity

- Runtime dependencies are constrained in `pyproject.toml` (`mcp>=2.0,<3` for the v2 `MCPServer` API) and locked in `uv.lock`. The Docker image and Linux CI download the pinned IronPLC `v0.241.0` musl tarball and verify its published SHA-256; Windows CI and the README verify the SHA-512 digest published in the release's `.sha256` asset for the Windows installer.
- GitHub Actions are referenced by release tags (`checkout@v4`, `setup-python@v5`, `setup-uv@v5`), not commit SHAs. This is a residual supply-chain reproducibility risk; the workflow records it, and pinning to reviewed commit SHAs is tracked as pre-1.0 hardening.
- CI statically checks that the decoupled core/adapter/verification layers do not import the MCP server SDK and do not introduce real PLC/network-scanning dependencies or target flags.
- Do not publish a release if the security tests in `docs/safety-boundaries.md` §2.4 or the boundary checks fail.

## Known Limitations and Non-Goals

- **Not a hardened multi-tenant service.** The MCP server is a local stdio process intended for a single trusted operator; it has no authentication, authorization, billing, or internet-facing transport. Do not expose it directly to untrusted networks.
- **Not a sandbox for arbitrary host code.** Candidate input is IEC 61131-3 ST, not Python/shell. If a future backend invokes additional native compilers or external processes, containerization and OS-level isolation remain the deployer's responsibility.
- **No functional-safety certification.** PLC-FAT-Gym is not certified or assessed under IEC 61508, IEC 62061, ISO 13849, or any other functional-safety standard. It must not be used for safety-function validation, SIL/PL claims, HIL sign-off, or real site FAT/SAT. See [docs/safety-boundaries.md](docs/safety-boundaries.md).
- **Diagnostics can contain candidate text.** Reports and structured tool replies may echo bounded excerpts of candidate source or diagnostics; treat those outputs as untrusted data when rendering them outside PLC-FAT-Gym.
- **Third-party runtime bugs.** IronPLC and Python packages are external dependencies. Report upstream vulnerabilities to their maintainers; PLC-FAT-Gym will track fixes in its pinned dependencies.
