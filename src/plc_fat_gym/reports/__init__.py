"""Acceptance evidence reports: console, deterministic JSON and offline HTML.

Public surface::

    export_json_report(report, output_path, traces=None) -> Path
    export_html_report(report, output_path, traces=None) -> Path
    format_console_report(report) -> str
    export_quality_json_report(report, output_path) -> Path
    export_quality_html_report(report, output_path) -> Path
"""

from __future__ import annotations

from .html_report import (
    export_html_report,
    export_quality_html_report,
)
from .json_report import (
    CONSOLE_HEADER,
    DISCLAIMER,
    DISCLAIMER_EN,
    DISCLAIMER_ZH,
    SCHEMA_VERSION,
    build_trace_summary,
    export_json_report,
    export_quality_json_report,
    format_console_report,
    trace_sha256,
)

__all__ = [
    "CONSOLE_HEADER",
    "DISCLAIMER",
    "DISCLAIMER_EN",
    "DISCLAIMER_ZH",
    "SCHEMA_VERSION",
    "build_trace_summary",
    "export_html_report",
    "export_json_report",
    "export_quality_html_report",
    "export_quality_json_report",
    "format_console_report",
    "trace_sha256",
]
