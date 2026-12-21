"""IronPLC backend adapter.

Runs on the REAL IronPLC 0.241.0 toolchain (ironplcc / ironplcvm / ironplcmcp / ironplcvmd)
deployed under ``.tools/ironplc/bin``. Nothing in this module emulates IEC 61131-3 execution in
Python: every syntax check, semantic check, bytecode compilation and scan-cycle execution goes
through the real IronPLC binaries via the ``ironplcmcp`` stdio JSON-RPC server.

Deterministic stimulus architecture (StimulusMode.COMPILED_IEC_HARNESS)
---------------------------------------------------------------------------
``ironplcmcp run`` executes a compiled container in *simulated time* and returns an
``every_cycle`` trace (one entry per scan with ``time_ms = scan * interval``), but its native
``stimuli`` field is rejected as "not yet implemented" and there is no external per-scan memory
injection API.  The adapter therefore builds a **compiled IEC 61131-3 deterministic stimulus
harness**:

1. Candidate PROGRAM source is kept as-is (its logic statements are untouched).
2. Any candidate CONFIGURATION block is blanked out so the compiler synthesizes a freewheeling
   task; execute() then passes ``freewheeling_interval_ms`` = requested ``scan_interval_ms`` to
   ``ironplcmcp run`` (explicit scan interval, simulated time).
3. A harness ``VAR __fatgym_scan : DINT := 0; END_VAR`` block is inserted right before the
   first executable statement, followed by the input initial-value assignments and the
   per-scan stimulus schedule (``IF __fatgym_scan = k THEN Input := ...; END_IF;``).
   Values persist until the next event changes them.
4. At the end of the program body the scan counter is incremented.  Inputs are thus applied
   *before* the candidate logic runs and outputs are sampled *after* the logic finishes --
   because ``ironplcmcp run`` snapshots all traced variables after each scan round.
5. The composed program is validated/compiled/run by the real IronPLC compiler + VM.

A candidate FUNCTION_BLOCK is supported through an auto-generated wrapper PROGRAM that assigns
the FB inputs, calls the FB instance and copies outputs.  (IronPLC 0.241.0 has a codegen
limitation: an FB that itself instantiates FB instances -- e.g. TON inside an FB -- fails with
P9999; use PROGRAM candidates for stateful timer/counter logic.)
"""

from __future__ import annotations

import base64
import bisect
import functools
import hashlib
import json
import math
import os
import queue
import re
import signal
import shutil
import subprocess
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .base import (
    BackendAdapter,
    BackendExecutionResult,
    CompiledProgram,
    Diagnostic,
    ExecutionRequest,
    IOVarSpec,
    ScanTraceRow,
    StimulusEvent,
    ValidationResult,
)
from .capabilities import BackendCapabilities, StimulusMode

# ---------------------------------------------------------------------------------------------
# Constants (all probed against the real IronPLC v0.241.0 release)
# ---------------------------------------------------------------------------------------------

BACKEND_NAME = "ironplc"
DEFAULT_DIALECT = "iec61131-3-ed2"
SUPPORTED_DIALECTS = ("iec61131-3-ed2", "iec61131-3-ed3", "rusty", "codesys", "twincat")
MCP_PROTOCOL_VERSION = "2025-03-26"
PACKAGE_VERSION = "0.1.1"

# Resource ceilings enforced by the IronPLC MCP `run` tool (limits can only be tightened,
# never loosened; v0.241.0 runner.rs EffectiveLimits::DEFAULTS).
MCP_MAX_SAMPLES = 1_000
MCP_MAX_VARIABLES = 64
MCP_MAX_DURATION_MS = 60_000
MCP_MAX_WALL_CLOCK_MS = 5_000

# Hard caps for the stdio MCP transport.  The server is trusted, but a runaway
# trace response must not be able to grow an unbounded queue or line buffer.
MAX_MCP_LINE_BYTES = 8 * 1024 * 1024
MAX_MCP_QUEUE_ITEMS = 8
MAX_MCP_RETAINED_CONTAINERS = 8
_MCP_LINE_TOO_LONG = b"\x00plc-fat-gym:mcp-line-too-long\x00"

# Minimal environment for the child toolchain.  Credentials (API keys, tokens,
# SSH agents, proxies) and unrelated host configuration must never be inherited.
_MCP_CHILD_ENV_ALLOWLIST = (
    "PATH",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "LANG",
    "LANGUAGE",
    "LC_ALL",
    "LC_CTYPE",
    "LC_MESSAGES",
    "TZ",
    "LD_LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
)


def _child_environment(workdir: str) -> dict[str, str]:
    """Build the allow-listed environment passed to ``ironplcmcp``."""

    env = {
        key: value
        for key in _MCP_CHILD_ENV_ALLOWLIST
        if (value := os.environ.get(key)) is not None
    }
    env["TEMP"] = workdir
    env["TMP"] = workdir
    env["TMPDIR"] = workdir
    return env

# Elementary types verified to compile under `--dialect iec61131-3-ed2` in our toolchain tests
# (LTIME / LDATE / LTOD / LDT / LDATE_AND_TIME require `--dialect iec61131-3-ed3` or
# `--allow-long-time-types`).
SUPPORTED_TYPES: tuple[str, ...] = (
    "BOOL",
    "SINT",
    "INT",
    "DINT",
    "LINT",
    "USINT",
    "UINT",
    "UDINT",
    "ULINT",
    "REAL",
    "LREAL",
    "BYTE",
    "WORD",
    "DWORD",
    "LWORD",
    "TIME",
    "LTIME",
    "DATE",
    "LDATE",
    "TIME_OF_DAY",
    "LTIME_OF_DAY",
    "DATE_AND_TIME",
    "LDATE_AND_TIME",
    "STRING",
    "WSTRING",
)

# Standard function blocks verified to compile in v0.241.0 (TON/CTU/R_TRIG also execution-tested).
SUPPORTED_STANDARD_FBS: tuple[str, ...] = (
    "TON",
    "TOF",
    "TP",
    "CTU",
    "CTD",
    "CTUD",
    "R_TRIG",
    "F_TRIG",
    "RS",
    "SR",
)

_INT_TYPES = frozenset({"SINT", "INT", "DINT", "LINT", "USINT", "UINT", "UDINT", "ULINT"})
_REAL_TYPES = frozenset({"REAL", "LREAL"})
_BIT_TYPES = frozenset({"BYTE", "WORD", "DWORD", "LWORD"})
_TIME_TYPES = frozenset({"TIME", "LTIME"})
_STRING_TYPES = frozenset({"STRING", "WSTRING"})
_OTHER_TEMPORAL_TYPES = frozenset(
    {"DATE", "LDATE", "TIME_OF_DAY", "LTIME_OF_DAY", "DATE_AND_TIME", "LDATE_AND_TIME"}
)
_ELEMENTARY_SET = frozenset(SUPPORTED_TYPES)

_INT_RANGES: dict[str, tuple[int, int]] = {
    "SINT": (-(2**7), 2**7 - 1),
    "INT": (-(2**15), 2**15 - 1),
    "DINT": (-(2**31), 2**31 - 1),
    "LINT": (-(2**63), 2**63 - 1),
    "USINT": (0, 2**8 - 1),
    "UINT": (0, 2**16 - 1),
    "UDINT": (0, 2**32 - 1),
    "ULINT": (0, 2**64 - 1),
}
_BIT_MAX: dict[str, int] = {"BYTE": 0xFF, "WORD": 0xFFFF, "DWORD": 0xFFFFFFFF, "LWORD": 0xFFFFFFFFFFFFFFFF}

_VAR_BLOCK_KEYWORDS = frozenset(
    {
        "VAR",
        "VAR_INPUT",
        "VAR_OUTPUT",
        "VAR_IN_OUT",
        "VAR_TEMP",
        "VAR_EXTERNAL",
        "VAR_GLOBAL",
        "VAR_ACCESS",
        "VAR_CONFIG",
        "VAR_STAT",
    }
)
_DECL_QUALIFIER_KEYWORDS = frozenset({"AT", "RETAIN", "CONSTANT", "PERSISTENT", "NON_RETAIN"})


# ---------------------------------------------------------------------------------------------
# Binary discovery & version probing
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class IronPlcDiscovery:
    """Result of probing the local IronPLC deployment."""

    binaries: dict[str, str] = field(default_factory=dict)
    version: str = "unavailable"
    available: bool = False


_DISCOVERY_CACHE: dict[str, IronPlcDiscovery] = {}
_BINARY_BASES = ("ironplcc", "ironplcvm", "ironplcmcp", "ironplcvmd")


def _project_root() -> Path:
    # src/plc_fat_gym/backends/ironplc.py -> project root
    return Path(__file__).resolve().parents[3]


def _exe_name(base: str) -> str:
    return base + ".exe" if os.name == "nt" else base


