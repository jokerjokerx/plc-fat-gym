# What did two normal tests miss in a virtual counter?

**2 of 5 known defects were detected by the two normal cases; all 5 were detected by the full nine-case suite.** Both runs used the same shipped programs and the same IronPLC 0.241.0 virtual toolchain.

## Fixed inputs and observed results

Use source revision [`6c25d3b5`](https://github.com/jokerjokerx/plc-fat-gym/tree/6c25d3b506db74aea29b03efc5ca642fbcaad69d). This is a source commit, not a release. `auto_counter_004` is the first built-in scenario by ID. The smaller suite takes every `category: normal` entry in its [YAML](https://github.com/jokerjokerx/plc-fat-gym/blob/6c25d3b506db74aea29b03efc5ca642fbcaad69d/scenarios/auto_counter_004/tests.yaml): `tc02_enable_single_count` and `tc05_reach_target_full`. The larger suite takes all nine entries. Both use the declared scan interval and seed 42. The comparison includes all five samples in the [defect manifest](https://github.com/jokerjokerx/plc-fat-gym/blob/6c25d3b506db74aea29b03efc5ca642fbcaad69d/scenarios/auto_counter_004/defective_examples/manifest.yaml), all labeled `valid_non_equivalent`, plus the shipped `reference.st` as a separate control.

| Sample | Normal cases: passed | Full suite: passed | Cases that detected a miss from the smaller suite |
|---|---:|---:|---|
| Reference (not a defect) | 2/2 | 9/9 | — |
| `level_triggered_bug` | 2/2 | 7/9 | `tc03_level_hold_no_repeat`, `tc07_reset_pulse_conflict` |
| `off_by_one_full` | 1/2 | 6/9 | Already caught by `tc05_reach_target_full` |
| `no_reset_clear` | 2/2 | 7/9 | `tc06_reset_clears_and_recounts`, `tc08_full_stops_counting_and_reset` |
| `counts_when_disabled` | 2/2 | 8/9 | `tc04_disabled_ignores_pulses` |
| `ignores_full_stop` | 1/2 | 6/9 | Already caught by `tc05_reach_target_full` |
| **Defect samples with an assertion failure** | **2/5** | **5/5** | **3 additional detections** |

Detection means a recorded case verdict of `FAIL`, not merely a nonzero exit or a `REJECTED` outcome. There were no compilation failures, other errors, unsupported cases or inconclusive results in either group. The reference passed independently in both groups. These are hand-curated, known defects in one virtual scenario, not a blind benchmark or an estimate for unknown defects. This is not evidence of hardware behavior, on-site FAT/SAT, or functional-safety certification.

## Reproduce using the existing Python API

In a separate checkout of the pinned revision, [install IronPLC 0.241.0](../README.md#install-ironplc-v02410), then run `uv sync --frozen` and `uv run --no-sync plc-fat-gym doctor`. Save the following as `compare_counter.py` and run `uv run --no-sync python compare_counter.py` from the checkout. It reads the shipped programs unchanged and keeps local run artifacts under `artifacts/counter-comparison/`.

```python
from plc_fat_gym import AcceptanceEngine, Verdict
from plc_fat_gym.scenarios import ScenarioLoader

scenario = "auto_counter_004"
bundle = ScenarioLoader().load_scenario(scenario)
normal = [c.id for c in bundle.tests.test_cases if c.category == "normal"]
assert len(normal) == 2 and len(bundle.tests.test_cases) == 9
assert bundle.reference_source is not None and len(bundle.defective_sources) == 5
programs = {"reference": bundle.reference_source, **bundle.defective_sources}

with AcceptanceEngine(artifacts_dir="artifacts/counter-comparison") as engine:
    for arm, case_ids in [("normal", normal), ("full", None)]:
        detections = 0
        for sample, source in programs.items():
            run = engine.run_scenario(scenario, source, test_case_ids=case_ids, seed=42)
            failed = [c.test_case_id for c in run.test_results if c.verdict == Verdict.FAIL]
            other = [c.verdict.value for c in run.test_results
                     if c.verdict not in {Verdict.PASS, Verdict.FAIL}]
            status = ("compile failed or unavailable" if not run.compilation_passed else
                      "incomplete or undecidable" if other or run.total_cases != len(run.selected_case_ids)
                      else run.outcome.value)
            print(arm, sample, f"{run.passed_cases}/{run.total_cases}", status, failed, other)
            if sample != "reference" and run.compilation_passed and failed:
                detections += 1
        print(f"{arm}: {detections}/{len(bundle.defective_sources)} fixed samples detected")
```
