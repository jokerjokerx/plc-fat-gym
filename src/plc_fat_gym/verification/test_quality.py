"""Defect-sample test-quality evaluation with a strict detection-rate denominator.

Only samples observed as ``valid_non_equivalent`` count towards the
denominator of the detection rate.  Compile errors, equivalent mutants and
inconclusive executions are recorded as separate buckets and never inflate or
dilute the rate.
"""

from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from ..backends.base import Diagnostic
from ..core.session import compute_sha256
from .assertions import (
    AcceptanceOutcome,
    AssertionFailure,
    ScenarioRunReport,
    Verdict,
)

if TYPE_CHECKING:  # pragma: no cover - typing only, avoids an import cycle
    from ..core.engine import AcceptanceEngine


class DefectCategory(StrEnum):
    """Observed / declared classification of a defect sample."""

    VALID_NON_EQUIVALENT = "valid_non_equivalent"
    COMPILE_ERROR = "compile_error"
    EQUIVALENT_MUTANT = "equivalent_mutant"
    INCONCLUSIVE = "inconclusive"


class DefectEvaluationItem(BaseModel):
    """Evaluation record for one defective-example sample."""

    sample_id: str
    file: str
    name: str
    source_sha256: str
    declared_category: DefectCategory
    observed_category: DefectCategory
    detected: bool
    outcome: AcceptanceOutcome
    failing_test_cases: list[str] = Field(default_factory=list)
    observed_case_ids: list[str] = Field(default_factory=list)
    declaration_matches_observation: bool = True
    first_failure: AssertionFailure | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class TestQualityReport(BaseModel):
    """Aggregated test-quality report for one scenario."""

    __test__ = False

    scenario_id: str
    backend_name: str
    backend_version: str
    reference_passed: bool
    reference_outcome: AcceptanceOutcome | None = None
    total_samples: int
    valid_non_equivalent_count: int
    detected_count: int
    missed_count: int
    compile_error_count: int
    equivalent_mutant_count: int
    inconclusive_count: int
    detection_rate: float | None = None
    detection_rate_pct: float | None = None
    missed_sample_ids: list[str] = Field(default_factory=list)
    items: list[DefectEvaluationItem] = Field(default_factory=list)