def _probe_version(ironplcc_path: str | None) -> str:
    if not ironplcc_path:
        return "unavailable"
    flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0
    try:
        completed = subprocess.run(
            [ironplcc_path, "version"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=flags,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unavailable"
    text = (completed.stdout or "") + "\n" + (completed.stderr or "")
    match = re.search(r"ironplcc\s+version\s+([0-9][^\s]*)", text, re.IGNORECASE)
    if match:
        return match.group(1)
    match = re.search(r"\b(\d+\.\d+\.\d+)\b", text)
    if match:
        return match.group(1)
    return "unavailable"


def find_ironplc_binaries(override_dir: Path | None = None) -> dict[str, str]:
    """Find the toolchain selected by the adapter, without launching a process."""
    dirs: list[Path] = []

    def add_base(base: Path) -> None:
        dirs.extend([base, base / "bin", base / "bin" / "bin", base / "ironplc", base / "ironplc" / "bin"])

    if override_dir is not None:
        add_base(override_dir)
    env_dir = os.environ.get("PLC_FAT_GYM_IRONPLC_DIR")
    if env_dir:
        add_base(Path(env_dir))

    root = _project_root()
    dirs.extend([root / ".tools" / "ironplc", root / ".tools" / "ironplc" / "bin"])

    for candidate in ("ironplcc", "ironplcc.exe"):
        found = shutil.which(candidate)
        if found:
            dirs.append(Path(found).parent)

    local = os.environ.get("LOCALAPPDATA")
    if local:
        programs = Path(local) / "Programs"
        for sub in ("IronPLC Compiler", "IronPLC"):
            add_base(programs / sub)
    for pf_env in ("ProgramFiles", "ProgramFiles(x86)"):
        pf = os.environ.get(pf_env)
        if pf:
            for sub in ("IronPLC Compiler", "IronPLC"):
                add_base(Path(pf) / sub)

    seen: set[str] = set()
    for directory in dirs:
        try:
            key = str(directory.resolve()).lower()
        except OSError:
            key = str(directory).lower()
        if key in seen:
            continue
        seen.add(key)
        try:
            if not directory.is_dir():
                continue
        except OSError:
            continue
        cc = directory / _exe_name("ironplcc")
        if not cc.is_file():
            continue
        binaries: dict[str, str] = {}
        for base in _BINARY_BASES:
            exe = directory / _exe_name(base)
            if exe.is_file():
                try:
                    binaries[base] = str(exe.resolve())
                except OSError:
                    binaries[base] = str(exe)
        return binaries
    return {}


def _do_discover(override_dir: Path | None) -> IronPlcDiscovery:
    binaries = find_ironplc_binaries(override_dir)
    if not binaries:
        return IronPlcDiscovery({}, "unavailable", False)
    available = "ironplcc" in binaries and "ironplcmcp" in binaries
    version = _probe_version(binaries.get("ironplcc"))
    if available and version == "unavailable":
        vm_exe = binaries.get("ironplcvm")
        if vm_exe:
            flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0
            try:
                cp = subprocess.run(
                    [vm_exe, "version"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    creationflags=flags,
                    check=False,
                )
                m = re.search(r"version\s+([0-9][^\s]*)", (cp.stdout or "") + (cp.stderr or ""))
                if m:
                    version = m.group(1)
            except (OSError, subprocess.SubprocessError):
                pass
    return IronPlcDiscovery(binaries=binaries, version=version, available=available)


def discover_ironplc(
    override_dir: str | os.PathLike[str] | None = None, *, refresh: bool = False
) -> IronPlcDiscovery:
    """Locate the IronPLC binaries using the documented discovery priority.

    Priority: explicit override_dir / env PLC_FAT_GYM_IRONPLC_DIR -> project .tools/ironplc
    -> PATH -> %LOCALAPPDATA%\\Programs\\IronPLC* -> Program Files.
    """
    env_key = os.environ.get("PLC_FAT_GYM_IRONPLC_DIR", "")
    key = f"override::{override_dir}" if override_dir is not None else f"env::{env_key}"
    if not refresh and key in _DISCOVERY_CACHE:
        return _DISCOVERY_CACHE[key]
    result = _do_discover(Path(override_dir) if override_dir is not None else None)
    _DISCOVERY_CACHE[key] = result
    return result


# ---------------------------------------------------------------------------------------------
# IEC 61131-3 Structured Text lexer + light-weight structural parser
# ---------------------------------------------------------------------------------------------


@dataclass
class _Tok:
    kind: str  # "ident" | "number" | "string" | "punct"
    text: str
    start: int
    end: int


@dataclass
class _VarDecl:
    name: str
    type_text: str
    type_norm: str
    block: str
    initial_text: str | None
    tok_index: int


@dataclass
class _PouInfo:
    kind: str  # "PROGRAM" | "FUNCTION_BLOCK"
    name: str
    name_offset: int
    end_offset: int  # char offset of the END_PROGRAM / END_FUNCTION_BLOCK token
    body_start: int  # char offset of the first executable token (or END_xxx if empty body)
    body_token_index: int
    vars: dict[str, _VarDecl]
    var_order: list[_VarDecl]


@dataclass
class _Structure:
    tokens: list[_Tok]
    programs: list[_PouInfo]
    function_blocks: list[_PouInfo]
    config_spans: list[tuple[int, int]]


class _HarnessError(Exception):
    """Raised when the deterministic harness cannot be built (carries user-facing diagnostics)."""

    def __init__(self, diagnostics: list[Diagnostic]):
        super().__init__("; ".join(d.message for d in diagnostics) or "harness error")
        self.diagnostics = diagnostics


def _tokenize_st(src: str) -> list[_Tok]:
    toks: list[_Tok] = []
    i = 0
    n = len(src)
    while i < n:
        ch = src[i]
        if ch in " \t\r\n\f\v":
            i += 1
            continue
        # (* block comment *) -- IEC allows nesting
        if ch == "(" and i + 1 < n and src[i + 1] == "*":
            depth = 1
            j = i + 2
            while j < n and depth > 0:
                if src.startswith("(*", j):
                    depth += 1
                    j += 2
                elif src.startswith("*)", j):
                    depth -= 1
                    j += 2
                else:
                    j += 1
            i = j
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if ch == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch in ("'", '"'):
            quote = ch
            j = i + 1
            while j < n:
                c2 = src[j]
                if c2 == "$":
                    j += 2
                    continue
                if c2 == quote:
                    j += 1
                    break
                j += 1
            toks.append(_Tok("string", src[i:j], i, j))
            i = j
            continue
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] == "_"):
                j += 1
            if j < n and src[j] == "#":
                j += 1
                prefix = src[i:j].upper()
                if prefix.startswith(
                    (
                        "D#",
                        "DT#",
                        "LD#",
                        "LDT#",
                        "DATE#",
                        "LDATE#",
                        "DATE_AND_TIME#",
                        "LDATE_AND_TIME#",
                        "TOD#",
                        "LTOD#",
                        "TIME_OF_DAY#",
                        "LTIME_OF_DAY#",
                    )
                ):
                    while j < n and (src[j].isalnum() or src[j] in "_:-."):
                        j += 1
                else:
                    while j < n and (src[j].isalnum() or src[j] in "_."):
                        j += 1
            toks.append(_Tok("ident", src[i:j], i, j))
            i = j
            continue
        if ch.isdigit():
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "_."):
                j += 1
            if j < n and src[j] == "#":
                j += 1
                while j < n and (src[j].isalnum() or src[j] in "_."):
                    j += 1
            toks.append(_Tok("number", src[i:j], i, j))
            i = j
            continue
        two = src[i : i + 2] if i + 1 < n else ""
        if two in (":=", "=>", ".."):
            toks.append(_Tok("punct", two, i, i + 2))
            i += 2
            continue
        toks.append(_Tok("punct", ch, i, i + 1))
        i += 1
    return toks


def _find_kw(toks: list[_Tok], start: int, keyword_upper: str) -> int | None:
    for j in range(start, len(toks)):
        if toks[j].kind == "ident" and toks[j].text.upper() == keyword_upper:
            return j
    return None


def _is_var_block_kw(upper_text: str) -> bool:
    return upper_text in _VAR_BLOCK_KEYWORDS


def _parse_var_block(src: str, toks: list[_Tok], start: int, end: int, block_kw: str) -> list[_VarDecl]:
    decls: list[_VarDecl] = []
    i = start
    while i < end:
        j = i
        while j < end and toks[j].text != ";":
            j += 1
        stmt = toks[i:j]
        if stmt:
            decls.extend(_parse_decl_stmt(src, stmt, block_kw))
        i = j + 1
    return decls


def _parse_decl_stmt(src: str, stmt: list[_Tok], block_kw: str) -> list[_VarDecl]:
    depth = 0
    colon_idx: int | None = None
    for idx, tok in enumerate(stmt):
        if tok.text in ("[", "("):
            depth += 1
        elif tok.text in ("]", ")"):
            depth = max(0, depth - 1)
        elif tok.text == ":" and depth == 0:
            colon_idx = idx
            break
    if colon_idx is None:
        return []

    lhs = stmt[:colon_idx]
    rhs = stmt[colon_idx + 1 :]

    # variable names: comma-separated groups in LHS, stop at AT-location / qualifiers
    names: list[_Tok] = []
    group: list[_Tok] = []
    depth = 0
    for tok in lhs + [_Tok("punct", ",", 0, 0)]:
        if tok.text in ("[", "("):
            depth += 1
        elif tok.text in ("]", ")"):
            depth = max(0, depth - 1)
        if tok.text == "," and depth == 0:
            for cand in group:
                if cand.kind == "ident" and cand.text.upper() in _DECL_QUALIFIER_KEYWORDS:
                    break
                if cand.kind == "ident":
                    names.append(cand)
                    break
            group = []
        else:
            group.append(tok)
    if not names:
        return []

    # split RHS at top-level ':=' into type and initializer
    depth = 0
    assign_idx: int | None = None
    for idx, tok in enumerate(rhs):
        if tok.text in ("[", "("):
            depth += 1
        elif tok.text in ("]", ")"):
            depth = max(0, depth - 1)
        elif tok.text == ":=" and depth == 0:
            assign_idx = idx
            break
    type_toks = rhs[:assign_idx] if assign_idx is not None else rhs
    init_toks = rhs[assign_idx + 1 :] if assign_idx is not None else []
    if not type_toks:
        return []
    type_text = src[type_toks[0].start : type_toks[-1].end].strip()
    type_norm = re.sub(r"\s+", "", type_text).upper()
    initial_text = src[init_toks[0].start : init_toks[-1].end].strip() if init_toks else None
    return [
        _VarDecl(
            name=name_tok.text,
            type_text=type_text,
            type_norm=type_norm,
            block=block_kw,
            initial_text=initial_text,
            tok_index=name_tok.start,
        )
        for name_tok in names
    ]


def _analyze_pou(src: str, toks: list[_Tok], kind: str, header_idx: int, end_idx: int) -> _PouInfo:
    name_tok = toks[header_idx + 1]
    idx = header_idx + 2
    var_map: dict[str, _VarDecl] = {}
    var_order: list[_VarDecl] = []
    while idx < end_idx:
        up = toks[idx].text.upper()
        if not _is_var_block_kw(up):
            break
        end_var = _find_kw(toks, idx + 1, "END_VAR")
        if end_var is None or end_var > end_idx:
            break
        for decl in _parse_var_block(src, toks, idx + 1, end_var, up):
            var_map[decl.name.lower()] = decl
            var_order.append(decl)
        idx = end_var + 1
    body_token_index = idx if idx <= end_idx else end_idx
    body_start = toks[body_token_index].start if body_token_index < len(toks) else toks[end_idx].start
    return _PouInfo(
        kind=kind,
        name=name_tok.text,
        name_offset=name_tok.start,
        end_offset=toks[end_idx].start,
        body_start=body_start,
        body_token_index=body_token_index,
        vars=var_map,
        var_order=var_order,
    )


