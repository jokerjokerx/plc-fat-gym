# What did two normal tests miss in a virtual counter?

**The two normal cases detected 2 of 5 known defects; the five boundary cases and the full nine-case suite each detected all 5.** All three groups ran the same shipped programs under IronPLC 0.241.0.

## Fixed inputs and observed results

Use source revision [`f4853aae`](https://github.com/jokerjokerx/plc-fat-gym/tree/f4853aae32e1450a922f0f528d2e03b877da980e). This is a source commit, not a release. `auto_counter_004` is the first built-in scenario by ID. Select all entries marked `category: normal` or `category: boundary` for the two subsets in the [YAML](https://github.com/jokerjokerx/plc-fat-gym/blob/f4853aae32e1450a922f0f528d2e03b877da980e/scenarios/auto_counter_004/tests.yaml); the full suite takes all nine entries. The categories were fixed before running this comparison; cases were not selected by which defects they detected. All groups use the declared scan interval and seed 42. The comparison includes all five samples in the [defect manifest](https://github.com/jokerjokerx/plc-fat-gym/blob/f4853aae32e1450a922f0f528d2e03b877da980e/scenarios/auto_counter_004/defective_examples/manifest.yaml), all labeled `valid_non_equivalent`, plus the shipped `reference.st` as a separate control.

| Sample | Normal cases: passed | Boundary cases: passed | Full suite: passed |
|---|---:|---:|---:|
| Reference (not a defect) | 2/2 | 5/5 | 9/9 |
| `level_triggered_bug` | 2/2 | 3/5 | 7/9 |
| `off_by_one_full` | 1/2 | 4/5 | 6/9 |
| `no_reset_clear` | 2/2 | 4/5 | 7/9 |
| `counts_when_disabled` | 2/2 | 4/5 | 8/9 |
| `ignores_full_stop` | 1/2 | 4/5 | 6/9 |
| **Defect samples detected** | **2/5** | **5/5** | **5/5** |
| Case results across the five defects | 10 | 25 | 45 |
| Virtual scans across the five defects | 100 | 240 | 420 |

The boundary group caught the three misses from the normal group: held-high and simultaneous-event cases (`tc03`, `tc07`), state after reset (`tc08`), and pulses while disabled (`tc04`). The two count-limit defects found by the normal group (`tc05`) also failed `tc08` in the boundary group. In this fixed sample set, the boundary selection matched the full suite's detection count with **44% fewer case results and 43% fewer virtual scans** (reference runs excluded from both totals). This describes the simulated test workload, not wall-clock speed or permission to drop cases from acceptance.

Detection means a recorded case verdict of `FAIL`, not merely a nonzero exit or a `REJECTED` outcome. There were no compilation failures, other errors, unsupported cases or inconclusive results in any group. The reference passed independently in every group. These are hand-curated, known defects in one virtual scenario, not a blind benchmark or an estimate for unknown defects. This is not evidence of hardware behavior, on-site FAT/SAT, or functional-safety certification.

## Reproduce using the existing Python API

Start from a new checkout and use the pinned source (Python 3.12 and `uv`):

```bash
git clone https://github.com/jokerjokerx/plc-fat-gym.git plc-counter-evidence
cd plc-counter-evidence
git checkout --detach f4853aae32e1450a922f0f528d2e03b877da980e
uv sync --frozen --python 3.12
```

[Install IronPLC 0.241.0](../README.md#install-ironplc-v02410) and confirm `uv run --no-sync plc-fat-gym doctor` is ready. Save the following as `compare_counter.py` and run `uv run --no-sync python compare_counter.py` from the checkout. It reads the shipped programs unchanged and keeps local run artifacts under `artifacts/counter-comparison/`.

```python
from plc_fat_gym import AcceptanceEngine, Verdict
from plc_fat_gym.scenarios import ScenarioLoader

scenario = "auto_counter_004"
bundle = ScenarioLoader().load_scenario(scenario)
normal = [c.id for c in bundle.tests.test_cases if c.category == "normal"]
boundary = [c.id for c in bundle.tests.test_cases if c.category == "boundary"]
assert (len(normal), len(boundary), len(bundle.tests.test_cases)) == (2, 5, 9)
assert bundle.reference_source is not None and len(bundle.defective_sources) == 5
programs = {"reference": bundle.reference_source, **bundle.defective_sources}

with AcceptanceEngine(artifacts_dir="artifacts/counter-comparison") as engine:
    for arm, case_ids in [("normal", normal), ("boundary", boundary), ("full", None)]:
        detections = case_results = virtual_scans = 0
        for sample, source in programs.items():
            run = engine.run_scenario(scenario, source, test_case_ids=case_ids, seed=42)
            failed = [c.test_case_id for c in run.test_results if c.verdict == Verdict.FAIL]
            other = [c.verdict.value for c in run.test_results
                     if c.verdict not in {Verdict.PASS, Verdict.FAIL}]
            status = ("compile failed or unavailable" if not run.compilation_passed else
                      "incomplete or undecidable" if other or run.total_cases != len(run.selected_case_ids)
                      else run.outcome.value)
            print(arm, sample, f"{run.passed_cases}/{run.total_cases}", status, failed, other)
            if sample != "reference":
                detections += bool(run.compilation_passed and failed)
                case_results += len(run.test_results)
                virtual_scans += sum(c.completed_scans for c in run.test_results)
        print(f"{arm}: {detections}/{len(bundle.defective_sources)} fixed samples detected; "
              f"{case_results} case results; {virtual_scans} virtual scans")
```
