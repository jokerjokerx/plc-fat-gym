"""JUnit XML view of a virtual acceptance run for CI test dashboards."""

from __future__ import annotations

import re
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

from ..backends.base import Diagnostic
from ..verification.assertions import AcceptanceOutcome, ScenarioRunReport, Verdict
from .evidence import ReportEvidenceError, atomic_write_bytes
from .json_report import DISCLAIMER_EN

# ElementTree escapes markup but does not replace characters forbidden by XML 1.0.
_INVALID_XML = re.compile(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def _text(value: str) -> str:
    return _INVALID_XML.sub("\ufffd", value)


def _diagnostics(items: list[Diagnostic]) -> list[str]:
    return [f"{d.code}: {d.message}" if d.code else d.message for d in items]


def _output_path(run_dir: Path) -> Path:
    # The CLI has already resolved the managed run directory. Preserve the literal
    # final component for lstat and atomic replacement; never resolve it as a link.
    path = run_dir / "junit.xml"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    except OSError as exc:
        raise ReportEvidenceError(f"cannot inspect JUnit output: {path}") from exc
    if (not stat.S_ISREG(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ReportEvidenceError(f"JUnit output is not a regular file: {path}")
    return path


def export_junit_report(report: ScenarioRunReport, run_dir: Path) -> Path:
    """Project case verdicts to JUnit without converting missing evidence into a pass."""
    output_path = _output_path(run_dir)
    name = report.scenario_id
    if report.case_scope != "full":
        name += f" [{report.case_scope_summary()}]"
    suite = ET.Element("testsuite", name=_text(name))
    properties = ET.SubElement(suite, "properties")
    for key, value in (
        ("run_id", report.run_id), ("program_id", report.program_id),
        ("outcome", report.outcome.value), ("disclaimer", DISCLAIMER_EN),
        ("case_scope", report.case_scope), ("case_scope_summary", report.case_scope_summary()),
    ):
        ET.SubElement(properties, "property", name=key, value=_text(value))

    for result in report.test_results:
        case = ET.SubElement(suite, "testcase", classname=_text(report.scenario_id),
                             name=_text(result.test_case_id))
        verdict = result.verdict
        if verdict == Verdict.PASS:
            continue
        tag = {Verdict.FAIL: "failure", Verdict.ERROR: "error",
               Verdict.UNSUPPORTED: "skipped", Verdict.INCONCLUSIVE: "skipped"}[verdict]
        lines = [
            f"scan {f.scan}: {f.variable} expected {f.expected!r}, got {f.actual!r}; {f.message}"
            for f in result.failures
        ]
        lines.extend(_diagnostics(result.diagnostics))
        message = lines[0] if lines else result.termination_reason or verdict.value
        node = ET.SubElement(case, tag, type=verdict.value, message=_text(message))
        node.text = _text("\n".join(lines)) if lines else None

    if report.outcome != AcceptanceOutcome.ACCEPTED and not (
        suite.findall("testcase/failure") or suite.findall("testcase/error")
    ):
        # No case ran after a compile failure; all-skipped or truncated runs
        # also must not appear green in consumers that ignore suite properties.
        case = ET.SubElement(suite, "testcase", classname=_text(report.scenario_id + ".run"),
                             name="acceptance_gate")
        node = ET.SubElement(case, "error", type=report.outcome.value,
                             message=_text(f"{report.outcome.value}: {report.termination_reason}"))
        node.text = _text("\n".join(_diagnostics(report.compile_diagnostics + report.run_diagnostics)))

    for attr, path in (("tests", "testcase"), ("failures", "testcase/failure"),
                       ("errors", "testcase/error"), ("skipped", "testcase/skipped")):
        suite.set(attr, str(len(suite.findall(path))))
    ET.indent(suite)
    return atomic_write_bytes(output_path, ET.tostring(suite, encoding="utf-8", xml_declaration=True) + b"\n")