def _parse_structure(src: str) -> _Structure:
    toks = _tokenize_st(src)
    programs: list[_PouInfo] = []
    function_blocks: list[_PouInfo] = []
    config_spans: list[tuple[int, int]] = []
    i = 0
    n = len(toks)
    while i < n:
        up = toks[i].text.upper()
        if up == "PROGRAM" and i + 1 < n and toks[i + 1].kind == "ident":
            end_idx = _find_kw(toks, i + 2, "END_PROGRAM")
            if end_idx is None:
                break
            programs.append(_analyze_pou(src, toks, "PROGRAM", i, end_idx))
            i = end_idx + 1
            continue
        if up == "FUNCTION_BLOCK" and i + 1 < n and toks[i + 1].kind == "ident":
            end_idx = _find_kw(toks, i + 2, "END_FUNCTION_BLOCK")
            if end_idx is None:
                break
            function_blocks.append(_analyze_pou(src, toks, "FUNCTION_BLOCK", i, end_idx))
            i = end_idx + 1
            continue
        if up == "FUNCTION" and i + 1 < n and toks[i + 1].kind == "ident":
            end_idx = _find_kw(toks, i + 2, "END_FUNCTION")
            if end_idx is None:
                break
            i = end_idx + 1
            continue
        if up == "CONFIGURATION":
            end_idx = _find_kw(toks, i + 1, "END_CONFIGURATION")
            if end_idx is None:
                break
            config_spans.append((toks[i].start, toks[end_idx].end))
            i = end_idx + 1
            continue
        if up == "TYPE":
            end_idx = _find_kw(toks, i + 1, "END_TYPE")
            if end_idx is None:
                break
            i = end_idx + 1
            continue
        if _is_var_block_kw(up):
            end_idx = _find_kw(toks, i + 1, "END_VAR")
            if end_idx is None:
                break
            i = end_idx + 1
            continue
        i += 1
    return _Structure(tokens=toks, programs=programs, function_blocks=function_blocks, config_spans=config_spans)


# ---------------------------------------------------------------------------------------------
# Type / literal / trace-value conversion helpers
# ---------------------------------------------------------------------------------------------


def _normalize_type(t: str) -> str:
    return re.sub(r"\s+", "", str(t)).upper()


def _base_type(t: str) -> str:
    norm = _normalize_type(t)
    for prefix in ("STRING[", "STRING("):
        if norm.startswith(prefix):
            return "STRING"
    for prefix in ("WSTRING[", "WSTRING("):
        if norm.startswith(prefix):
            return "WSTRING"
    return norm


class _LiteralError(ValueError):
    pass


def _st_literal(var_type: str, value: Any) -> str:
    """Render a Python value as an IEC 61131-3 ST literal for var_type."""
    base = _base_type(var_type)
    if base == "BOOL":
        if isinstance(value, bool):
            return "TRUE" if value else "FALSE"
        if isinstance(value, int) and value in (0, 1):
            return "TRUE" if value else "FALSE"
        if isinstance(value, str):
            up = value.strip().upper()
            if up in ("TRUE", "1"):
                return "TRUE"
            if up in ("FALSE", "0"):
                return "FALSE"
        raise _LiteralError(f"cannot convert {value!r} to a BOOL literal")
    if base in _INT_TYPES:
        if isinstance(value, bool):
            iv = int(value)
        elif isinstance(value, int):
            iv = value
        elif isinstance(value, float):
            if not value.is_integer():
                raise _LiteralError(f"cannot convert non-integral {value!r} to {base}")
            iv = int(value)
        else:
            try:
                iv = int(str(value).strip(), 10)
            except (TypeError, ValueError) as exc:
                raise _LiteralError(f"cannot convert {value!r} to {base}") from exc
        lo, hi = _INT_RANGES[base]
        if not (lo <= iv <= hi):
            raise _LiteralError(f"value {iv} is out of range for {base} [{lo}, {hi}]")
        return str(iv)
    if base in _REAL_TYPES:
        if isinstance(value, bool):
            fv = float(int(value))
        else:
            try:
                fv = float(value)
            except (TypeError, ValueError) as exc:
                raise _LiteralError(f"cannot convert {value!r} to {base}") from exc
        if math.isnan(fv) or math.isinf(fv):
            raise _LiteralError(f"non-finite value {value!r} is not a valid {base} literal")
        text = repr(fv)
        if "e" in text or "E" in text:
            mantissa, exponent = text.lower().split("e")
            if "." not in mantissa:
                mantissa += ".0"
            text = f"{mantissa}E{exponent}"
        elif "." not in text:
            text += ".0"
        return text
    if base in _BIT_TYPES:
        if isinstance(value, str):
            stripped = value.strip().upper()
            if stripped.startswith(("16#", "2#", "8#")):
                radix = {"16#": 16, "2#": 2, "8#": 8}[stripped[:3]]
                try:
                    iv = int(stripped[3:].replace("_", ""), radix)
                except ValueError as exc:
                    raise _LiteralError(f"invalid bit-string literal {value!r}") from exc
            else:
                try:
                    iv = int(stripped, 10)
                except ValueError as exc:
                    raise _LiteralError(f"cannot convert {value!r} to {base}") from exc
        elif isinstance(value, bool):
            iv = int(value)
        else:
            try:
                iv = int(value)
            except (TypeError, ValueError) as exc:
                raise _LiteralError(f"cannot convert {value!r} to {base}") from exc
        if iv < 0 or iv > _BIT_MAX[base]:
            raise _LiteralError(f"value {value!r} is out of range for {base}")
        return f"16#{iv:X}"
    if base in _TIME_TYPES:
        prefix = "T#" if base == "TIME" else "LTIME#"
        if isinstance(value, str):
            stripped = value.strip()
            if re.match(r"^(?:L?TIME#|T#)", stripped, re.IGNORECASE):
                return stripped
            try:
                value = float(stripped)
            except ValueError as exc:
                raise _LiteralError(f"cannot convert {value!r} to a {base} literal") from exc
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _LiteralError(f"cannot convert {value!r} to a {base} literal (expected milliseconds or TIME literal)")
        if isinstance(value, float):
            if math.isnan(value) or math.isinf(value):
                raise _LiteralError(f"non-finite duration {value!r}")
            if value.is_integer():
                return f"{prefix}{int(value)}ms"
            return f"{prefix}{value:g}ms"
        return f"{prefix}{value}ms"
    if base in _STRING_TYPES:
        quote = '"' if base == "WSTRING" else "'"
        escaped = str(value).replace("$", "$$").replace(quote, "$" + quote)
        return quote + escaped + quote
    raise _LiteralError(f"unsupported I/O var_type '{var_type}' (not an elementary traceable type)")


_TIME_PREFIX_RE = re.compile(r"^(?:L?TIME#|T#)", re.IGNORECASE)
_TIME_PART_RE = re.compile(r"\s*(\d+(?:[_,]\d+)?(?:\.\d+)?)\s*(ms|us|ns|d|h|m|s)", re.IGNORECASE)
_TIME_UNIT_MS = {
    "d": 86_400_000.0,
    "h": 3_600_000.0,
    "m": 60_000.0,
    "s": 1_000.0,
    "ms": 1.0,
    "us": 0.001,
    "ns": 1e-6,
}


def _parse_time_ms(text: str) -> int | float:
    """Convert an IEC TIME literal (e.g. T#50ms, T#2s) to milliseconds."""
    stripped = str(text).strip()
    match = _TIME_PREFIX_RE.match(stripped)
    body = stripped[match.end() :] if match else stripped
    negative = body.startswith("-")
    if negative:
        body = body[1:]
    total = 0.0
    found = False
    for part in _TIME_PART_RE.finditer(body):
        found = True
        number = float(part.group(1).replace("_", "").replace(",", ""))
        total += number * _TIME_UNIT_MS[part.group(2).lower()]
    if not found:
        raise ValueError(f"cannot parse TIME literal {text!r}")
    if negative:
        total = -total
    rounded = round(total)
    if abs(total - rounded) < 1e-9:
        return int(rounded)
    return total


def _convert_trace_value(var_type: str, raw: Any) -> Any:
    """Convert an IronPLC MCP trace JSON value into a faithful Python value."""
    if raw is None:
        return None
    base = _base_type(var_type)
    if base == "BOOL":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)):
            return bool(raw)
        if isinstance(raw, str):
            return raw.strip().upper() in ("TRUE", "1")
        return bool(raw)
    if base in _INT_TYPES or base in _BIT_TYPES:
        if isinstance(raw, bool):
            return int(raw)
        if isinstance(raw, int):
            return raw
        if isinstance(raw, float):
            return int(raw) if raw.is_integer() else raw
        if isinstance(raw, str):
            s = raw.strip()
            upper = s.upper()
            try:
                if upper.startswith("16#"):
                    return int(s[3:].replace("_", ""), 16)
                if upper.startswith("2#"):
                    return int(s[2:].replace("_", ""), 2)
                if upper.startswith("8#"):
                    return int(s[2:].replace("_", ""), 8)
                return int(s, 10)
            except ValueError:
                return raw
        return raw
    if base in _REAL_TYPES:
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low == "nan":
                return float("nan")
            if low in ("infinity", "+infinity", "inf", "+inf"):
                return float("inf")
            if low in ("-infinity", "-inf"):
                return float("-inf")
            try:
                return float(raw)
            except ValueError:
                return raw
        if isinstance(raw, (int, float)):
            return float(raw)
        return raw
    if base in _TIME_TYPES:
        if isinstance(raw, str):
            try:
                return _parse_time_ms(raw)
            except ValueError:
                return raw
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            return raw
        return raw
    if base in _STRING_TYPES:
        return str(raw)
    if base in _OTHER_TEMPORAL_TYPES:
        return raw if isinstance(raw, str) else str(raw)
    return raw


# ---------------------------------------------------------------------------------------------
# Structured diagnostic conversion with composed->original source mapping
# ---------------------------------------------------------------------------------------------


def _offset_to_line_col(text: str, offset: int | None) -> tuple[int | None, int | None]:
    if offset is None:
        return None, None
    offset = max(0, min(int(offset), len(text)))
    line = text.count("\n", 0, offset) + 1
    line_start = text.rfind("\n", 0, offset) + 1
    return line, offset - line_start + 1


