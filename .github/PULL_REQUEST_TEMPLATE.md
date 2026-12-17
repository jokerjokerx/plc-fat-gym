## Summary

What problem does this change solve, and what user-visible behavior changes?

## Changes

- 

## Verification

Commands run and their results:

```bash
uv run pytest -q
```

Relevant artifacts, trace hashes, or manual checks:

## Checklist

- [ ] The pure-virtual boundary is preserved (no real PLC, fieldbus, hardware, or target-address capability).
- [ ] `import mcp` remains confined to `src/plc_fat_gym/mcp_server/`; core and adapter layers stay decoupled.
- [ ] Tests and docs are updated; coverage stays at or above the 80% gate.
- [ ] Defect samples remain human-reviewed, with observation-first category handling and a strict detection denominator.
- [ ] `uv run python examples/minimal_fat_demo.py` still reports `REJECTED -> ACCEPTED`.
- [ ] README, CHANGELOG, and relevant docs are updated for user-visible changes.
- [ ] No GPL, source-available, or unlicensed code was copied into the MIT core.
- [ ] Security-sensitive changes follow `SECURITY.md`; no real plant data, credentials, or private keys are included.
- [ ] I followed `CODE_OF_CONDUCT.md`.
