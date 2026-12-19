"""A deterministic trace includes the scan coordinate, not just its I/O."""

import pytest

from plc_fat_gym.backends.base import ScanTraceRow
from plc_fat_gym.trace import diff_traces


def row(scan, ms, output=True):
    return ScanTraceRow(scan=scan, timestamp_ms=ms, outputs={"Q": output})


@pytest.mark.parametrize(
    ("candidate", "field", "before", "after"),
    [(row(2, 10), "scan", 1, 2), (row(1, 20), "timestamp_ms", 10, 20)],
)
def test_same_io_different_timeline_is_not_identical(candidate, field, before, after):
    baseline = [row(0, 0), row(1, 10)]
    result = diff_traces(baseline, [row(0, 0), candidate])
    assert not result.identical
    difference = result.first_divergence
    assert difference is not None
    assert (difference.scan, difference.timestamp_ms) == (1, 10)
    assert (difference.section, difference.variable) == ("timeline", field)
    assert (difference.value_a, difference.value_b) == (before, after)


def test_timeline_divergence_precedes_io_difference_in_same_row():
    result = diff_traces([row(1, 10)], [row(2, 20, False)])
    assert [(d.section, d.variable) for d in result.differences] == [
        ("timeline", "scan"), ("timeline", "timestamp_ms"), ("outputs", "Q")
    ]


@pytest.mark.parametrize("extra_in_a", [True, False])
def test_sliced_trace_length_points_to_first_unpaired_scan(extra_in_a):
    short = [row(5, 50)]
    long = [*short, row(6, 60)]
    result = diff_traces(long, short) if extra_in_a else diff_traces(short, long)
    difference = result.first_divergence
    assert difference is not None
    assert (difference.section, difference.scan, difference.timestamp_ms) == (
        "length", 6, 60
    )