def _convert_diagnostics(
    raw_diags: Any,
    original_source: str | None = None,
    source_map: "_SourceMap | None" = None,
) -> list[Diagnostic]:
    out: list[Diagnostic] = []
    if not isinstance(raw_diags, list):
        return out
    for item in raw_diags:
        if not isinstance(item, dict):
            out.append(Diagnostic(severity="error", message=str(item)))
            continue
        severity_raw = str(item.get("severity", "error")).lower()
        severity = severity_raw if severity_raw in ("error", "warning", "info") else "error"
        message = str(item.get("message") or item.get("title") or "")
        code_raw = item.get("code")
        code = str(code_raw) if code_raw is not None else None
        line: int | None = None
        column: int | None = None
        start = item.get("start")
        file_field = item.get("file")
        has_real_span = not (start == 0 and item.get("end") in (0, None) and not file_field)
        if original_source is not None and isinstance(start, int) and start >= 0 and has_real_span:
            original_offset: int | None
            if source_map is not None:
                original_offset = source_map.original_offset(start)
            else:
                original_offset = start
            if original_offset is not None:
                line, column = _offset_to_line_col(original_source, original_offset)
        out.append(
            Diagnostic(severity=severity, message=message, code=code, line=line, column=column)  # type: ignore[arg-type]
        )
    return out


# ---------------------------------------------------------------------------------------------
# Deterministic IEC 61131-3 stimulus harness builder
# ---------------------------------------------------------------------------------------------


class _SourceMap:
    """Maps character offsets in the composed harness source back to the original source."""

    def __init__(self, segments: list[tuple[int, int, int | None, int | None]]):
        self._segments = segments
        self._starts = [seg[0] for seg in segments]

    def original_offset(self, composed_offset: int) -> int | None:
        if composed_offset < 0 or not self._segments:
            return None
        idx = bisect.bisect_right(self._starts, composed_offset) - 1
        if idx < 0:
            return None
        comp_start, comp_end, orig_start, _orig_end = self._segments[idx]
        if composed_offset >= comp_end or orig_start is None:
            return None
        return orig_start + (composed_offset - comp_start)


def _compose(original: str, edits: list[tuple[int, str]]) -> tuple[str, _SourceMap]:
    """Splice insertions into original and return the composed text plus a source map."""
    ordered = sorted(enumerate(edits), key=lambda pair: (pair[1][0], pair[0]))
    pieces: list[str] = []
    segments: list[tuple[int, int, int | None, int | None]] = []
    src_cursor = 0
    comp_cursor = 0
    for _idx, (pos, text) in ordered:
        pos = max(0, min(pos, len(original)))
        if pos > src_cursor:
            chunk = original[src_cursor:pos]
            pieces.append(chunk)
            segments.append((comp_cursor, comp_cursor + len(chunk), src_cursor, pos))
            comp_cursor += len(chunk)
            src_cursor = pos
        if text:
            pieces.append(text)
            segments.append((comp_cursor, comp_cursor + len(text), None, None))
            comp_cursor += len(text)
    if src_cursor < len(original):
        chunk = original[src_cursor:]
        pieces.append(chunk)
        segments.append((comp_cursor, comp_cursor + len(chunk), src_cursor, len(original)))
    return "".join(pieces), _SourceMap(segments)


def _blank_spans(source: str, spans: list[tuple[int, int]]) -> str:
    """Blank out spans while preserving length and every newline (keeps offsets/line numbers stable)."""
    if not spans:
        return source
    chars = list(source)
    for start, end in spans:
        for idx in range(max(0, start), min(len(chars), end)):
            if chars[idx] != "\n":
                chars[idx] = " "
    return "".join(chars)


def _unique_ident(base: str, used_upper: set[str]) -> str:
    candidate = base
    suffix = 1
    while candidate.upper() in used_upper:
        suffix += 1
        candidate = f"{base}_{suffix}"
    used_upper.add(candidate.upper())
    return candidate


