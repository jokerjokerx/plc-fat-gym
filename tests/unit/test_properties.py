"""Hypothesis property-based tests for PLC-FAT-Gym core invariants.

Each property explores a broad input space (including edge cases such as zero
scans, empty stimulus, tolerance boundaries and excluded defect categories) and
asserts mathematical invariants that the deterministic unit tests cannot
enumerate exhaustively.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from plc_fat_gym.backends.base import IOVarSpec, ScanTraceRow, StimulusEvent
from plc_fat_gym.core.clock import VirtualClock
from plc_fat_gym.core.io_mapping import IOMapper
from plc_fat_gym.scenarios.schema import (
    DefectSampleSpec,
    DefectsManifest,
    EnvironmentSpec,
    ScenarioBundle,
    ScenarioIOSpec,
    ScenarioSpec,
    ScenarioTestSuite,
    TestCaseSpec as CaseSpec,
    TestStepSpec as StepSpec,
)
from plc_fat_gym.trace.recorder import TraceRecorder
from plc_fat_gym.verification.assertions import (
    AcceptanceOutcome,
    ScenarioRunReport,
)
from plc_fat_gym.verification.test_quality import TestQualityEngine

PROPERTY_SETTINGS = settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


# =============================================================================
# VirtualClock properties
# =============================================================================


@PROPERTY_SETTINGS
@given(
    scan_interval_ms=st.integers(min_value=1, max_value=120),
    total_scans=st.integers(min_value=0, max_value=500),
)
def test_property_virtual_clock_timestamps_strictly_increasing_and_duration(
    scan_interval_ms: int, total_scans: int
) -> None:
    # max product = 120 * 500 = 60_000 ms, the hard limit boundary (allowed).
    clock = VirtualClock(scan_interval_ms=scan_interval_ms, total_scans=total_scans)
    stamps = clock.scan_timestamps()

    assert len(stamps) == total_scans
    assert [scan for scan, _ in stamps] == list(range(total_scans))
    timestamps = [timestamp for _, timestamp in stamps]
    assert all(later > earlier for earlier, later in zip(timestamps, timestamps[1:]))
    assert clock.duration_ms == total_scans * scan_interval_ms
    assert clock.current_scan == 0 and clock.current_time_ms == 0

    if total_scans > 0:
        for probe in {0, total_scans // 2, total_scans - 1}:
            assert clock.timestamp_ms(probe) == probe * scan_interval_ms


@PROPERTY_SETTINGS
@given(
    scan_interval_ms=st.integers(min_value=1, max_value=120),
    total_scans=st.integers(min_value=0, max_value=500),
    extra_scans=st.integers(min_value=1, max_value=500),
)
def test_property_virtual_clock_advance_beyond_total_scans_always_raises(
    scan_interval_ms: int, total_scans: int, extra_scans: int
) -> None:
    clock = VirtualClock(scan_interval_ms=scan_interval_ms, total_scans=total_scans)

    if total_scans > 0:
        assert clock.advance(total_scans) == total_scans * scan_interval_ms

    with pytest.raises(ValueError):
        clock.advance(extra_scans)
    # A failed advance must leave the clock state untouched.
    assert clock.current_scan == total_scans
    assert clock.current_time_ms == total_scans * scan_interval_ms

    clock.reset()
    assert clock.current_scan == 0 and clock.current_time_ms == 0
    with pytest.raises(ValueError):
        clock.advance(total_scans + extra_scans)


@PROPERTY_SETTINGS
@given(
    bad_interval=st.one_of(st.integers(max_value=0), st.just(True), st.just(False)),
    total_scans=st.integers(min_value=0, max_value=100),
)
def test_property_virtual_clock_rejects_invalid_interval_or_scans(
    bad_interval: Any, total_scans: int
) -> None:
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=bad_interval, total_scans=total_scans)
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=10, total_scans=-1 - total_scans)
    with pytest.raises(ValueError):
        VirtualClock(scan_interval_ms=10, total_scans=True)  # type: ignore[arg-type]


# =============================================================================
# IOMapper.expand_inputs_timeline properties
# =============================================================================

_TIMELINE_INPUTS: dict[str, IOVarSpec] = {
    "A": IOVarSpec(name="A", var_type="BOOL", initial=False),
    "B": IOVarSpec(name="B", var_type="BOOL", initial=False),
    "N": IOVarSpec(name="N", var_type="INT", initial=7),
}
_TIMELINE_INITIAL: dict[str, Any] = {"A": False, "B": False, "N": 7}


@st.composite
def _sparse_stimulus(draw: Any) -> tuple[int, list[StimulusEvent]]:
    total_scans = draw(st.integers(min_value=0, max_value=40))
    event_count = draw(st.integers(min_value=0, max_value=10))
    scans = draw(
        st.lists(
            st.integers(min_value=0, max_value=total_scans + 5),
            min_size=event_count,
            max_size=event_count,
        )
    )
    scans.sort()
    events: list[StimulusEvent] = []
    for scan in scans:
        values = draw(
            st.fixed_dictionaries(
                {},
                optional={
                    "A": st.booleans(),
                    "B": st.booleans(),
                    "N": st.integers(min_value=-50, max_value=500),
                },
            )
        )
        events.append(StimulusEvent(scan=scan, set_values=values))
    return total_scans, events


@PROPERTY_SETTINGS
@given(data=_sparse_stimulus())
def test_property_expand_inputs_timeline_length_and_sticky_semantics(
    data: tuple[int, list[StimulusEvent]],
) -> None:
    total_scans, events = data
    timeline = IOMapper.expand_inputs_timeline(total_scans, _TIMELINE_INPUTS, events)

    assert len(timeline) == total_scans

    # Independent reference model: apply events at their scan, hold values afterwards.
    events_by_scan: dict[int, list[StimulusEvent]] = defaultdict(list)
    for event in events:
        if event.scan < total_scans:
            events_by_scan[event.scan].append(event)

    current = dict(_TIMELINE_INITIAL)
    expected: list[dict[str, Any]] = []
    for scan in range(total_scans):
        for event in events_by_scan.get(scan, []):
            current.update(event.set_values)
        expected.append(dict(current))
        # unmentioned keys must keep their value from the previous scan
        if scan > 0:
            for key in _TIMELINE_INITIAL:
                if key not in _TIMELINE_SET_KEYS(events_by_scan.get(scan, [])):
                    assert timeline[scan][key] == timeline[scan - 1][key]

    assert timeline == expected

    if total_scans >= 2:
        # Every scan must get an isolated snapshot dict, never a shared reference.
        assert timeline[0] is not timeline[1]
        before = dict(timeline[1])
        timeline[0]["__probe__"] = "mutated"
        timeline[0]["N"] = -999999
        assert timeline[1] == before


def _TIMELINE_SET_KEYS(events: list[StimulusEvent]) -> set[str]:  # noqa: N802 - helper
    keys: set[str] = set()
    for event in events:
        keys.update(event.set_values)
    return keys


@PROPERTY_SETTINGS
@given(
    total_scans=st.integers(min_value=-100, max_value=-1),
    scan=st.integers(min_value=0, max_value=50),
)
def test_property_expand_inputs_timeline_rejects_negative_total_or_scan(
    total_scans: int, scan: int
) -> None:
    with pytest.raises(ValueError):
        IOMapper.expand_inputs_timeline(total_scans, _TIMELINE_INPUTS, [])
    with pytest.raises(ValueError):
        IOMapper.expand_inputs_timeline(
            10, _TIMELINE_INPUTS, [StimulusEvent(scan=-1 - scan, set_values={"A": True})]
        )


@PROPERTY_SETTINGS
@given(total_scans=st.integers(min_value=0, max_value=50))
def test_property_expand_inputs_timeline_without_stimulus_keeps_initial_values(
    total_scans: int,
) -> None:
    timeline = IOMapper.expand_inputs_timeline(total_scans, _TIMELINE_INPUTS, [])
    assert len(timeline) == total_scans
    assert all(row == _TIMELINE_INITIAL for row in timeline)
    assert all(row is not _TIMELINE_INITIAL for row in timeline)
    if total_scans >= 2:
        assert timeline[0] is not timeline[1]


# =============================================================================
# IOMapper.compare_value properties
# =============================================================================

_FINITE_FLOAT = st.floats(
    min_value=-1.0e6,
    max_value=1.0e6,
    allow_nan=False,
    allow_infinity=False,
    width=64,
)


@PROPERTY_SETTINGS
@given(a=_FINITE_FLOAT, b=_FINITE_FLOAT, abs_tol=_FINITE_FLOAT)
def test_property_compare_value_float_tolerance_is_exact_and_symmetric(
    a: float, b: float, abs_tol: float
) -> None:
    tolerance = abs(abs_tol)
    for var_type in ("REAL", "LREAL"):
        ok_ab, msg_ab = IOMapper.compare_value(a, b, var_type, abs_tol=tolerance, rel_tol=0.0)
        ok_ba, msg_ba = IOMapper.compare_value(b, a, var_type, abs_tol=tolerance, rel_tol=0.0)

        # Symmetry: the comparison result must not depend on argument order.
        assert ok_ab == ok_ba

        if abs(a - b) <= tolerance:
            assert ok_ab is True
            assert msg_ab == "" and msg_ba == ""
        else:
            assert ok_ab is False
            assert msg_ab and msg_ba


@PROPERTY_SETTINGS
@given(
    bool_value=st.booleans(),
    int_value=st.integers(min_value=-1_000_000, max_value=1_000_000),
)
def test_property_compare_value_bool_never_equals_any_integer(
    bool_value: bool, int_value: int
) -> None:
    ok, message = IOMapper.compare_value(bool_value, int_value, "BOOL")
    assert ok is False
    assert "type mismatch" in message

    reverse_ok, reverse_message = IOMapper.compare_value(int_value, bool_value, "BOOL")
    assert reverse_ok is False
    assert "type mismatch" in reverse_message

    # BOOL versus 0/1 is only equal in the BOOL domain, never cross-type.
    ok_zero_one, _ = IOMapper.compare_value(bool_value, int(int_value) % 2, "BOOL")
    assert ok_zero_one is False
    int_ok, int_message = IOMapper.compare_value(bool_value, 1 if bool_value else 0, "INT")
    assert int_ok is False
    assert "type mismatch" in int_message


# =============================================================================
# TraceRecorder properties
# =============================================================================

_TRACE_VALUE = st.one_of(
    st.booleans(),
    st.integers(min_value=-10_000, max_value=10_000),
    st.floats(
        min_value=-1.0e6,
        max_value=1.0e6,
        allow_nan=False,
        allow_infinity=False,
        width=64,
    ),
    st.text(alphabet="abcXYZ_ 0123", max_size=8),
)

_TRACE_ROWS = st.lists(
    st.builds(
        lambda scan, ts, ins, outs, intern: ScanTraceRow(
            scan=scan,
            timestamp_ms=ts,
            inputs=ins,
            outputs=outs,
            internals=intern,
        ),
        st.integers(min_value=0, max_value=1000),
        st.integers(min_value=0, max_value=1_000_000),
        st.dictionaries(st.sampled_from(["A", "B", "C"]), _TRACE_VALUE, max_size=3),
        st.dictionaries(st.sampled_from(["X", "Y", "Z"]), _TRACE_VALUE, max_size=3),
        st.dictionaries(st.sampled_from(["I", "J"]), st.booleans(), max_size=2),
    ),
    max_size=10,
)


@PROPERTY_SETTINGS
@given(
    rows=_TRACE_ROWS,
    test_case_id=st.from_regex(r"[a-z][a-z0-9_]{2,15}", fullmatch=True),
)
def test_property_trace_recorder_jsonl_roundtrip_and_stable_sha256(
    rows: list[ScanTraceRow], test_case_id: str
) -> None:
    recorder = TraceRecorder(max_trace_bytes=1_000_000)
    with tempfile.TemporaryDirectory() as tmp:

        tagged_a = Path(tmp) / "tagged_a.jsonl"
        tagged_b = Path(tmp) / "tagged_b.jsonl"
        plain = Path(tmp) / "plain.jsonl"

        sha_a, size_a = recorder.write_jsonl(tagged_a, rows, test_case_id=test_case_id)
        sha_b, size_b = recorder.write_jsonl(tagged_b, rows, test_case_id=test_case_id)

        raw_a = tagged_a.read_bytes()
        assert sha_a == sha_b == hashlib.sha256(raw_a).hexdigest()
        assert size_a == size_b == len(raw_a)
        assert tagged_a.read_bytes() == tagged_b.read_bytes()

        loaded = TraceRecorder.read_jsonl(tagged_a, test_case_id=test_case_id)
        assert loaded == rows
        assert TraceRecorder.read_jsonl(tagged_a, test_case_id=test_case_id + "_other") == []
        # read_jsonl without filter returns the rows with the tag field removed
        assert TraceRecorder.read_jsonl(tagged_a) == rows

        plain_sha, _ = recorder.write_jsonl(plain, rows, test_case_id=None)
        assert plain_sha == TraceRecorder.compute_trace_sha256(rows)
        assert TraceRecorder.read_jsonl(plain) == rows
        assert TraceRecorder.compute_trace_sha256(rows) == TraceRecorder.compute_trace_sha256(
            [ScanTraceRow.model_validate(row.model_dump()) for row in rows]
        )


# =============================================================================
# TestQualityEngine mathematical invariants
# =============================================================================


def _quality_bundle(counts: dict[str, int]) -> ScenarioBundle:
    defects: list[DefectSampleSpec] = []
    index = 0
    for category in (
        "valid_non_equivalent",
        "compile_error",
        "equivalent_mutant",
        "inconclusive",
    ):
        for _ in range(counts.get(category, 0)):
            sample_id = f"d{index:03d}"
            defects.append(
                DefectSampleSpec(
                    id=sample_id,
                    file=f"{sample_id}.st",
                    name=f"sample {sample_id}",
                    category=category,  # type: ignore[arg-type]
                )
            )
            index += 1
    spec = ScenarioSpec(
        id="lamp_latch",
        name="Lamp Latch",
        category="motor_control",
        environment=EnvironmentSpec(scan_interval_ms=10, duration_ms=1000, max_scans=100),
        inputs={"Start": ScenarioIOSpec(type="BOOL", initial=False)},
        outputs={"Motor": ScenarioIOSpec(type="BOOL", initial=False)},
    )
    tests = ScenarioTestSuite(
        scenario_id="lamp_latch",
        test_cases=[CaseSpec(id="tc01_latch", steps=[StepSpec(scan=0)])],
    )
    return ScenarioBundle(
        spec=spec,
        tests=tests,
        scenario_dir="memory",
        scenario_sha256="c" * 64,
        reference_source="reference source",
        defects_manifest=DefectsManifest(defects=defects),
        defective_sources={d.id: f"source for {d.id}" for d in defects},
    )


def _quality_report(
    run_id: str,
    outcome: AcceptanceOutcome,
    *,
    program_id: str,
    compilation_passed: bool = True,
) -> ScenarioRunReport:
    return ScenarioRunReport(
        run_id=run_id,
        created_at="2026-01-01T00:00:00Z",
        scenario_id="lamp_latch",
        scenario_name="Lamp Latch",
        scenario_sha256="a" * 64,
        program_id=program_id,
        program_sha256="b" * 64,
        backend_name="fake",
        backend_version="0.0.0",
        scan_interval_ms=10,
        seed=42,
        compilation_passed=compilation_passed,
        compile_diagnostics=[],
        total_cases=0,
        passed_cases=0,
        failed_cases=0,
        error_cases=0,
        unsupported_cases=0,
        inconclusive_cases=0,
        outcome=outcome,
        termination_reason="completed",
        test_results=[],
    )


class _FakeQualityEngine:
    def __init__(self, bundle: ScenarioBundle, reports: dict[str, ScenarioRunReport]) -> None:
        self._bundle = bundle
        self._reports = reports

    def get_scenario(self, scenario_id: str) -> ScenarioBundle:
        if scenario_id != self._bundle.spec.id:
            raise KeyError(scenario_id)
        return self._bundle

    def run_scenario(
        self,
        scenario_id: str,
        source_code: str,
        program_id: str = "candidate",
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
        test_case_ids: list[str] | None = None,
        save_artifacts: bool = True,
    ) -> ScenarioRunReport:
        return self._reports[program_id]


def _evaluate_quality_counts(
    *,
    detected: int,
    missed: int,
    compile_error: int = 0,
    equivalent_mutant: int = 0,
    inconclusive: int = 0,
) -> Any:
    bundle = _quality_bundle(
        {
            "valid_non_equivalent": detected + missed,
            "compile_error": compile_error,
            "equivalent_mutant": equivalent_mutant,
            "inconclusive": inconclusive,
        }
    )
    manifest = bundle.defects_manifest
    assert manifest is not None
    reports: dict[str, ScenarioRunReport] = {
        "reference": _quality_report(
            "ref", AcceptanceOutcome.ACCEPTED, program_id="reference"
        )
    }
    valid_seen = 0
    for defect in manifest.defects:
        if defect.category == "valid_non_equivalent":
            is_detected = valid_seen < detected
            valid_seen += 1
            outcome = (
                AcceptanceOutcome.REJECTED if is_detected else AcceptanceOutcome.ACCEPTED
            )
            reports[defect.id] = _quality_report(
                f"run_{defect.id}", outcome, program_id=defect.id
            )
        elif defect.category == "compile_error":
            reports[defect.id] = _quality_report(
                f"run_{defect.id}",
                AcceptanceOutcome.REJECTED,
                program_id=defect.id,
                compilation_passed=False,
            )
        elif defect.category == "equivalent_mutant":
            reports[defect.id] = _quality_report(
                f"run_{defect.id}", AcceptanceOutcome.ACCEPTED, program_id=defect.id
            )
        else:  # inconclusive
            reports[defect.id] = _quality_report(
                f"run_{defect.id}", AcceptanceOutcome.INCONCLUSIVE, program_id=defect.id
            )
    engine = _FakeQualityEngine(bundle, reports)
    return TestQualityEngine.evaluate(engine, "lamp_latch")


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    detected=st.integers(min_value=0, max_value=6),
    missed=st.integers(min_value=0, max_value=6),
    compile_error=st.integers(min_value=0, max_value=6),
    equivalent_mutant=st.integers(min_value=0, max_value=6),
    inconclusive=st.integers(min_value=0, max_value=6),
)
def test_property_test_quality_detection_rate_formula_and_bounds(
    detected: int,
    missed: int,
    compile_error: int,
    equivalent_mutant: int,
    inconclusive: int,
) -> None:
    report = _evaluate_quality_counts(
        detected=detected,
        missed=missed,
        compile_error=compile_error,
        equivalent_mutant=equivalent_mutant,
        inconclusive=inconclusive,
    )
    valid = detected + missed
    assert report.total_samples == valid + compile_error + equivalent_mutant + inconclusive
    assert report.valid_non_equivalent_count == valid
    assert report.detected_count == detected
    assert report.missed_count == missed
    assert report.compile_error_count == compile_error
    assert report.equivalent_mutant_count == equivalent_mutant
    assert report.inconclusive_count == inconclusive
    assert report.reference_passed is True
    assert report.missed_sample_ids == [
        item.sample_id for item in report.items if item.observed_category.value == "valid_non_equivalent" and not item.detected
    ]

    if valid == 0:
        assert report.detection_rate is None
        assert report.detection_rate_pct is None
    else:
        assert report.detection_rate == pytest.approx(detected / valid)
        assert 0.0 <= report.detection_rate <= 1.0
        assert report.detection_rate_pct == pytest.approx(round(detected / valid * 100.0, 2))


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    detected=st.integers(min_value=0, max_value=6),
    missed=st.integers(min_value=0, max_value=6),
    extra_compile=st.integers(min_value=0, max_value=6),
    extra_equiv=st.integers(min_value=0, max_value=6),
    extra_inconcl=st.integers(min_value=0, max_value=6),
)
def test_property_excluded_samples_never_change_detection_rate(
    detected: int,
    missed: int,
    extra_compile: int,
    extra_equiv: int,
    extra_inconcl: int,
) -> None:
    base = _evaluate_quality_counts(detected=detected, missed=missed)
    augmented = _evaluate_quality_counts(
        detected=detected,
        missed=missed,
        compile_error=extra_compile,
        equivalent_mutant=extra_equiv,
        inconclusive=extra_inconcl,
    )
    assert base.detection_rate == augmented.detection_rate
    assert base.detection_rate_pct == augmented.detection_rate_pct
    assert base.detected_count == augmented.detected_count
    assert base.valid_non_equivalent_count == augmented.valid_non_equivalent_count
    assert base.missed_count == augmented.missed_count
    assert augmented.total_samples == base.total_samples + extra_compile + extra_equiv + extra_inconcl
    assert augmented.compile_error_count == extra_compile
    assert augmented.equivalent_mutant_count == extra_equiv
    assert augmented.inconclusive_count == extra_inconcl
