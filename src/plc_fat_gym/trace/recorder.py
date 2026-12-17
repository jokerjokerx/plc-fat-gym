"""Deterministic JSONL trace recorder with a strict serialized-byte ceiling."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

from ..backends.base import ScanTraceRow


class TraceLimitExceededError(RuntimeError):
    """Raised when a trace exceeds the configured ``max_trace_bytes`` budget."""


class TraceRecorder:
    """Serialize scan traces as deterministic JSONL and enforce trace byte limits."""

    def __init__(self, max_trace_bytes: int = 8 * 1024 * 1024) -> None:
        if isinstance(max_trace_bytes, bool) or not isinstance(max_trace_bytes, int):
            raise ValueError("max_trace_bytes must be an integer")
        if max_trace_bytes < 1:
            raise ValueError("max_trace_bytes must be >= 1")
        self.max_trace_bytes = max_trace_bytes

    @staticmethod
    def serialize_row(row: ScanTraceRow, test_case_id: str | None = None) -> str:
        """Return the canonical single-line JSON encoding of one trace row."""

        if isinstance(row, dict):
            row = ScanTraceRow.model_validate(row)
        if not isinstance(row, ScanTraceRow):
            raise TypeError(
                f"row must be a ScanTraceRow, got {type(row).__name__}"
            )
        payload: dict[str, Any] = row.model_dump()
        if test_case_id is not None:
            payload["test_case_id"] = test_case_id
        return json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )

    @staticmethod
    def compute_trace_sha256(rows: list[ScanTraceRow]) -> str:
        """SHA-256 over the UTF-8 JSONL byte stream of ``rows`` (no test_case_id)."""

        digest = hashlib.sha256()
        for row in rows:
            line = TraceRecorder.serialize_row(row)
            digest.update(line.encode("utf-8"))
            digest.update(b"\n")
        return digest.hexdigest()

    def write_jsonl(
        self,
        path: Path,
        rows: list[ScanTraceRow],
        test_case_id: str | None = None,
    ) -> tuple[str, int]:
        """Write ``rows`` to ``path`` atomically-enough; return ``(sha256, bytes)``.

        Bytes are accumulated row by row; the moment the budget would be
        exceeded the partial file is deleted and :class:`TraceLimitExceededError`
        is raised.  Traces are never silently truncated.
        """

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Write to a sibling temp file and replace atomically so no partial
        # JSONL file is ever observable at ``path``.
        temp = target.with_name(target.name + ".tmp")
        digest = hashlib.sha256()
        byte_count = 0
        try:
            with temp.open("wb") as handle:
                for row in rows:
                    line = self.serialize_row(row, test_case_id) + "\n"
                    encoded = line.encode("utf-8")
                    if byte_count + len(encoded) > self.max_trace_bytes:
                        raise TraceLimitExceededError(
                            f"trace would need {byte_count + len(encoded)} bytes, "
                            f"exceeding max_trace_bytes={self.max_trace_bytes}"
                        )
                    handle.write(encoded)
                    digest.update(encoded)
                    byte_count += len(encoded)
            os.replace(temp, target)
        except BaseException:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        return digest.hexdigest(), byte_count

    @staticmethod
    def read_jsonl(
        path: Path,
        test_case_id: str | None = None,
    ) -> list[ScanTraceRow]:
        """Read a JSONL trace back into :class:`ScanTraceRow` objects.

        When ``test_case_id`` is given, only rows tagged with that test case
        (via :meth:`write_jsonl`) are returned.
        """

        target = Path(path)
        rows: list[ScanTraceRow] = []
        with target.open("r", encoding="utf-8", newline="") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"invalid JSON on line {line_number} of {target}: {exc}"
                    ) from exc
                if not isinstance(payload, dict):
                    raise ValueError(
                        f"line {line_number} of {target} must be a JSON object, "
                        f"got {type(payload).__name__}"
                    )
                if test_case_id is not None:
                    if payload.get("test_case_id") != test_case_id:
                        continue
                payload.pop("test_case_id", None)
                rows.append(ScanTraceRow.model_validate(payload))
        return rows


__all__ = ["TraceLimitExceededError", "TraceRecorder"]
