"""Pure-stdlib ADR-04 Shared Evidence Index adapter for PLC-FAT-Gym."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath, PureWindowsPath

DEFAULT_TOOL_VERSION = "0.1.1"

FORBIDDEN_UNIFIED_KEYS = frozenset(
    {
        "overall_pass",
        "overall_green",
        "combined_green",
        "unified_status",
        "unified_verdict",
        "machine_approved",
        "safety_certified",
    }
)

FORBIDDEN_RAW_SOURCE_KEYS = frozenset(
    {
        "raw_gcode",
        "raw_line",
        "step_content",
        "st_source",
    }
)

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def _validate_artifact_ref(ref: object) -> str:
    if not isinstance(ref, str) or not ref.strip():
        raise ValueError("artifact_ref must be a non-empty string.")
    if "\x00" in ref:
        raise ValueError("artifact_ref contains NUL byte.")
    if ref.startswith(("/", "\\")) or _DRIVE_RE.match(ref):
        raise ValueError(
            f"artifact_ref must be relative/opaque, not absolute/UNC: {ref!r}"
        )
    for pure in (PurePosixPath(ref), PureWindowsPath(ref)):
        if pure.is_absolute() or ".." in pure.parts:
            raise ValueError(
                f"artifact_ref must not contain '..' or be absolute: {ref!r}"
            )
    return ref


def validate_evidence_entry(entry: dict[str, object]) -> dict[str, str]:
    """Validate an ADR-04 ToolEvidenceEntry dictionary fail-closed."""
    if not isinstance(entry, dict):
        raise TypeError("Evidence entry must be a dict.")

    forbidden_unified = FORBIDDEN_UNIFIED_KEYS & set(entry.keys())
    if forbidden_unified:
        raise ValueError(
            f"Forbidden unified-green keys present: {sorted(forbidden_unified)}"
        )

    forbidden_raw = FORBIDDEN_RAW_SOURCE_KEYS & set(entry.keys())
    if forbidden_raw:
        raise ValueError(f"Forbidden raw source keys present: {sorted(forbidden_raw)}")

    required = (
        "tool_name",
        "tool_version",
        "declared_scope",
        "independent_status",
        "artifact_ref",
        "artifact_sha256",
        "recorded_at_utc",
    )
    validated: dict[str, str] = {}
    for key in required:
        val = entry.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ValueError(f"Field '{key}' must be a non-empty string.")
        validated[key] = val.strip()

    if validated["tool_name"] != "plc-fat-gym":
        raise ValueError(
            f"Expected tool_name 'plc-fat-gym', got {validated['tool_name']!r}."
        )
    validated["artifact_ref"] = _validate_artifact_ref(validated["artifact_ref"])
    if not _SHA256_RE.fullmatch(validated["artifact_sha256"]):
        raise ValueError("artifact_sha256 must be 64 lowercase hexadecimal characters.")
    return validated


def build_plc_fat_evidence_entry(
    result_path: Path,
    *,
    declared_scope: str,
    independent_status: str,
    artifact_ref: str | None = None,
    tool_version: str | None = None,
) -> dict[str, str]:
    """Build and validate an ADR-04 evidence entry for a PLC-FAT-Gym result file."""
    path = Path(result_path)
    if not path.is_file():
        raise FileNotFoundError(f"Result artifact not found: {path}")

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    ref = path.name if artifact_ref is None else artifact_ref
    entry: dict[str, object] = {
        "tool_name": "plc-fat-gym",
        "tool_version": tool_version or DEFAULT_TOOL_VERSION,
        "declared_scope": declared_scope,
        "independent_status": independent_status,
        "artifact_ref": ref,
        "artifact_sha256": digest,
        "recorded_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return validate_evidence_entry(entry)
