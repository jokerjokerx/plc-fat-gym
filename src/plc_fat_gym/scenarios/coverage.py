"""Static inventory of what the scenario author actually put in `expect:`."""

from __future__ import annotations

from typing import TypedDict

from .schema import ScenarioBundle


class OutputChecks(TypedDict):
    output: str
    type: str
    assertion_count: int
    case_ids: list[str]
    expected_bool_values: list[bool] | None


class AssertionInventory(TypedDict):
    scenario_id: str
    kind: str
    declared_outputs: int
    asserted_outputs: int
    unasserted_outputs: list[str]
    single_state_bool_outputs: list[str]
    cases_without_assertions: list[str]
    outputs: list[OutputChecks]


def assertion_inventory(bundle: ScenarioBundle) -> AssertionInventory:
    """Count explicit expected values, not stimuli, initial values or implied holds."""
    outputs: dict[str, OutputChecks] = {
        name: OutputChecks(
            output=name,
            type=spec.type,
            assertion_count=0,
            case_ids=[],
            expected_bool_values=[] if spec.type == "BOOL" else None,
        )
        for name, spec in bundle.spec.outputs.items()
    }
    cases_without_assertions = []
    for case in bundle.tests.test_cases:
        seen: set[str] = set()
        for step in case.steps:
            for name, value in step.expect.items():
                row = outputs[name]  # ScenarioLoader validates output names.
                row["assertion_count"] += 1
                if name not in seen:
                    row["case_ids"].append(case.id)
                    seen.add(name)
                states = row["expected_bool_values"]
                if states is not None and type(value) is bool and value not in states:
                    states.append(value)
        if not seen:
            cases_without_assertions.append(case.id)

    for row in outputs.values():
        if (states := row["expected_bool_values"]) is not None:
            states.sort()
    missing = [name for name, row in outputs.items() if not row["assertion_count"]]
    return AssertionInventory(
        scenario_id=bundle.spec.id,
        kind="static_output_assertions",
        declared_outputs=len(outputs),
        asserted_outputs=len(outputs) - len(missing),
        unasserted_outputs=missing,
        single_state_bool_outputs=[
            name for name, row in outputs.items()
            if row["expected_bool_values"] is not None and len(row["expected_bool_values"]) == 1
        ],
        cases_without_assertions=cases_without_assertions,
        outputs=list(outputs.values()),
    )
