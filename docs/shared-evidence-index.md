# Shared Evidence Index Adapter (ADR-04)

`plc_fat_gym.evidence_index` is a pure-stdlib adapter that produces and validates
independent `ToolEvidenceEntry` records conforming to `cnc-gate` ADR-04.

## Boundaries

- **Independent verdict only**: Entries record `plc-fat-gym`'s own `declared_scope`
  and `independent_status` (for example `ACCEPTED` under a pinned virtual backend,
  dialect, and scenario version).
- **No unified green light**: Forbidden keys such as `overall_green`, `overall_pass`,
  `unified_verdict`, and `machine_approved` are rejected fail-closed.
- **No raw ST source embedding**: `st_source` and related raw source keys are rejected.
- **No local path leakage**: `artifact_ref` must be a relative or opaque reference
  (absolute paths, UNC paths, and `..` traversal are rejected), paired with a
  real 64-character lowercase SHA-256 digest of the referenced artifact.

## Example

```python
from pathlib import Path
from plc_fat_gym.evidence_index import build_plc_fat_evidence_entry

entry = build_plc_fat_evidence_entry(
    Path("reports/fat_run.json"),
    declared_scope="virtual_iec61131_st_ironplc_v0.241.0",
    independent_status="ACCEPTED",
    artifact_ref="reports/fat_run.json",
)
```