class TestQualityEngine:
    """Runs reference + defective samples and computes the strict detection rate."""

    __test__ = False

    @staticmethod
    def evaluate(
        engine: "AcceptanceEngine",
        scenario_id: str,
        backend: str = "ironplc",
        scan_interval_ms: int | None = None,
        seed: int = 42,
    ) -> TestQualityReport:
        bundle = engine.get_scenario(scenario_id)

        backend_name = (backend or "ironplc").strip().lower() or "ironplc"
        backend_version = ""
        reference_passed = False
        reference_outcome: AcceptanceOutcome | None = None

        if bundle.reference_source is not None:
            reference_report: ScenarioRunReport = engine.run_scenario(
                scenario_id,
                bundle.reference_source,
                program_id="reference",
                backend=backend,
                scan_interval_ms=scan_interval_ms,
                seed=seed,
                save_artifacts=False,
            )
            reference_outcome = reference_report.outcome
            reference_passed = reference_report.outcome == AcceptanceOutcome.ACCEPTED
            backend_name = reference_report.backend_name or backend_name
            backend_version = reference_report.backend_version or backend_version

        manifest = bundle.defects_manifest
        defects = list(manifest.defects) if manifest is not None else []

        items: list[DefectEvaluationItem] = []
        for defect in defects:
            source = bundle.defective_sources.get(defect.id, "")
            source_sha256 = compute_sha256(source)
            report: ScenarioRunReport = engine.run_scenario(
                scenario_id,
                source,
                program_id=defect.id,
                backend=backend,
                scan_interval_ms=scan_interval_ms,
                seed=seed,
                save_artifacts=False,
            )
            if reference_outcome is None and not backend_version:
                backend_name = report.backend_name or backend_name
                backend_version = report.backend_version or backend_version
            elif not backend_version:
                backend_version = report.backend_version or backend_version

            declared_category = DefectCategory(defect.category)
            observed_case_ids = [result.test_case_id for result in report.test_results]

            if not report.compilation_passed:
                observed_category = DefectCategory.COMPILE_ERROR
                detected = False
            elif report.outcome == AcceptanceOutcome.REJECTED:
                # Observation beats declaration: a sample declared equivalent
                # that is rejected by the suite was in fact detected.
                observed_category = DefectCategory.VALID_NON_EQUIVALENT
                detected = True
            elif report.outcome == AcceptanceOutcome.ACCEPTED:
                if declared_category == DefectCategory.EQUIVALENT_MUTANT:
                    # The suite ran the candidate and observed PASS on every
                    # case; the declared equivalences is corroborated.
                    observed_category = DefectCategory.EQUIVALENT_MUTANT
                else:
                    observed_category = DefectCategory.VALID_NON_EQUIVALENT
                detected = False
            else:
                observed_category = DefectCategory.INCONCLUSIVE
                detected = False

            failing_test_cases = [
                result.test_case_id
                for result in report.test_results
                if result.verdict == Verdict.FAIL
            ]

            diagnostics: list[Diagnostic] = []
            if not report.compilation_passed:
                diagnostics.extend(report.compile_diagnostics)
            else:
                for result in report.test_results:
                    if result.verdict in (Verdict.ERROR, Verdict.UNSUPPORTED):
                        diagnostics.extend(result.diagnostics)

            items.append(
                DefectEvaluationItem(
                    sample_id=defect.id,
                    file=defect.file,
                    name=defect.name,
                    source_sha256=source_sha256,
                    declared_category=declared_category,
                    observed_category=observed_category,
                    detected=detected,
                    outcome=report.outcome,
                    failing_test_cases=failing_test_cases,
                    observed_case_ids=observed_case_ids,
                    declaration_matches_observation=(declared_category == observed_category),
                    first_failure=report.first_failure,
                    diagnostics=diagnostics,
                )
            )

        if not backend_version:
            backend_version = TestQualityEngine._probe_backend_version(
                engine, backend_name
            )

        valid_items = [
            item
            for item in items
            if item.observed_category == DefectCategory.VALID_NON_EQUIVALENT
        ]
        detected_items = [item for item in valid_items if item.detected]
        missed_items = [item for item in valid_items if not item.detected]

        valid_count = len(valid_items)
        detected_count = len(detected_items)
        if valid_count == 0:
            detection_rate: float | None = None
            detection_rate_pct: float | None = None
        else:
            detection_rate = detected_count / valid_count
            detection_rate_pct = round(detection_rate * 100.0, 2)

        return TestQualityReport(
            scenario_id=scenario_id,
            backend_name=backend_name,
            backend_version=backend_version,
            reference_passed=reference_passed,
            reference_outcome=reference_outcome,
            total_samples=len(items),
            valid_non_equivalent_count=valid_count,
            detected_count=detected_count,
            missed_count=len(missed_items),
            compile_error_count=sum(
                1
                for item in items
                if item.observed_category == DefectCategory.COMPILE_ERROR
            ),
            equivalent_mutant_count=sum(
                1
                for item in items
                if item.observed_category == DefectCategory.EQUIVALENT_MUTANT
            ),
            inconclusive_count=sum(
                1
                for item in items
                if item.observed_category == DefectCategory.INCONCLUSIVE
            ),
            detection_rate=detection_rate,
            detection_rate_pct=detection_rate_pct,
            missed_sample_ids=[item.sample_id for item in missed_items],
            items=items,
        )

    @staticmethod
    def _probe_backend_version(engine: Any, backend_name: str) -> str:
        """Best-effort version probe when no sample produced a run report."""

        try:
            for caps in engine.list_backends():
                if caps.backend_name == backend_name:
                    return caps.backend_version
        except Exception:  # pragma: no cover - fake engines / unavailable backend
            pass
        return "unavailable"


__all__ = [
    "DefectCategory",
    "DefectEvaluationItem",
    "TestQualityEngine",
    "TestQualityReport",
]
