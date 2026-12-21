"""Strict evidence-integrity helpers for acceptance and test-quality reports.

Trace evidence is accepted only when its persisted bytes can be reconciled
with the run report:

* the per-test-case JSONL file exists inside the managed run directory;
* every line is a well-formed ``ScanTraceRow`` tagged with that test case;
* row count == ``completed_scans``;
* the SHA-256 of the JSONL bytes equals the report's ``trace_sha256``;
* the aggregate ``trace.jsonl`` contains exactly the same rows for each case.

A missing, corrupt or foreign trace is a hard :class:`ReportEvidenceError`,
never a silently shortened report.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from ..backends.base import ScanTraceRow
from ..core.session import resolve_within_root, validate_safe_identifier
from ..trace.recorder import TraceRecorder


class ReportEvidenceError(ValueError):
    """Raised when report evidence is missing, unreadable or inconsistent."""


def utc_now_iso() -> str:
    """Return the current UTC instant as ISO-8601 with a trailing ``Z``."""

    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def new_quality_run_id(scenario_id: str) -> str:
    """Create a unique, path-safe identifier for one quality evaluation run."""

    validate_safe_identifier(scenario_id, "scenario_id")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    token = uuid.uuid4().hex[:8]
    value = f"quality_{scenario_id}_{stamp}_{token}"
    validate_safe_identifier(value, "run_id")
    return value


def _coerce_rows(rows: Any) -> list[ScanTraceRow]:
    coerced: list[ScanTraceRow] = []
    for row in rows or []:
        if isinstance(row, ScanTraceRow):
            coerced.append(row)
        elif isinstance(row, dict):
            try:
                coerced.append(ScanTraceRow.model_validate(row))
            except Exception as exc:  # pydantic ValidationError and friends
                raise ReportEvidenceError(f"malformed trace row: {exc}") from exc
        else:
            raise ReportEvidenceError(
                f"trace row must be ScanTraceRow or mapping, got {type(row).__name__}"
            )
    return coerced


def canonical_trace_sha256(
    rows: Any, test_case_id: str
) -> str:
    """SHA-256 of the canonical per-case JSONL byte stream for ``rows``."""

    digest = hashlib.sha256()
    for row in _coerce_rows(rows):
        line = TraceRecorder.serialize_row(row, test_case_id) + "\n"
        digest.update(line.encode("utf-8"))
    return digest.hexdigest()


def case_requires_trace(result: Any) -> bool:
    """Whether ``result`` claims persisted per-scan evidence.

    A case that never executed (compile failure has no result; an explicitly
    unsupported case has no trace path/digest and zero scans) is allowed to
    carry no trace and is rendered as an explicit "no trace" record instead.
    """

    return bool(
        getattr(result, "trace_path", None) is not None
        or getattr(result, "trace_sha256", None) is not None
        or (getattr(result, "completed_scans", 0) or 0) > 0
    )


def validate_trace_bundle(
    report: Any,
    traces: Mapping[str, Any] | None,
) -> None:
    """Verify that ``traces`` is a complete, hash-consistent bundle for ``report``."""

    bundle: Mapping[str, Any] = traces or {}
    results = list(getattr(report, "test_results", []) or [])
    known_ids = {result.test_case_id for result in results}
    extras = sorted(str(case_id) for case_id in bundle if case_id not in known_ids)
    if extras:
        raise ReportEvidenceError(
            "trace data contains unknown test case(s): " + ", ".join(extras)
        )

    for result in results:
        case_id = result.test_case_id
        rows_raw = bundle.get(case_id)
        if case_requires_trace(result):
            if rows_raw is None:
                raise ReportEvidenceError(
                    f"missing trace for test case {case_id!r} in report {getattr(report, 'run_id', '?')!r}"
                )
            rows = _coerce_rows(rows_raw)
            expected_sha = result.trace_sha256
            if not expected_sha:
                raise ReportEvidenceError(
                    f"test case {case_id!r} declares trace evidence without trace_sha256"
                )
            if len(rows) != result.completed_scans:
                raise ReportEvidenceError(
                    f"trace row count mismatch for test case {case_id!r}: "
                    f"report completed_scans={result.completed_scans}, trace rows={len(rows)}"
                )
            actual_sha = canonical_trace_sha256(rows, case_id)
            if actual_sha != expected_sha:
                raise ReportEvidenceError(
                    f"trace sha256 mismatch for test case {case_id!r}: "
                    f"report={expected_sha}, actual={actual_sha}"
                )
        elif rows_raw:
            raise ReportEvidenceError(
                f"trace data present for test case {case_id!r} that declares no execution"
            )


def _decode_jsonl_lines(data: bytes, path: Path) -> list[tuple[int, dict[str, Any]]]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ReportEvidenceError(f"trace file {path} is not valid UTF-8: {exc}") from exc
    if text == "":
        return []
    if not text.endswith("\n"):
        raise ReportEvidenceError(f"trace file {path} is not newline-terminated")
    lines = text.split("\n")[:-1]
    parsed: list[tuple[int, dict[str, Any]]] = []
    for line_number, line in enumerate(lines, start=1):
        if line == "":
            raise ReportEvidenceError(f"trace file {path} has a blank line at line {line_number}")
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ReportEvidenceError(
                f"invalid JSON in trace file {path} at line {line_number}: {exc}"
            ) from exc
        if not isinstance(payload, dict):
            raise ReportEvidenceError(
                f"trace file {path} line {line_number} is not a JSON object"
            )
        tag = payload.get("test_case_id")
        if not isinstance(tag, str) or not tag:
            raise ReportEvidenceError(
                f"trace file {path} line {line_number} has no test_case_id tag"
            )
        body = dict(payload)
        body.pop("test_case_id", None)
        try:
            row = ScanTraceRow.model_validate(body)
        except Exception as exc:
            raise ReportEvidenceError(
                f"invalid trace row in {path} at line {line_number}: {exc}"
            ) from exc
        parsed.append((line_number, {"tag": tag, "row": row}))
    return parsed


def _read_per_case_trace(
    path: Path, test_case_id: str, expected_sha: str | None = None
) -> tuple[list[ScanTraceRow], str]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ReportEvidenceError(f"trace file for test case {test_case_id!r} cannot be read: {path}: {exc}") from exc
    raw_sha = hashlib.sha256(data).hexdigest()
    if expected_sha is not None and raw_sha != expected_sha:
        raise ReportEvidenceError(
            f"trace sha256 mismatch for test case {test_case_id!r}: "
            f"report={expected_sha}, file={raw_sha}"
        )
    parsed = _decode_jsonl_lines(data, path)
    rows: list[ScanTraceRow] = []
    for line_number, item in parsed:
        if item["tag"] != test_case_id:
            raise ReportEvidenceError(
                f"trace file {path} line {line_number} belongs to test case "
                f"{item['tag']!r}, expected {test_case_id!r}"
            )
        rows.append(item["row"])
    return rows, raw_sha


def _read_aggregate_trace(path: Path) -> dict[str, list[ScanTraceRow]]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise ReportEvidenceError(f"aggregate trace cannot be read: {path}: {exc}") from exc
    parsed = _decode_jsonl_lines(data, path)
    grouped: dict[str, list[ScanTraceRow]] = {}
    for _, item in parsed:
        grouped.setdefault(item["tag"], []).append(item["row"])
    return grouped


def verify_aggregate_trace(run_dir: Path, report: Any) -> None:
    """Verify ``trace.jsonl`` against the per-case report evidence."""

    results = list(getattr(report, "test_results", []) or [])
    aggregate_path = resolve_within_root(run_dir, "trace.jsonl")
    if not aggregate_path.is_file():
        raise ReportEvidenceError(
            f"aggregate trace.jsonl is missing for run {getattr(report, 'run_id', '?')!r}"
        )
    grouped = _read_aggregate_trace(aggregate_path)
    known_ids = {result.test_case_id for result in results}
    unknown = sorted(cid for cid in grouped if cid not in known_ids)
    if unknown:
        raise ReportEvidenceError(
            "aggregate trace.jsonl contains unknown test case(s): " + ", ".join(unknown)
        )
    for result in results:
        case_id = result.test_case_id
        if not case_requires_trace(result):
            if grouped.get(case_id):
                raise ReportEvidenceError(
                    f"aggregate trace.jsonl has rows for non-executed test case {case_id!r}"
                )
            continue
        rows = grouped.get(case_id)
        if rows is None:
            raise ReportEvidenceError(
                f"aggregate trace.jsonl is missing rows for test case {case_id!r}"
            )
        if len(rows) != result.completed_scans:
            raise ReportEvidenceError(
                f"aggregate trace row count mismatch for test case {case_id!r}: "
                f"report completed_scans={result.completed_scans}, aggregate rows={len(rows)}"
            )
        expected_sha = result.trace_sha256
        if not expected_sha:
            raise ReportEvidenceError(
                f"test case {case_id!r} declares trace evidence without trace_sha256"
            )
        actual_sha = canonical_trace_sha256(rows, case_id)
        if actual_sha != expected_sha:
            raise ReportEvidenceError(
                f"aggregate trace sha256 mismatch for test case {case_id!r}: "
                f"report={expected_sha}, actual={actual_sha}"
            )


def load_persisted_traces(engine: Any, report: Any) -> dict[str, list[ScanTraceRow]]:
    """Load and verify every persisted trace claimed by ``report``.

    Missing, unreadable, foreign or hash-mismatched evidence raises
    :class:`ReportEvidenceError` naming the test case.  No case is skipped.
    """

    validate_safe_identifier(report.run_id, "run_id")
    run_dir = resolve_within_root(Path(engine.artifacts_dir), report.run_id)
    if not run_dir.is_dir():
        raise ReportEvidenceError(
            f"run directory for run {report.run_id!r} not found under artifacts root"
        )
    results = list(report.test_results)
    traces: dict[str, list[ScanTraceRow]] = {}
    for result in results:
        case_id = result.test_case_id
        if not case_requires_trace(result):
            continue
        try:
            validate_safe_identifier(case_id, "test_case_id")
        except Exception as exc:
            raise ReportEvidenceError(f"unsafe test_case_id in report: {case_id!r}: {exc}") from exc
        case_path = resolve_within_root(run_dir, f"traces/{case_id}.jsonl")
        if not case_path.is_file():
            raise ReportEvidenceError(
                f"missing trace file for test case {case_id!r}: expected {case_path}"
            )
        expected_sha = result.trace_sha256
        if not expected_sha:
            raise ReportEvidenceError(
                f"test case {case_id!r} has trace file but no trace_sha256 in the report"
            )
        rows, raw_sha = _read_per_case_trace(case_path, case_id, expected_sha)
        if raw_sha != expected_sha:
            raise ReportEvidenceError(
                f"trace sha256 mismatch for test case {case_id!r}: "
                f"report={expected_sha}, file={raw_sha}"
            )
        if len(rows) != result.completed_scans:
            raise ReportEvidenceError(
                f"trace row count mismatch for test case {case_id!r}: "
                f"report completed_scans={result.completed_scans}, trace rows={len(rows)}"
            )
        canonical = canonical_trace_sha256(rows, case_id)
        if canonical != expected_sha:
            raise ReportEvidenceError(
                f"trace canonical sha256 mismatch for test case {case_id!r}: "
                f"report={expected_sha}, canonical={canonical}"
            )
        traces[case_id] = rows

    if getattr(report, "trace_path", None) is not None:
        verify_aggregate_trace(run_dir, report)
    elif results:
        raise ReportEvidenceError(
            f"report {report.run_id!r} has test results but declares no aggregate trace_path"
        )
    return traces


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    """Atomically replace ``path`` with ``data`` using a sibling temp file."""

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
    except BaseException:
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return target


def atomic_write_text(path: Path, text: str) -> Path:
    return atomic_write_bytes(path, text.encode("utf-8"))


def quality_failure_reasons(report: Any) -> list[str]:
    """Return the contract violations that make a quality run non-passing."""

    reasons: list[str] = []
    if not report.reference_passed:
        reasons.append("reference_program_not_accepted")
    if report.missed_count:
        reasons.append(f"missed_defects:{report.missed_count}")
    if report.inconclusive_count:
        reasons.append(f"inconclusive_samples:{report.inconclusive_count}")
    mismatches = [item.sample_id for item in report.items if not item.declaration_matches_observation]
    if mismatches:
        reasons.append("declaration_mismatch:" + ",".join(mismatches))
    if report.valid_non_equivalent_count == 0:
        reasons.append("no_valid_non_equivalent_defects")
    return reasons


def quality_status(report: Any) -> str:
    return "PASS" if not quality_failure_reasons(report) else "FAIL"


def quality_exit_code(report: Any) -> int:
    """CLI exit contract: 0 = PASS, 1 = FAIL (missed/invalid/inconclusive/no reference)."""

    return 0 if quality_status(report) == "PASS" else 1


def build_quality_provenance(
    scenario_id: str,
    scenario_sha256: str,
    *,
    run_id: str | None = None,
    created_at: str | None = None,
    tool_version: str | None = None,
    snapshot_dir: str | None = None,
) -> dict[str, Any]:
    """Build the provenance metadata embedded in quality report JSON and HTML."""

    if tool_version is None:
        try:
            from .. import __version__ as tool_version  # type: ignore[assignment]
        except Exception:  # pragma: no cover - defensive
            tool_version = "unknown"
    return {
        "run_id": run_id or new_quality_run_id(scenario_id),
        "created_at": created_at or utc_now_iso(),
        "scenario_id": scenario_id,
        "scenario_sha256": scenario_sha256,
        "tool_version": tool_version,
        "snapshot_dir": snapshot_dir,
    }
