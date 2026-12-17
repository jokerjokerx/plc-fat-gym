"""Sandbox helpers, execution limits and isolated run sessions.

Everything the bench materialises on disk must stay inside a per-run
temporary directory.  The validators here are the single choke point for
file names, identifiers, relative paths and candidate source sizes.
"""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    }
)

_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,255}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_PATH_SPLIT_RE = re.compile(r"[\\/]+")
# Windows absolute forms are rejected on every platform so sandbox validation
# does not depend on the host OS (the validators already reject reserved
# Windows device names on POSIX too).
_WINDOWS_ABSOLUTE_RE = re.compile(r"^(?:[A-Za-z]:|\\\\)")


class SandboxViolationError(ValueError):
    """Raised when an identifier, file name or path violates sandbox rules."""


class ExecutionLimits(BaseModel):
    """Hard safety ceilings enforced before / during candidate execution."""

    model_config = ConfigDict(extra="forbid")

    hard_max_scans: int = Field(default=1000, ge=1, le=1000)
    hard_max_duration_ms: int = Field(default=60000, ge=1, le=60000)
    # The IronPLC MCP `run` ceiling is 5,000 ms wall-clock; the engine passes
    # this value straight through as timeout_seconds, so the limit model uses
    # the same cap instead of advertising a 15 s budget the backend cannot honour.
    wall_clock_timeout_s: float = Field(default=5.0, gt=0.0, le=5.0)
    max_trace_bytes: int = Field(default=8 * 1024 * 1024, ge=1024)
    max_source_bytes: int = Field(default=256 * 1024, ge=1024)


def _check_no_control_chars(value: str, label: str) -> None:
    if "\x00" in value:
        raise SandboxViolationError(f"{label} must not contain NUL bytes: {value!r}")
    if _CONTROL_RE.search(value):
        raise SandboxViolationError(f"{label} must not contain control characters: {value!r}")


def validate_safe_identifier(value: str, label: str = "id") -> str:
    """Validate a single safe identifier (program ids, run ids, case ids, ...)."""

    if not isinstance(value, str):
        raise SandboxViolationError(f"{label} must be a string, got {type(value).__name__}")
    if not value:
        raise SandboxViolationError(f"{label} must not be empty")
    _check_no_control_chars(value, label)
    if value == "." or ".." in value:
        raise SandboxViolationError(f"{label} must not contain '.' or '..' path segments: {value!r}")
    if "/" in value or "\\" in value:
        raise SandboxViolationError(f"{label} must not contain path separators: {value!r}")
    if any(ch.isspace() for ch in value):
        raise SandboxViolationError(f"{label} must not contain whitespace: {value!r}")
    if not _SAFE_IDENTIFIER_RE.fullmatch(value):
        raise SandboxViolationError(
            f"{label} contains characters outside [A-Za-z0-9_.-]: {value!r}"
        )
    reserved_stem = value.split(".", 1)[0].strip().upper()
    if value.upper() in WINDOWS_RESERVED_NAMES or reserved_stem in WINDOWS_RESERVED_NAMES:
        raise SandboxViolationError(
            f"{label} uses reserved Windows device name {reserved_stem!r}: {value!r}"
        )
    return value


def validate_safe_filename(filename: str) -> str:
    """Validate a single-level safe file name (no directory components)."""

    if not isinstance(filename, str):
        raise SandboxViolationError(f"filename must be a string, got {type(filename).__name__}")
    if not filename:
        raise SandboxViolationError("filename must not be empty")
    _check_no_control_chars(filename, "filename")
    if "/" in filename or "\\" in filename:
        raise SandboxViolationError(f"filename must not contain path separators: {filename!r}")
    if ".." in filename:
        raise SandboxViolationError(f"filename must not contain '..': {filename!r}")
    if len(filename) > 256:
        raise SandboxViolationError(
            f"filename must be at most 256 characters, got {len(filename)}"
        )
    if not _SAFE_FILENAME_RE.fullmatch(filename):
        raise SandboxViolationError(
            "filename must match ^[A-Za-z0-9][A-Za-z0-9_.-]{0,255}$: "
            f"{filename!r}"
        )
    stem = filename.split(".", 1)[0].strip().upper()
    if stem in WINDOWS_RESERVED_NAMES:
        raise SandboxViolationError(
            f"filename uses reserved Windows device name {stem!r}: {filename!r}"
        )
    return filename


