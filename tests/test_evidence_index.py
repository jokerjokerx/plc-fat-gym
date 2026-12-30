"""Tests for the pure-stdlib ADR-04 Shared Evidence Index adapter."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

try:
    from plc_fat_gym.evidence_index import (
        build_plc_fat_evidence_entry,
        validate_evidence_entry,
    )
except ModuleNotFoundError:
    _MOD_PATH = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "plc_fat_gym"
        / "evidence_index.py"
    )
    _SPEC = importlib.util.spec_from_file_location(
        "plc_fat_gym_evidence_index", _MOD_PATH
    )
    assert _SPEC is not None and _SPEC.loader is not None
    _MOD = importlib.util.module_from_spec(_SPEC)
    _SPEC.loader.exec_module(_MOD)
    build_plc_fat_evidence_entry = _MOD.build_plc_fat_evidence_entry
    validate_evidence_entry = _MOD.validate_evidence_entry


def test_build_plc_fat_evidence_entry_real_sha256(tmp_path: Path) -> None:
    artifact = tmp_path / "fat_result.json"
    payload = b'{"verdict": "ACCEPTED", "backend": "ironplc"}\n'
    artifact.write_bytes(payload)
    expected_sha = hashlib.sha256(payload).hexdigest()

    entry = build_plc_fat_evidence_entry(
        artifact,
        declared_scope="virtual_iec61131_st_ironplc_v0.241.0",
        independent_status="ACCEPTED",
        artifact_ref="reports/fat_result.json",
    )

    assert entry["tool_name"] == "plc-fat-gym"
    assert entry["tool_version"] == "0.1.1"
    assert entry["declared_scope"] == "virtual_iec61131_st_ironplc_v0.241.0"
    assert entry["independent_status"] == "ACCEPTED"
    assert entry["artifact_ref"] == "reports/fat_result.json"
    assert entry["artifact_sha256"] == expected_sha
    assert entry["recorded_at_utc"].endswith("Z")


def test_build_defaults_artifact_ref_to_basename(tmp_path: Path) -> None:
    artifact = tmp_path / "nested_report.json"
    artifact.write_text('{"ok": true}', encoding="utf-8")
    entry = build_plc_fat_evidence_entry(
        artifact,
        declared_scope="virtual_iec61131_st",
        independent_status="REJECTED",
    )
    assert entry["artifact_ref"] == "nested_report.json"


@pytest.mark.parametrize(
    "bad_ref",
    [
        r"C:\Users\alice\fat.json",
        r"\\fileserver\share\fat.json",
        "/etc/passwd",
        "../outside/fat.json",
        "reports/../../secret.json",
        "",
    ],
)
def test_rejects_unsafe_artifact_ref(tmp_path: Path, bad_ref: str) -> None:
    artifact = tmp_path / "fat.json"
    artifact.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="artifact_ref"):
        build_plc_fat_evidence_entry(
            artifact,
            declared_scope="virtual_iec61131_st",
            independent_status="ACCEPTED",
            artifact_ref=bad_ref,
        )


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "overall_pass",
        "overall_green",
        "combined_green",
        "unified_status",
        "unified_verdict",
        "machine_approved",
        "safety_certified",
    ],
)
def test_rejects_unified_green_keys(forbidden_key: str) -> None:
    entry: dict[str, object] = {
        "tool_name": "plc-fat-gym",
        "tool_version": "0.1.1",
        "declared_scope": "virtual_iec61131_st",
        "independent_status": "ACCEPTED",
        "artifact_ref": "reports/fat.json",
        "artifact_sha256": "a" * 64,
        "recorded_at_utc": "2026-12-30T12:00:00Z",
        forbidden_key: True,
    }
    with pytest.raises(ValueError, match="unified-green"):
        validate_evidence_entry(entry)


def test_rejects_raw_st_source_and_invalid_sha256() -> None:
    base: dict[str, object] = {
        "tool_name": "plc-fat-gym",
        "tool_version": "0.1.1",
        "declared_scope": "virtual_iec61131_st",
        "independent_status": "ACCEPTED",
        "artifact_ref": "reports/fat.json",
        "artifact_sha256": "a" * 64,
        "recorded_at_utc": "2026-12-30T12:00:00Z",
    }
    with_raw = dict(base, st_source="PROGRAM Main END_PROGRAM")
    with pytest.raises(ValueError, match="raw source"):
        validate_evidence_entry(with_raw)

    bad_sha = dict(base, artifact_sha256="not-a-sha256")
    with pytest.raises(ValueError, match="artifact_sha256"):
        validate_evidence_entry(bad_sha)
