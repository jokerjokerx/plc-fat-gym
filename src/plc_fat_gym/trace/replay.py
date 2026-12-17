"""Offline trace loading, slicing and file-hash verification."""

from __future__ import annotations

import hashlib
from pathlib import Path

from ..backends.base import ScanTraceRow
from .recorder import TraceRecorder


class TraceReplay:
    """Helpers to reload, slice and integrity-check recorded JSONL traces."""

    def __init__(self, recorder: TraceRecorder | None = None) -> None:
        self.recorder = recorder if recorder is not None else TraceRecorder()

    @staticmethod
    def load_trace(path: Path, test_case_id: str | None = None) -> list[ScanTraceRow]:
        """Load rows from a recorded JSONL trace file."""

        return TraceRecorder.read_jsonl(path, test_case_id)

    @staticmethod
    def slice_trace(
        rows: list[ScanTraceRow],
        start_scan: int = 0,
        end_scan: int | None = None,
    ) -> list[ScanTraceRow]:
        """Return rows with ``start_scan <= row.scan < end_scan`` (end optional)."""

        if isinstance(start_scan, bool) or not isinstance(start_scan, int):
            raise ValueError("start_scan must be an integer")
        if start_scan < 0:
            raise ValueError(f"start_scan must be >= 0, got {start_scan}")
        if end_scan is not None:
            if isinstance(end_scan, bool) or not isinstance(end_scan, int):
                raise ValueError("end_scan must be None or an integer")
            if end_scan < 0:
                raise ValueError(f"end_scan must be >= 0, got {end_scan}")
            if end_scan <= start_scan:
                return []
        return [
            row
            for row in rows
            if row.scan >= start_scan and (end_scan is None or row.scan < end_scan)
        ]

    @staticmethod
    def verify_hash(path: Path, expected_sha256: str) -> bool:
        """Return True iff the SHA-256 of the raw file bytes matches the digest."""

        if not isinstance(expected_sha256, str):
            return False
        expected = expected_sha256.strip().lower()
        try:
            data = Path(path).read_bytes()
        except OSError:
            return False
        actual = hashlib.sha256(data).hexdigest()
        return actual == expected


__all__ = ["TraceReplay"]
