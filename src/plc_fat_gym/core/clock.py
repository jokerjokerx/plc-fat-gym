"""Deterministic virtual scan clock for PLC-FAT-Gym."""

from __future__ import annotations

from .session import ExecutionLimits


class VirtualClock:
    """Tracks simulated scan time as ``scan * scan_interval_ms``."""

    def __init__(
        self,
        scan_interval_ms: int = 10,
        total_scans: int = 1,
        limits: ExecutionLimits | None = None,
    ) -> None:
        if limits is None:
            limits = ExecutionLimits()
        if isinstance(scan_interval_ms, bool) or not isinstance(scan_interval_ms, int):
            raise ValueError("scan_interval_ms must be an integer")
        if scan_interval_ms < 1:
            raise ValueError("scan_interval_ms must be >= 1")
        if isinstance(total_scans, bool) or not isinstance(total_scans, int):
            raise ValueError("total_scans must be an integer")
        if total_scans < 0:
            raise ValueError("total_scans must be >= 0")
        if total_scans > limits.hard_max_scans:
            raise ValueError(
                f"total_scans {total_scans} exceeds hard_max_scans "
                f"({limits.hard_max_scans})"
            )
        duration = total_scans * scan_interval_ms
        if duration > limits.hard_max_duration_ms:
            raise ValueError(
                f"duration {duration} ms exceeds hard_max_duration_ms "
                f"({limits.hard_max_duration_ms} ms)"
            )
        self._scan_interval_ms = int(scan_interval_ms)
        self._total_scans = int(total_scans)
        self._current_scan = 0
        self._current_time_ms = 0

    # ------------------------------------------------------------------ state
    @property
    def scan_interval_ms(self) -> int:
        return self._scan_interval_ms

    @property
    def total_scans(self) -> int:
        return self._total_scans

    @property
    def current_scan(self) -> int:
        return self._current_scan

    @property
    def scan(self) -> int:
        """Alias for :attr:`current_scan`."""

        return self._current_scan

    @property
    def current_time_ms(self) -> int:
        return self._current_time_ms

    @property
    def duration_ms(self) -> int:
        return self._total_scans * self._scan_interval_ms

    # ---------------------------------------------------------------- methods
    def timestamp_ms(self, scan: int) -> int:
        """Convert a scan index to simulated time in milliseconds."""

        if isinstance(scan, bool) or not isinstance(scan, int):
            raise ValueError("scan must be an integer")
        if scan < 0:
            raise ValueError(f"scan must be >= 0, got {scan}")
        return scan * self._scan_interval_ms

    def advance(self, scans: int = 1) -> int:
        """Advance the clock by ``scans`` scans and return the new simulated time."""

        if isinstance(scans, bool) or not isinstance(scans, int):
            raise ValueError("scans must be an integer")
        if scans < 0:
            raise ValueError(f"scans must be >= 0, got {scans}")
        new_scan = self._current_scan + scans
        if new_scan > self._total_scans:
            raise ValueError(
                f"advancing by {scans} scan(s) would pass total_scans "
                f"({new_scan} > {self._total_scans})"
            )
        self._current_scan = new_scan
        self._current_time_ms = new_scan * self._scan_interval_ms
        return self._current_time_ms

    def reset(self) -> None:
        """Rewind the clock to scan 0 / time 0."""

        self._current_scan = 0
        self._current_time_ms = 0

    def scan_timestamps(self) -> list[tuple[int, int]]:
        """Return ``[(scan, timestamp_ms), ...]`` for every scan in the run."""

        return [(scan, scan * self._scan_interval_ms) for scan in range(self._total_scans)]

    def validate_limits(self, limits: ExecutionLimits) -> None:
        """Re-check this clock configuration against ``limits`` (raises ValueError)."""

        if limits is None:
            limits = ExecutionLimits()
        if self._scan_interval_ms < 1:
            raise ValueError("scan_interval_ms must be >= 1")
        if self._total_scans < 0 or self._total_scans > limits.hard_max_scans:
            raise ValueError(
                f"total_scans {self._total_scans} exceeds hard_max_scans "
                f"({limits.hard_max_scans})"
            )
        duration = self._total_scans * self._scan_interval_ms
        if duration > limits.hard_max_duration_ms:
            raise ValueError(
                f"duration {duration} ms exceeds hard_max_duration_ms "
                f"({limits.hard_max_duration_ms} ms)"
            )


__all__ = ["VirtualClock"]