def resolve_within_root(root: Path, rel_path: str | Path) -> Path:
    """Resolve ``rel_path`` under ``root`` and refuse any escape from it."""

    if not isinstance(root, (str, Path)):
        raise SandboxViolationError(f"root must be a path, got {type(root).__name__}")
    if not isinstance(rel_path, (str, Path)):
        raise SandboxViolationError(
            f"relative path must be a string or Path, got {type(rel_path).__name__}"
        )

    try:
        root_resolved = Path(root).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise SandboxViolationError(f"cannot resolve sandbox root {root!r}: {exc}") from exc

    raw = str(rel_path)
    if "\x00" in raw:
        raise SandboxViolationError(f"relative path must not contain NUL bytes: {raw!r}")
    if _CONTROL_RE.search(raw):
        raise SandboxViolationError(
            f"relative path must not contain control characters: {raw!r}"
        )
    if raw in {"", ".", ".."}:
        raise SandboxViolationError(f"relative path must name a file inside root: {raw!r}")

    candidate = Path(rel_path)
    if (
        candidate.is_absolute()
        or candidate.anchor
        or candidate.drive
        or _WINDOWS_ABSOLUTE_RE.match(raw)
    ):
        raise SandboxViolationError(f"absolute paths are not allowed: {raw!r}")

    raw_parts = _PATH_SPLIT_RE.split(raw)
    if any(part == ".." for part in raw_parts) or any(part == ".." for part in candidate.parts):
        raise SandboxViolationError(f"relative path must not contain '..': {raw!r}")

    try:
        resolved = (root_resolved / candidate).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise SandboxViolationError(f"cannot resolve path {raw!r}: {exc}") from exc

    if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
        raise SandboxViolationError(
            f"path {raw!r} resolves outside sandbox root {root_resolved}: {resolved}"
        )
    return resolved


def validate_source_size(source_code: str, limits: ExecutionLimits) -> None:
    """Enforce the UTF-8 byte budget and NUL-free requirement for candidate source."""

    if not isinstance(source_code, str):
        raise SandboxViolationError(
            f"source_code must be a string, got {type(source_code).__name__}"
        )
    if "\x00" in source_code:
        raise SandboxViolationError("source_code must not contain NUL bytes")
    if limits is None:
        limits = ExecutionLimits()
    try:
        size = len(source_code.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise SandboxViolationError(f"source_code is not encodable as UTF-8: {exc}") from exc
    if size > limits.max_source_bytes:
        raise SandboxViolationError(
            f"source_code is {size} UTF-8 bytes, exceeding limit "
            f"{limits.max_source_bytes} bytes"
        )


def compute_sha256(text: str) -> str:
    """Return the lowercase SHA-256 hex digest of ``text`` encoded as UTF-8."""

    if not isinstance(text, str):
        raise TypeError(f"compute_sha256 expects str, got {type(text).__name__}")
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RunSession:
    """Context-managed isolated temporary directory for one execution run."""

    def __init__(self) -> None:
        self._root: Path = Path(tempfile.mkdtemp(prefix="plc-fat-gym-")).resolve()
        self._closed = False

    @property
    def root(self) -> Path:
        return self._root

    @property
    def path(self) -> Path:
        return self._root

    @property
    def directory(self) -> Path:
        return self._root

    @property
    def temp_dir(self) -> Path:
        return self._root

    @property
    def tmpdir(self) -> Path:
        return self._root

    @property
    def tempdir(self) -> Path:
        return self._root

    @property
    def workdir(self) -> Path:
        return self._root

    @property
    def base_dir(self) -> Path:
        return self._root

    @property
    def session_dir(self) -> Path:
        return self._root

    @property
    def root_path(self) -> Path:
        return self._root

    @property
    def closed(self) -> bool:
        return self._closed

    def write_isolated_file(self, filename: str, content: str | bytes) -> Path:
        """Write ``content`` to a validated single-level file inside the session."""

        if self._closed:
            raise SandboxViolationError("RunSession is closed; cannot write files")
        safe_name = validate_safe_filename(filename)
        target = resolve_within_root(self._root, safe_name)
        if isinstance(content, bytes):
            target.write_bytes(content)
        elif isinstance(content, str):
            target.write_text(content, encoding="utf-8", newline="")
        else:
            raise TypeError(
                f"content must be str or bytes, got {type(content).__name__}"
            )
        return target

    def close(self) -> None:
        """Remove the isolated directory; safe to call multiple times."""

        if self._closed:
            return
        try:
            shutil.rmtree(self._root, ignore_errors=True)
        except OSError:
            pass
        finally:
            self._closed = True

    def __enter__(self) -> "RunSession":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


__all__ = [
    "WINDOWS_RESERVED_NAMES",
    "ExecutionLimits",
    "RunSession",
    "SandboxViolationError",
    "compute_sha256",
    "resolve_within_root",
    "validate_safe_filename",
    "validate_safe_identifier",
    "validate_source_size",
]