def _sanitize_ident(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", text)
    if not cleaned or cleaned[0].isdigit():
        cleaned = "_" + cleaned
    return cleaned


def _choose_pou(structure: _Structure) -> _PouInfo:
    for group, label in ((structure.programs, "PROGRAM"), (structure.function_blocks, "FUNCTION_BLOCK")):
        if not group:
            continue
        for pou in group:
            if pou.name.lower() == "main":
                return pou
        if len(group) == 1:
            return group[0]
        names = ", ".join(p.name for p in group)
        raise _HarnessError(
            [
                Diagnostic(
                    severity="error",
                    message=(
                        f"Multiple {label} declarations found ({names}) and none is named 'Main'. "
                        "Declare a PROGRAM named 'Main' (or keep exactly one PROGRAM) so the harness can select it."
                    ),
                    code="FAT_STRUCT_MULTIPLE_POU",
                )
            ]
        )
    raise _HarnessError(
        [
            Diagnostic(
                severity="error",
                message="No PROGRAM (or FUNCTION_BLOCK) declaration found in the candidate source.",
                code="FAT_STRUCT_NO_POU",
            )
        ]
    )


@dataclass
class _ResolvedIO:
    key: str
    decl: _VarDecl
    canonical_name: str


@dataclass
class _InternalVar:
    decl: _VarDecl
    canonical_name: str


@dataclass
class _HarnessPlan:
    composed_source: str
    source_map: _SourceMap
    program_name: str
    pou_kind: str  # "program" | "function_block"
    scan_var: str
    inputs: dict[str, _ResolvedIO]
    outputs: dict[str, _ResolvedIO]
    internals: list[_InternalVar]
    trace_vars: list[str]


def _build_harness(
    source_code: str,
    inputs: dict[str, IOVarSpec] | None,
    outputs: dict[str, IOVarSpec] | None,
    stimulus: list[StimulusEvent] | None,
) -> _HarnessPlan:
    inputs = dict(inputs or {})
    outputs = dict(outputs or {})
    stimulus = list(stimulus or [])

    initial_structure = _parse_structure(source_code)
    blanked = _blank_spans(source_code, initial_structure.config_spans)
    structure = _parse_structure(blanked) if initial_structure.config_spans else initial_structure

    pou = _choose_pou(structure)
    is_fb = pou.kind == "FUNCTION_BLOCK"
    pou_kind = "function_block" if is_fb else "program"
    name_line, name_col = _offset_to_line_col(source_code, pou.name_offset)

    used_upper = {tok.text.upper() for tok in structure.tokens if tok.kind == "ident"}
    scan_var = _unique_ident("__fatgym_scan", used_upper)

    errors: list[Diagnostic] = []

    def add_error(message: str, code: str) -> None:
        errors.append(Diagnostic(severity="error", message=message, code=code, line=name_line, column=name_col))

    def resolve(schema: dict[str, IOVarSpec], direction: str) -> dict[str, _VarDecl]:
        resolved: dict[str, _VarDecl] = {}
        if direction == "input":
            allowed = {"VAR_INPUT", "VAR"} if is_fb else {"VAR_INPUT", "VAR", "VAR_IN_OUT"}
        else:
            allowed = {"VAR_OUTPUT", "VAR"} if is_fb else {"VAR_OUTPUT", "VAR", "VAR_IN_OUT"}
        for key, spec in schema.items():
            decl = pou.vars.get(key.lower())
            if decl is None:
                add_error(f"{direction.capitalize()} '{key}' is not declared in {pou.kind} '{pou.name}'.", "FAT_IO_UNDECLARED")
                continue
            if decl.block not in allowed:
                add_error(
                    f"{direction.capitalize()} '{key}' is declared in {decl.block} of {pou.kind} '{pou.name}'; "
                    f"supported declaration blocks for {direction}s: {', '.join(sorted(allowed))}.",
                    "FAT_IO_DIRECTION",
                )
                continue
            schema_base = _base_type(spec.var_type)
            decl_base = _base_type(decl.type_norm)
            if schema_base not in _ELEMENTARY_SET:
                add_error(
                    f"{direction.capitalize()} '{key}' schema type '{spec.var_type}' is not a supported elementary I/O type.",
                    "FAT_IO_TYPE_UNSUPPORTED",
                )
                continue
            if schema_base != decl_base:
                add_error(
                    f"Type mismatch for {direction} '{key}': schema declares '{spec.var_type}' but {pou.kind} "
                    f"'{pou.name}' declares '{decl.type_text}'.",
                    "FAT_IO_TYPE_MISMATCH",
                )
                continue
            resolved[key] = decl
        return resolved

    input_decls = resolve(inputs, "input")
    output_decls = resolve(outputs, "output")
    if errors:
        raise _HarnessError(errors)

    # ------------------------------------------------------------------ target var naming
    wrapper_program: str | None = None
    wrapper_prefix = pou.name
    input_targets: dict[str, str] = {}
    output_targets: dict[str, str] = {}
    wrapper_input_types: dict[str, str] = {}
    wrapper_output_types: dict[str, str] = {}
    if is_fb:
        wrapper_program = _unique_ident("__FatGymHarness", used_upper)
        wrapper_prefix = wrapper_program
        for key in inputs:
            vname = _unique_ident("__in_" + _sanitize_ident(key), used_upper)
            input_targets[key] = vname
            wrapper_input_types[key] = input_decls[key].type_text
        for key in outputs:
            vname = _unique_ident("__out_" + _sanitize_ident(key), used_upper)
            output_targets[key] = vname
            wrapper_output_types[key] = output_decls[key].type_text
    else:
        input_targets = {key: decl.name for key, decl in input_decls.items()}
        output_targets = {key: decl.name for key, decl in output_decls.items()}

    # ------------------------------------------------------------------ initial + stimulus statements
    initial_statements: list[str] = []
    for key, spec in inputs.items():
        if spec.initial is None:
            continue
        try:
            literal = _st_literal(spec.var_type, spec.initial)
        except _LiteralError as exc:
            add_error(f"Input '{key}' initial value {spec.initial!r}: {exc}", "FAT_IO_LITERAL")
            continue
        initial_statements.append(f"{input_targets[key]} := {literal};")

    stimulus_by_scan: dict[int, list[str]] = {}
    for event_index, event in enumerate(stimulus):
        if not isinstance(event, StimulusEvent):
            event = StimulusEvent.model_validate(event)
        if event.scan < 0:
            add_error(f"Stimulus event #{event_index} has negative scan index {event.scan}.", "FAT_STIM_SCAN")
            continue
        for key, value in event.set_values.items():
            if key not in inputs:
                add_error(
                    f"Stimulus event #{event_index} sets '{key}' at scan {event.scan}, but '{key}' is not in the inputs schema.",
                    "FAT_STIM_UNKNOWN",
                )
                continue
            spec = inputs[key]
            try:
                literal = _st_literal(spec.var_type, value)
            except _LiteralError as exc:
                add_error(f"Stimulus value for '{key}' at scan {event.scan}: {exc}", "FAT_STIM_LITERAL")
                continue
            stimulus_by_scan.setdefault(event.scan, []).append(f"{input_targets[key]} := {literal};")

    if errors:
        raise _HarnessError(errors)

    # ------------------------------------------------------------------ compose harness source
    if not is_fb:
        preamble_lines = [
            "VAR",
            f"    {scan_var} : DINT := 0;",
            "END_VAR",
            "",
            "(* PLC-FAT-Gym auto-generated deterministic stimulus harness: begin *)",
        ]
        if initial_statements:
            # Initial values apply ONLY on scan 0 (before scan-0 stimulus events), never again.
            preamble_lines.append(f"    IF {scan_var} = 0 THEN")
            for stmt in initial_statements:
                preamble_lines.append("        " + stmt)
            preamble_lines.append("    END_IF;")
        for scan_index in sorted(stimulus_by_scan):
            preamble_lines.append(f"    IF {scan_var} = {scan_index} THEN")
            for stmt in stimulus_by_scan[scan_index]:
                preamble_lines.append("        " + stmt)
            preamble_lines.append("    END_IF;")
        preamble_lines.append("(* PLC-FAT-Gym harness: inputs applied above, then candidate logic runs *)")
        preamble_text = "\n".join(preamble_lines) + "\n"
        epilogue_text = (
            f"    {scan_var} := {scan_var} + 1;\n"
            "    (* PLC-FAT-Gym auto-generated deterministic stimulus harness: end *)\n"
        )
        edits = [(pou.body_start, preamble_text), (pou.end_offset, epilogue_text)]
        composed_source, source_map = _compose(blanked, edits)
    else:
        assert wrapper_program is not None
        wrapper_lines = [
            f"PROGRAM {wrapper_program}",
            "VAR",
            f"    {scan_var} : DINT := 0;",
        ]
        # wrapper input vars keep the FB's declared initializer as default (so FB defaults are honoured)
        for key in inputs:
            decl = input_decls[key]
            init_suffix = f" := {decl.initial_text}" if decl.initial_text is not None else ""
            wrapper_lines.append(f"    {input_targets[key]} : {wrapper_input_types[key]}{init_suffix};")
        for key in outputs:
            wrapper_lines.append(f"    {output_targets[key]} : {wrapper_output_types[key]};")
        wrapper_lines.append(f"    fb : {pou.name};")
        wrapper_lines.extend(["END_VAR", ""])
        if initial_statements:
            # Initial values apply ONLY on scan 0 (before scan-0 stimulus events), never again.
            wrapper_lines.append(f"    IF {scan_var} = 0 THEN")
            for stmt in initial_statements:
                wrapper_lines.append("        " + stmt)
            wrapper_lines.append("    END_IF;")
        for scan_index in sorted(stimulus_by_scan):
            wrapper_lines.append(f"    IF {scan_var} = {scan_index} THEN")
            for stmt in stimulus_by_scan[scan_index]:
                wrapper_lines.append("        " + stmt)
            wrapper_lines.append("    END_IF;")
        for key in inputs:
            wrapper_lines.append(f"    fb.{input_decls[key].name} := {input_targets[key]};")
        wrapper_lines.append("    fb();")
        for key in outputs:
            wrapper_lines.append(f"    {output_targets[key]} := fb.{output_decls[key].name};")
        wrapper_lines.append(f"    {scan_var} := {scan_var} + 1;")
        wrapper_lines.append("END_PROGRAM")
        wrapper_text = "\n\n" + "\n".join(wrapper_lines) + "\n"
        composed_source, source_map = _compose(blanked, [(len(blanked), wrapper_text)])

    # ------------------------------------------------------------------ resolved IO + internals
    resolved_inputs: dict[str, _ResolvedIO] = {}
    for key in inputs:
        decl = input_decls[key]
        canonical = f"{wrapper_prefix}.{input_targets[key]}" if is_fb else f"{pou.name}.{decl.name}"
        resolved_inputs[key] = _ResolvedIO(key=key, decl=decl, canonical_name=canonical)

    resolved_outputs: dict[str, _ResolvedIO] = {}
    for key in outputs:
        decl = output_decls[key]
        canonical = f"{wrapper_prefix}.{output_targets[key]}" if is_fb else f"{pou.name}.{decl.name}"
        resolved_outputs[key] = _ResolvedIO(key=key, decl=decl, canonical_name=canonical)

    internals: list[_InternalVar] = []
    if not is_fb:
        io_decl_lowers = {d.name.lower() for d in input_decls.values()} | {
            d.name.lower() for d in output_decls.values()
        }
        seen_canonical: set[str] = set()
        budget = min(16, max(0, MCP_MAX_VARIABLES - len(resolved_inputs) - len(resolved_outputs)))
        for decl in pou.var_order:
            if budget <= 0:
                break
            lower = decl.name.lower()
            if lower in io_decl_lowers or lower == scan_var.lower():
                continue
            if decl.block != "VAR":
                continue
            if _base_type(decl.type_norm) not in _ELEMENTARY_SET:
                continue
            canonical = f"{pou.name}.{decl.name}"
            if canonical in seen_canonical:
                continue
            seen_canonical.add(canonical)
            internals.append(_InternalVar(decl=decl, canonical_name=canonical))
            budget -= 1

    trace_vars: list[str] = []
    seen_trace: set[str] = set()
    for resolved in list(resolved_inputs.values()) + list(resolved_outputs.values()):
        if resolved.canonical_name not in seen_trace:
            seen_trace.add(resolved.canonical_name)
            trace_vars.append(resolved.canonical_name)
    for internal in internals:
        if internal.canonical_name not in seen_trace:
            seen_trace.add(internal.canonical_name)
            trace_vars.append(internal.canonical_name)

    return _HarnessPlan(
        composed_source=composed_source,
        source_map=source_map,
        program_name=pou.name,
        pou_kind=pou_kind,
        scan_var=scan_var,
        inputs=resolved_inputs,
        outputs=resolved_outputs,
        internals=internals,
        trace_vars=trace_vars,
    )


# ---------------------------------------------------------------------------------------------
# stdio MCP JSON-RPC client for ironplcmcp (newline-delimited JSON, protocol 2025-03-26)
# ---------------------------------------------------------------------------------------------


class _McpError(RuntimeError):
    """Generic MCP transport / protocol failure."""


class _McpTimeout(_McpError):
    """MCP call exceeded its time budget (server has been killed and will be restarted)."""


def _serialized(method: Any) -> Any:
    """Serialize a method on an object owning a re-entrant ``self._lock``."""

    @functools.wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class _McpClient:
    def __init__(self, executable: str, workdir: str):
        self._exe = executable
        self._workdir = workdir
        # A single stdio pipe + a single response queue serve every RPC. Serialize
        # requests so ids, the queue and kill()/restart cannot interleave.
        self._lock = threading.RLock()
        self.proc: subprocess.Popen[bytes] | None = None
        self._q: "queue.Queue[bytes | None]" = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._next_id = 0
        self._initialized = False

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None and self._initialized

    def _stderr_suffix(self) -> str:
        tail = [line for line in self._stderr_tail if line][-5:]
        return (" | stderr: " + " // ".join(tail)) if tail else ""

    @_serialized
    def ensure_started(self, timeout: float = 15.0) -> None:
        if self.alive:
            return
        self.kill()
        popen_kwargs: dict[str, Any] = {}
        if os.name == "nt":
            popen_kwargs["creationflags"] = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            popen_kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(
                [self._exe],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=self._workdir,
                env=_child_environment(self._workdir),
                **popen_kwargs,
            )
        except OSError as exc:
            raise _McpError(f"Failed to launch IronPLC MCP server '{self._exe}': {exc}") from exc
        self.proc = proc
        q: "queue.Queue[bytes | None]" = queue.Queue(maxsize=MAX_MCP_QUEUE_ITEMS)
        self._q = q
        stderr_tail = self._stderr_tail

        def pump_stdout(p: subprocess.Popen[bytes], target: "queue.Queue[bytes | None]") -> None:
            terminal: bytes | None = None
            try:
                if p.stdout is not None:
                    while True:
                        raw_line = p.stdout.readline(MAX_MCP_LINE_BYTES + 1)
                        if not raw_line:
                            break
                        if len(raw_line) > MAX_MCP_LINE_BYTES:
                            terminal = _MCP_LINE_TOO_LONG
                            break
                        target.put(raw_line)
            except Exception:
                pass
            finally:
                target.put(terminal)

        def pump_stderr(p: subprocess.Popen[bytes]) -> None:
            try:
                if p.stderr is not None:
                    for raw_line in p.stderr:
                        text = raw_line.decode("utf-8", "replace").strip()
                        if text:
                            stderr_tail.append(text)
            except Exception:
                pass

        threading.Thread(target=pump_stdout, args=(proc, q), daemon=True, name="ironplc-mcp-stdout").start()
        threading.Thread(target=pump_stderr, args=(proc,), daemon=True, name="ironplc-mcp-stderr").start()
        self._initialized = False
        resp = self._rpc(
            "initialize",
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "plc-fat-gym", "version": PACKAGE_VERSION},
            },
            timeout=timeout,
        )
        if "error" in resp:
            self.kill()
            raise _McpError(f"MCP initialize failed: {resp['error']}")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self._initialized = True

    def _send(self, message: dict[str, Any]) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            raise _McpError("IronPLC MCP server is not running" + self._stderr_suffix())
        data = (json.dumps(message, separators=(",", ":")) + "\n").encode("utf-8")
        try:
            proc.stdin.write(data)
            proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            self.kill()
            raise _McpError(f"IronPLC MCP server stdin closed: {exc}" + self._stderr_suffix()) from exc

    @_serialized
    def _rpc(self, method: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> dict[str, Any]:
        self._next_id += 1
        request_id = self._next_id
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        q = self._q
        deadline = time.monotonic() + max(0.05, float(timeout))
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                suffix = self._stderr_suffix()
                self.kill()
                raise _McpTimeout(f"Timed out waiting for IronPLC MCP response to '{method}' after {timeout:.1f}s{suffix}")
            try:
                raw = q.get(timeout=remaining)
            except queue.Empty:
                suffix = self._stderr_suffix()
                self.kill()
                raise _McpTimeout(f"Timed out waiting for IronPLC MCP response to '{method}' after {timeout:.1f}s{suffix}") from None
            if raw == _MCP_LINE_TOO_LONG:
                self.kill()
                raise _McpError(
                    f"IronPLC MCP response line exceeded the {MAX_MCP_LINE_BYTES}-byte limit "
                    f"while waiting for '{method}'"
                )
            if raw is None:
                suffix = self._stderr_suffix()
                self.kill()
                raise _McpError(f"IronPLC MCP server closed stdout while waiting for '{method}'{suffix}")
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and obj.get("id") == request_id:
                return obj
            # notifications or unrelated responses are ignored

    @_serialized
    def call_tool(self, name: str, arguments: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        if not self.alive:
            self.ensure_started(timeout=min(max(timeout, 5.0), 20.0))
        resp = self._rpc("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if "error" in resp:
            raise _McpError(f"MCP tool '{name}' error: {resp['error']}")
        result = resp.get("result") or {}
        is_error = bool(result.get("isError", False))
        texts = [
            c.get("text", "")
            for c in (result.get("content") or [])
            if isinstance(c, dict) and c.get("type") == "text"
        ]
        text = "\n".join(t for t in texts if isinstance(t, str)).strip()
        if not text:
            raise _McpError(f"MCP tool '{name}' returned no text content" + self._stderr_suffix())
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise _McpError(f"MCP tool '{name}' returned non-JSON text (isError={is_error}): {text[:300]}") from exc
        if is_error:
            raise _McpError(f"MCP tool '{name}' failed: {text[:300]}")
        if not isinstance(parsed, dict):
            raise _McpError(f"MCP tool '{name}' returned unexpected JSON payload type {type(parsed).__name__}")
        return parsed

    @_serialized
    def kill(self) -> None:
        proc = self.proc
        self.proc = None
        self._initialized = False
        if proc is None:
            return
        try:
            if proc.stdin is not None:
                proc.stdin.close()
        except Exception:
            pass
        if os.name == "nt":
            # taskkill /T is needed because terminate() only signals the direct
            # child; the IronPLC server may have started worker processes.
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=5.0,
                )
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=5.0)
            except Exception:
                pass
        else:
            # start_new_session=True made proc.pid its own process-group id.
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        # Draining the bounded queue unblocks a pump thread that was waiting
        # for capacity; closing both pipes then makes the pumps reach EOF.
        q = self._q
        while True:
            try:
                q.get_nowait()
            except queue.Empty:
                break
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass


# ---------------------------------------------------------------------------------------------
# IronPLC backend adapter
# ---------------------------------------------------------------------------------------------


class IronPLCBackend(BackendAdapter):
    """Backend adapter driving the real IronPLC compiler + VM through ironplcmcp.

    Parameters
    ----------
    dialect:
        IronPLC dialect name (``iec61131-3-ed2`` default, ``iec61131-3-ed3``, ``rusty``,
        ``codesys``, ``twincat``).  May also be set through ``PLC_FAT_GYM_DIALECT``.
    ironplc_dir:
        Optional explicit directory containing the IronPLC binaries (or a root with ``bin/``);
        defaults to env ``PLC_FAT_GYM_IRONPLC_DIR`` -> project ``.tools/ironplc`` -> PATH -> ...
    """

    def __init__(
        self,
        *,
        dialect: str | None = None,
        ironplc_dir: str | os.PathLike[str] | None = None,
    ):
        chosen = (dialect or os.environ.get("PLC_FAT_GYM_DIALECT") or DEFAULT_DIALECT).strip().lower()
        if chosen not in SUPPORTED_DIALECTS:
            raise ValueError(f"Unsupported IronPLC dialect '{chosen}'. Supported: {', '.join(SUPPORTED_DIALECTS)}")
        self._dialect = chosen
        self._discovery = discover_ironplc(ironplc_dir)
        self._lock = threading.RLock()
        self._client: _McpClient | None = None
        self._last_trace: list[ScanTraceRow] = []
        self._container_ids: list[str] = []
        self._temp_dirs: list[str] = []
        self._workdir: str | None = None

    # ------------------------------------------------------------------ resource helpers
    def _unavailable_message(self) -> str:
        return (
            "IronPLC toolchain not found (ironplcc + ironplcmcp required). Checked "
            "PLC_FAT_GYM_IRONPLC_DIR, project .tools/ironplc/bin, PATH, and "
            "%LOCALAPPDATA%\\Programs\\IronPLC Compiler\\bin."
        )

    def _ensure_workdir(self) -> str:
        if self._workdir is None or not Path(self._workdir).is_dir():
            self._workdir = tempfile.mkdtemp(prefix="plc-fat-gym-ironplc-")
            self._temp_dirs.append(self._workdir)
        return self._workdir

    def _ensure_client(self) -> _McpClient:
        if self._client is None:
            mcp_path = self._discovery.binaries.get("ironplcmcp")
            if not mcp_path:
                raise _McpError("ironplcmcp binary is not available")
            self._client = _McpClient(mcp_path, self._ensure_workdir())
        return self._client

    def _call_tool(self, name: str, arguments: dict[str, Any], timeout: float = 15.0) -> dict[str, Any]:
        client = self._ensure_client()
        return client.call_tool(name, arguments, timeout=timeout)

    def _drop_container(self, container_id: str) -> None:
        client = self._client
        if client is None or not client.alive:
            return
        try:
            client.call_tool("container_drop", {"container_id": container_id}, timeout=5.0)
        except Exception:
            pass

    # ------------------------------------------------------------------ capabilities
    @_serialized
    def capabilities(self) -> BackendCapabilities:
        d = self._discovery
        base: dict[str, Any] = {
            "backend_name": BACKEND_NAME,
            "backend_version": d.version,
            "available": d.available,
            "binary_paths": dict(d.binaries),
            "dialect": self._dialect,
        }
        if not d.available:
            return BackendCapabilities(
                **base,
                stimulus_mode=StimulusMode.UNSUPPORTED,
                unsupported_features=[
                    "IronPLC toolchain not found: ironplcc + ironplcmcp are required; no validation, "
                    "compilation, execution or stimulus capability is available.",
                ],
                notes=[
                    "Deploy the official IronPLC Windows x86_64 release silently into .tools/ironplc "
                    "(NSIS: /S /D=<dir>) or point PLC_FAT_GYM_IRONPLC_DIR at the installation root.",
                ],
            )
        return BackendCapabilities(
            **base,
            supports_validation=True,
            supports_compilation=True,
            supports_explicit_scan_interval=True,
            supports_simulated_time=True,
            supports_deterministic_stimulus=True,
            supports_interactive_step_ipc=False,
            supports_continuous_state=True,
            supports_per_scan_trace=True,
            stimulus_mode=StimulusMode.COMPILED_IEC_HARNESS,
            supported_types=list(SUPPORTED_TYPES),
            supported_standard_fbs=list(SUPPORTED_STANDARD_FBS),
            unsupported_features=[
                "interactive_step_ipc: no external per-scan variable injection API (ironplcmcp `run` rejects "
                "`stimuli` as not yet implemented; ironplcvmd refuses setVariable/pause/evaluate); deterministic "
                "stimulus is delivered through a compiled IEC 61131-3 harness instead.",
                "MCP run ceilings that cannot be loosened: max 1000 trace samples (scans) per execute(), "
                "max 64 traced variables, max 60000 ms simulated duration, max 5000 ms wall-clock.",
                "FUNCTION_BLOCK candidates that internally instantiate function blocks (e.g. TON/CTU inside an "
                "FB) hit IronPLC 0.241.0 codegen P9999; use PROGRAM candidates for stateful timer/counter logic.",
                "Cross-program hierarchical variable access (e.g. `other_inst.Start := TRUE`) is rejected (P4007).",
                "Composite TIME literals like T#1s500ms are rejected by the IronPLC parser; use single-unit "
                "T#1500ms or T#1s.",
                "`ironplcvm run --scans` uses wall-clock time and only dumps final variables; per-scan simulated "
                "tracing is provided by ironplcmcp `run`.",
                "Strict IEC 61131-3 ed2 dialect by default: C-style comments, top-level VAR_GLOBAL, REF_TO and "
                "FB inheritance are dialect-dependent and may require --dialect iec61131-3-ed3 or another "
                "dialect flag. All types listed in supported_types were probed as accepted with "
                "ironplcmcp check under the default dialect (IronPLC 0.241.0).",
            ],
            notes=[
                f"Real IronPLC v{d.version} toolchain deployed under .tools/ironplc/bin "
                "(ironplcc, ironplcvm, ironplcmcp, ironplcvmd + compatibility libraries resources/libs).",
                "validate() uses ironplcmcp `check` (parser + full semantic analysis); compile() uses "
                "ironplcmcp `compile` (real bytecode container .iplc artifact); execute() uses ironplcmcp "
                "`run` in simulated time.",
                "Candidate CONFIGURATION blocks are blanked before harness compilation so the synthesized "
                "freewheeling task can run at any execute()-requested scan_interval_ms via "
                "`freewheeling_interval_ms`.",
                "Deterministic stimulus harness: candidate PROGRAM logic stays untouched; a "
                "__fatgym_scan : DINT variable, input initial-value assignments, per-scan `IF __fatgym_scan = k` "
                "input assignments before the body and a scan increment after the body are inserted. Inputs "
                "persist until changed; outputs are sampled at end of scan by the MCP every_cycle trace.",
                "Trace timestamps are simulated ms: scan k -> timestamp_ms = k * scan_interval_ms (200 scans at "
                "10 ms -> 20 rows 0..190 ms, wall clock < 0.01 s). TON(PT:=T#50ms) asserted Q on the 5th 10 ms "
                "scan after IN became TRUE (verified directly against the VM).",
                "ScanTraceRow.internals reports elementary plain VAR variables of the candidate PROGRAM "
                "(up to 16) sampled at end of scan. FUNCTION_BLOCK wrapper candidates have no internals.",
                "Compiler diagnostics on candidate code are mapped back to original source line/column through "
                "the composed-source map; diagnostics on injected harness lines carry line=None.",
            ],
        )

    # ------------------------------------------------------------------ validate
    @_serialized
    def validate(
        self,
        source_code: str,
        inputs: dict[str, IOVarSpec] | None = None,
        outputs: dict[str, IOVarSpec] | None = None,
    ) -> ValidationResult:
        version = self._discovery.version
        if not self._discovery.available:
            return ValidationResult(
                ok=False,
                backend_name=BACKEND_NAME,
                backend_version=version,
                diagnostics=[Diagnostic(severity="error", message=self._unavailable_message(), code="IRONPLC_NOT_FOUND")],
            )
        check_args = {
            "sources": [{"name": "candidate.st", "content": source_code}],
            "options": {"dialect": self._dialect},
        }
        try:
            raw = self._call_tool("check", check_args, timeout=20.0)
        except _McpTimeout as exc:
            return ValidationResult(
                ok=False,
                backend_name=BACKEND_NAME,
                backend_version=version,
                diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_TIMEOUT")],
            )
        except _McpError as exc:
            return ValidationResult(
                ok=False,
                backend_name=BACKEND_NAME,
                backend_version=version,
                diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_ERROR")],
            )

        diagnostics = _convert_diagnostics(raw.get("diagnostics", []), source_code)
        ok = bool(raw.get("ok")) and not any(d.severity == "error" for d in diagnostics)

        if ok and (inputs is not None or outputs is not None):
            try:
                plan = _build_harness(source_code, inputs, outputs, None)
            except _HarnessError as exc:
                return ValidationResult(
                    ok=False,
                    backend_name=BACKEND_NAME,
                    backend_version=version,
                    diagnostics=list(exc.diagnostics),
                )
            harness_args = {
                "sources": [{"name": "candidate.st", "content": plan.composed_source}],
                "options": {"dialect": self._dialect},
            }
            try:
                harness_res = self._call_tool("check", harness_args, timeout=20.0)
            except _McpTimeout as exc:
                return ValidationResult(
                    ok=False,
                    backend_name=BACKEND_NAME,
                    backend_version=version,
                    diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_TIMEOUT")],
                )
            except _McpError as exc:
                return ValidationResult(
                    ok=False,
                    backend_name=BACKEND_NAME,
                    backend_version=version,
                    diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_ERROR")],
                )
            harness_diags = _convert_diagnostics(harness_res.get("diagnostics", []), source_code, plan.source_map)
            diagnostics.extend(harness_diags)
            ok = bool(harness_res.get("ok")) and not any(d.severity == "error" for d in diagnostics)

        return ValidationResult(
            ok=ok, backend_name=BACKEND_NAME, backend_version=version, diagnostics=diagnostics
        )

    # ------------------------------------------------------------------ compile
    @_serialized
    def compile(
        self,
        source_code: str,
        program_id: str = "candidate",
        inputs: dict[str, IOVarSpec] | None = None,
        outputs: dict[str, IOVarSpec] | None = None,
    ) -> CompiledProgram:
        version = self._discovery.version
        source_sha256 = hashlib.sha256(source_code.encode("utf-8")).hexdigest()

        def fail(diagnostics: list[Diagnostic]) -> CompiledProgram:
            return CompiledProgram(
                ok=False,
                program_id=program_id,
                program_name=None,
                source_code=source_code,
                source_sha256=source_sha256,
                backend_name=BACKEND_NAME,
                backend_version=version,
                diagnostics=diagnostics,
            )

        if not self._discovery.available:
            return fail([Diagnostic(severity="error", message=self._unavailable_message(), code="IRONPLC_NOT_FOUND")])
        try:
            plan = _build_harness(source_code, inputs, outputs, None)
        except _HarnessError as exc:
            return fail(list(exc.diagnostics))

        source_name = _sanitize_ident(program_id) or "candidate"
        compile_args = {
            "sources": [{"name": f"{source_name}.st", "content": plan.composed_source}],
            "options": {"dialect": self._dialect},
            "include_bytes": True,
        }
        try:
            resp = self._call_tool("compile", compile_args, timeout=30.0)
        except _McpTimeout as exc:
            return fail([Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_TIMEOUT")])
        except _McpError as exc:
            return fail([Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_ERROR")])

        diagnostics = _convert_diagnostics(resp.get("diagnostics", []), source_code, plan.source_map)
        if not resp.get("ok") or any(d.severity == "error" for d in diagnostics):
            if not diagnostics:
                diagnostics = [
                    Diagnostic(
                        severity="error",
                        message="IronPLC compile failed without diagnostics.",
                        code="IRONPLC_COMPILE_FAILED",
                    )
                ]
            return fail(diagnostics)

        container_id = resp.get("container_id")
        container_id_str = container_id if isinstance(container_id, str) and container_id else None
        if container_id_str is not None:
            self._container_ids.append(container_id_str)
            while len(self._container_ids) > MAX_MCP_RETAINED_CONTAINERS:
                oldest = self._container_ids.pop(0)
                self._drop_container(oldest)

        artifact_path: str | None = None
        container_b64 = resp.get("container_base64")
        if isinstance(container_b64, str) and container_b64:
            try:
                artifacts_dir = Path(self._ensure_workdir()) / "artifacts"
                artifacts_dir.mkdir(parents=True, exist_ok=True)
                container_bytes = base64.b64decode(container_b64)
                digest = hashlib.sha256(container_bytes).hexdigest()[:12]
                artifact = artifacts_dir / f"{source_name}_{digest}.iplc"
                artifact.write_bytes(container_bytes)
                artifact_path = str(artifact)
            except Exception:
                artifact_path = None

        metadata: dict[str, Any] = {
            "dialect": self._dialect,
            "program_name": plan.program_name,
            "pou_kind": plan.pou_kind,
            "scan_var": plan.scan_var,
            "tasks": resp.get("tasks", []),
            "programs": resp.get("programs", []),
            "trace_variables": list(plan.trace_vars),
            "inputs": {
                key: {
                    "declared_name": io.decl.name,
                    "type": io.decl.type_text,
                    "canonical": io.canonical_name,
                }
                for key, io in plan.inputs.items()
            },
            "outputs": {
                key: {
                    "declared_name": io.decl.name,
                    "type": io.decl.type_text,
                    "canonical": io.canonical_name,
                }
                for key, io in plan.outputs.items()
            },
            "internals": [
                {"name": iv.decl.name, "type": iv.decl.type_text, "canonical": iv.canonical_name}
                for iv in plan.internals
            ],
            "composed_source": plan.composed_source,
        }
        return CompiledProgram(
            ok=True,
            program_id=program_id,
            program_name=plan.program_name,
            source_code=source_code,
            source_sha256=source_sha256,
            backend_name=BACKEND_NAME,
            backend_version=version,
            artifact_path=artifact_path,
            container_id=container_id_str,
            diagnostics=diagnostics,
            metadata=metadata,
        )

    # ------------------------------------------------------------------ reset
    @_serialized
    def reset(self) -> None:
        self._last_trace = []
        client = self._client
        if client is not None and client.alive and self._container_ids:
            for container_id in list(self._container_ids):
                self._drop_container(container_id)
        self._container_ids = []

    # ------------------------------------------------------------------ execute
    @_serialized
    def execute(self, compiled: CompiledProgram, request: ExecutionRequest) -> BackendExecutionResult:
        version = self._discovery.version
        interval = request.scan_interval_ms

        def make(
            status: str,
            reason: str,
            *,
            completed: int = 0,
            trace: list[ScanTraceRow] | None = None,
            diagnostics: list[Diagnostic] | None = None,
            truncated: bool = False,
        ) -> BackendExecutionResult:
            return BackendExecutionResult(
                status=status,  # type: ignore[arg-type]
                termination_reason=reason,
                backend_name=BACKEND_NAME,
                backend_version=version,
                scan_interval_ms=interval,
                completed_scans=completed,
                trace=trace or [],
                diagnostics=diagnostics or [],
                truncated=truncated,
            )

        self._last_trace = []

        if not compiled.ok:
            return make("COMPILE_ERROR", "compile_failed", diagnostics=list(compiled.diagnostics))
        if not self._discovery.available:
            return make(
                "UNSUPPORTED",
                "backend_unavailable",
                diagnostics=[Diagnostic(severity="error", message=self._unavailable_message(), code="IRONPLC_NOT_FOUND")],
            )

        # ---- request sanity -------------------------------------------------------------
        if request.total_scans < 0:
            return make(
                "RUNTIME_ERROR",
                "invalid_request",
                diagnostics=[Diagnostic(severity="error", message="total_scans must be >= 0.", code="FAT_REQ_001")],
            )
        if request.scan_interval_ms <= 0:
            return make(
                "RUNTIME_ERROR",
                "invalid_request",
                diagnostics=[Diagnostic(severity="error", message="scan_interval_ms must be a positive integer.", code="FAT_REQ_002")],
            )
        if request.timeout_seconds <= 0:
            return make(
                "RUNTIME_ERROR",
                "invalid_request",
                diagnostics=[Diagnostic(severity="error", message="timeout_seconds must be > 0.", code="FAT_REQ_003")],
            )
        if request.total_scans == 0:
            return make("OK", "completed", completed=0, trace=[], diagnostics=[])

        duration_ms = request.total_scans * request.scan_interval_ms
        if request.total_scans > MCP_MAX_SAMPLES:
            return make(
                "UNSUPPORTED",
                "scan_limit_exceeded",
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        message=(
                            f"IronPLC MCP run trace sample cap is {MCP_MAX_SAMPLES} scans per execute() "
                            f"(requested {request.total_scans})."
                        ),
                        code="IRONPLC_LIMIT_SCANS",
                    )
                ],
            )
        if duration_ms > MCP_MAX_DURATION_MS:
            return make(
                "UNSUPPORTED",
                "duration_limit_exceeded",
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        message=(
                            f"IronPLC MCP run simulated duration cap is {MCP_MAX_DURATION_MS} ms "
                            f"(requested {duration_ms} ms)."
                        ),
                        code="IRONPLC_LIMIT_DURATION",
                    )
                ],
            )

        # ---- build the deterministic stimulus harness -----------------------------------
        try:
            plan = _build_harness(compiled.source_code, request.inputs, request.outputs, request.stimulus)
        except _HarnessError as exc:
            return make("COMPILE_ERROR", "harness_error", diagnostics=list(exc.diagnostics))

        if len(plan.trace_vars) > MCP_MAX_VARIABLES:
            return make(
                "UNSUPPORTED",
                "variable_limit_exceeded",
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        message=(
                            f"Trace set has {len(plan.trace_vars)} variables; IronPLC MCP run allows at most "
                            f"{MCP_MAX_VARIABLES}."
                        ),
                        code="IRONPLC_LIMIT_VARIABLES",
                    )
                ],
            )

        source_name = _sanitize_ident(compiled.program_id) or "candidate"
        compile_args = {
            "sources": [{"name": f"{source_name}.st", "content": plan.composed_source}],
            "options": {"dialect": self._dialect},
            "include_bytes": False,
        }
        try:
            cresp = self._call_tool(
                "compile", compile_args, timeout=max(10.0, min(float(request.timeout_seconds), 30.0))
            )
        except _McpTimeout as exc:
            return make(
                "TIMEOUT",
                "timeout",
                diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_TIMEOUT")],
            )
        except _McpError as exc:
            return make(
                "RUNTIME_ERROR",
                "mcp_error",
                diagnostics=[Diagnostic(severity="error", message=str(exc), code="IRONPLC_MCP_ERROR")],
            )

        if not cresp.get("ok"):
            diags = _convert_diagnostics(cresp.get("diagnostics", []), compiled.source_code, plan.source_map)
            if not diags:
                diags = [
                    Diagnostic(
                        severity="error",
                        message="IronPLC compile of the stimulus harness failed without diagnostics.",
                        code="IRONPLC_COMPILE_FAILED",
                    )
                ]
            return make("COMPILE_ERROR", "compile_error", diagnostics=diags)

        container_id = cresp.get("container_id")
        if not isinstance(container_id, str) or not container_id:
            return make(
                "RUNTIME_ERROR",
                "mcp_error",
                diagnostics=[
                    Diagnostic(
                        severity="error",
                        message="IronPLC compile returned no container_id.",
                        code="IRONPLC_NO_CONTAINER",
                    )
                ],
            )

        # ---- execute in the real VM (simulated time, per-scan every_cycle trace) --------
        timeout_clamped = request.timeout_seconds * 1000.0 > MCP_MAX_WALL_CLOCK_MS
        wall_ms = max(1, min(MCP_MAX_WALL_CLOCK_MS, int(request.timeout_seconds * 1000.0)))
        run_args = {
            "container_id": container_id,
            "duration_ms": duration_ms,
            "freewheeling_interval_ms": request.scan_interval_ms,
            "variables": list(plan.trace_vars),
            "trace_outputs": False,
            "limits": {"max_wall_clock_ms": wall_ms},
        }
        rresp: dict[str, Any] | None = None
        run_failure: tuple[str, str, str] | None = None  # (status, code, message)
        try:
            rresp = self._call_tool("run", run_args, timeout=float(request.timeout_seconds) + 3.0)
        except _McpTimeout as exc:
            run_failure = ("TIMEOUT", "IRONPLC_MCP_TIMEOUT", str(exc))
        except _McpError as exc:
            run_failure = ("RUNTIME_ERROR", "IRONPLC_MCP_ERROR", str(exc))
        finally:
            self._drop_container(container_id)

        if run_failure is not None:
            status, code, message = run_failure
            return make(
                status,  # type: ignore[arg-type]
                "timeout" if status == "TIMEOUT" else "mcp_error",
                diagnostics=[Diagnostic(severity="error", message=message, code=code)],
            )
        assert rresp is not None

        reason_raw = str(rresp.get("terminated_reason", "error"))
        summary = rresp.get("summary") if isinstance(rresp.get("summary"), dict) else {}
        trace_raw = rresp.get("trace") or []
        runtime_diags = _convert_diagnostics(rresp.get("diagnostics", []))
        if timeout_clamped:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=(
                        f"timeout_seconds={request.timeout_seconds} exceeds the IronPLC MCP wall-clock cap; "
                        f"clamped to {MCP_MAX_WALL_CLOCK_MS} ms."
                    ),
                    code="IRONPLC_TIMEOUT_CLAMPED",
                )
            )

        rows: list[ScanTraceRow] = []
        invalid_rows = 0
        time_fallbacks = 0
        out_of_range_scans = 0
        duplicate_scans = 0
        seen_scans: set[int] = set()
        for row_index, row in enumerate(trace_raw):
            if not isinstance(row, dict):
                invalid_rows += 1
                continue
            time_ms_raw = row.get("time_ms", row_index * request.scan_interval_ms)
            try:
                time_ms = int(time_ms_raw)
            except (TypeError, ValueError):
                time_ms = row_index * request.scan_interval_ms
                time_fallbacks += 1
            scan = int(round(time_ms / request.scan_interval_ms)) if request.scan_interval_ms else row_index
            # Deterministic scan-index rule: rows outside [0, total_scans) are dropped,
            # duplicate scan indices keep the first row (matching evaluate_case), and
            # both anomalies are reported as warnings instead of silently reshaping data.
            if scan < 0 or scan >= request.total_scans:
                out_of_range_scans += 1
                continue
            if scan in seen_scans:
                duplicate_scans += 1
                continue
            seen_scans.add(scan)
            values = row.get("variables") if isinstance(row.get("variables"), dict) else {}

            inputs_row = {
                key: _convert_trace_value(spec.var_type, values.get(plan.inputs[key].canonical_name))
                for key, spec in request.inputs.items()
                if key in plan.inputs
            }
            outputs_row = {
                key: _convert_trace_value(spec.var_type, values.get(plan.outputs[key].canonical_name))
                for key, spec in request.outputs.items()
                if key in plan.outputs
            }
            internals_row = {
                iv.decl.name: _convert_trace_value(iv.decl.type_text, values.get(iv.canonical_name))
                for iv in plan.internals
            }
            rows.append(
                ScanTraceRow(
                    scan=scan,
                    timestamp_ms=time_ms,
                    inputs=inputs_row,
                    outputs=outputs_row,
                    internals=internals_row,
                )
            )
        rows.sort(key=lambda r: (r.scan, r.timestamp_ms))
        if invalid_rows:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=f"Dropped {invalid_rows} non-object IronPLC trace row(s).",
                    code="IRONPLC_TRACE_ROW_INVALID",
                )
            )
        if time_fallbacks:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=(
                        f"{time_fallbacks} IronPLC trace row(s) had no integer time_ms; "
                        "used row_index * scan_interval_ms instead."
                    ),
                    code="IRONPLC_TRACE_TIME_FALLBACK",
                )
            )
        if out_of_range_scans:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=(
                        f"Dropped {out_of_range_scans} trace row(s) whose scan index fell outside "
                        f"[0, {request.total_scans})."
                    ),
                    code="IRONPLC_TRACE_SCAN_OUT_OF_RANGE",
                )
            )
        if duplicate_scans:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=(
                        f"Dropped {duplicate_scans} trace row(s) with a duplicate scan index "
                        "(first row per scan kept)."
                    ),
                    code="IRONPLC_TRACE_DUPLICATE_SCAN",
                )
            )

        completed = 0
        completed_cycles = summary.get("completed_cycles")
        if isinstance(completed_cycles, dict):
            for value in completed_cycles.values():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    completed += int(value)
        if completed == 0 and rows:
            completed = len(rows)

        ok = bool(rresp.get("ok"))
        if ok and reason_raw == "completed":
            status = "OK"
        elif reason_raw == "wall_clock":
            status = "TIMEOUT"
        else:
            status = "RUNTIME_ERROR"
            if not runtime_diags:
                runtime_diags.append(
                    Diagnostic(
                        severity="error",
                        message=f"IronPLC VM run terminated with reason '{reason_raw}'.",
                        code="IRONPLC_RUN_FAILED",
                    )
                )

        # Truncated / incomplete traces are never a successful, assertion-clean run:
        # flag them so the assertion layer turns the case into ERROR (non-ACCEPTED).
        truncated = bool(rresp.get("truncated"))
        if truncated:
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=f"IronPLC MCP trace truncated at sample cap ({len(rows)} rows).",
                    code="IRONPLC_TRACE_TRUNCATED",
                )
            )
        elif status == "OK" and len(rows) < request.total_scans:
            truncated = True
            runtime_diags.append(
                Diagnostic(
                    severity="warning",
                    message=(
                        f"IronPLC trace is incomplete: {len(rows)} row(s) for "
                        f"{request.total_scans} requested scan(s)."
                    ),
                    code="IRONPLC_TRACE_INCOMPLETE",
                )
            )

        self._last_trace = rows
        termination_reason = reason_raw or ("completed" if ok else "error")
        return make(
            status,  # type: ignore[arg-type]
            termination_reason,
            completed=completed,
            trace=rows,
            diagnostics=runtime_diags,
            truncated=truncated,
        )

    # ------------------------------------------------------------------ read_trace
    @_serialized
    def read_trace(self, start_scan: int = 0, end_scan: int | None = None) -> list[ScanTraceRow]:
        """Return copies of trace rows from the last execute() in half-open range [start, end)."""
        lower = max(0, int(start_scan))
        upper = None if end_scan is None else int(end_scan)
        if upper is not None and upper <= lower:
            return []
        return [
            row.model_copy(deep=True)
            for row in self._last_trace
            if row.scan >= lower and (upper is None or row.scan < upper)
        ]

    # ------------------------------------------------------------------ close
    @_serialized
    def close(self) -> None:
        client = self._client
        self._client = None
        if client is not None:
            try:
                client.kill()
            except Exception:
                pass
        self._container_ids = []
        self._last_trace = []
        for directory in self._temp_dirs:
            shutil.rmtree(directory, ignore_errors=True)
        self._temp_dirs = []
        self._workdir = None

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


__all__ = [
    "BACKEND_NAME",
    "DEFAULT_DIALECT",
    "SUPPORTED_DIALECTS",
    "SUPPORTED_TYPES",
    "SUPPORTED_STANDARD_FBS",
    "MCP_MAX_SAMPLES",
    "MCP_MAX_VARIABLES",
    "MCP_MAX_DURATION_MS",
    "MCP_MAX_WALL_CLOCK_MS",
    "IronPLCBackend",
    "IronPlcDiscovery",
    "discover_ironplc",
]
