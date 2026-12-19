"""Self-contained, XSS-safe HTML acceptance and test-quality reports.

Every HTML document is a single offline file with inline CSS only: no CDN,
no external fonts, no scripts, no network references.  All strings that can
originate from untrusted candidate programs, diagnostics, variable values or
requirement descriptions pass through Jinja2 auto-escaping; nothing is ever
marked safe except the module's own static stylesheet.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from jinja2 import Environment, StrictUndefined
from markupsafe import Markup

from ..backends.base import ScanTraceRow
from ..verification.assertions import ScenarioRunReport
from ..verification.test_quality import TestQualityReport
from .json_report import (
    DISCLAIMER,
    export_quality_json_report,
)
from .evidence import (
    atomic_write_text,
    case_requires_trace,
    quality_failure_reasons,
    quality_status,
    validate_trace_bundle,
)

# --------------------------------------------------------------------------- helpers

_JINJA = Environment(autoescape=True, undefined=StrictUndefined, trim_blocks=True, lstrip_blocks=True)


def _fmt_value(value: Any) -> str:
    """Deterministic, human-readable rendering for expected / actual values."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(value)


def _fmt_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return repr(value)


def _coerce_rows(rows: Any) -> list[ScanTraceRow]:
    out: list[ScanTraceRow] = []
    for row in rows or []:
        if isinstance(row, ScanTraceRow):
            out.append(row)
        elif isinstance(row, dict):
            out.append(ScanTraceRow.model_validate(row))
    return out


_OUTCOME_CLASS = {
    "ACCEPTED": "ok",
    "REJECTED": "bad",
    "ERROR": "warn",
    "UNSUPPORTED": "violet",
    "INCONCLUSIVE": "neutral",
}

_VERDICT_CLASS = {
    "PASS": "ok",
    "FAIL": "bad",
    "ERROR": "warn",
    "UNSUPPORTED": "violet",
    "INCONCLUSIVE": "neutral",
}


def _diag_view(diagnostic: Any) -> dict[str, Any]:
    severity = str(getattr(diagnostic, "severity", "error")).lower()
    if severity not in {"error", "warning", "info"}:
        severity = "error"
    location = "—"
    if getattr(diagnostic, "line", None) is not None:
        location = f"line {diagnostic.line}"
        if getattr(diagnostic, "column", None) is not None:
            location += f", col {diagnostic.column}"
    return {
        "severity": severity.upper(),
        "severity_class": severity,
        "code": diagnostic.code or "—",
        "location": location,
        "message": diagnostic.message,
    }


def _failure_view(failure: Any) -> dict[str, Any]:
    timestamp = "—"
    if failure.timestamp_ms is not None:
        timestamp = f"{failure.timestamp_ms} ms"
    tolerance = "—"
    if failure.tolerance is not None:
        tolerance = f"{failure.tolerance:g}"
    return {
        "case_id": failure.test_case_id,
        "scan": failure.scan,
        "timestamp": timestamp,
        "variable": failure.variable,
        "expected": _fmt_value(failure.expected),
        "actual": _fmt_value(failure.actual),
        "var_type": failure.var_type,
        "tolerance": tolerance,
        "message": failure.message,
    }


# --------------------------------------------------------------------------- CSS

_BASE_CSS: str = """
:root {
  --bg: #eef2f5;
  --surface: #ffffff;
  --ink: #14202b;
  --muted: #5d6d7c;
  --line: #d7e0e8;
  --line-strong: #b9c6d2;
  --navy: #0f1d2b;
  --navy-2: #17324a;
  --ok: #0f7b3e;
  --ok-bg: #e6f5ec;
  --bad: #b42318;
  --bad-bg: #fdecea;
  --warn: #b54708;
  --warn-bg: #fff3e2;
  --violet: #5936b8;
  --violet-bg: #efeaff;
  --neutral: #475467;
  --neutral-bg: #edf0f3;
  --mono: "Cascadia Code", "SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace;
  --sans: "Segoe UI", "PingFang SC", "Microsoft YaHei", "Noto Sans SC", system-ui, -apple-system, sans-serif;
}
* { box-sizing: border-box; }
html { -webkit-text-size-adjust: 100%; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font-family: var(--sans);
  font-size: 14px;
  line-height: 1.55;
}
.wrap { max-width: 1240px; margin: 0 auto; padding: 0 24px; }
.hero {
  background: linear-gradient(135deg, var(--navy) 0%, var(--navy-2) 100%);
  color: #f3f7fa;
  padding: 30px 0 26px;
  border-bottom: 5px solid var(--accent, #5b7c99);
}
.hero.tone-ok { --accent: #2fbf71; }
.hero.tone-bad { --accent: #e5484d; }
.hero.tone-warn { --accent: #f59e0b; }
.hero.tone-violet { --accent: #8b6cf0; }
.hero.tone-neutral { --accent: #8fa3b5; }
.eyebrow {
  font-size: 11px;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: #9fb6c8;
  margin-bottom: 6px;
}
.hero h1 { margin: 0 0 14px; font-size: 26px; font-weight: 650; letter-spacing: 0.01em; }
.hero h1 .sep { color: #7f97aa; font-weight: 400; margin: 0 6px; }
.hero-row { display: flex; flex-wrap: wrap; align-items: center; gap: 14px; }
.verdict-badge {
  display: inline-block;
  padding: 6px 16px;
  border-radius: 4px;
  font-family: var(--mono);
  font-weight: 700;
  font-size: 15px;
  letter-spacing: 0.08em;
  background: var(--accent, #8fa3b5);
  color: #06121c;
}
.hero.tone-bad .verdict-badge, .hero.tone-violet .verdict-badge { color: #ffffff; }
.hero-sub { color: #c9d7e3; font-size: 14px; }
.hero-metric { font-family: var(--mono); font-size: 34px; font-weight: 700; letter-spacing: 0.02em; }
main.wrap { padding-top: 24px; padding-bottom: 34px; }
h2 {
  margin: 0 0 14px;
  font-size: 15px;
  font-weight: 650;
  letter-spacing: 0.03em;
  color: var(--ink);
  padding-bottom: 8px;
  border-bottom: 2px solid var(--line);
}
h2 .en { color: var(--muted); font-weight: 400; margin-left: 8px; font-size: 12px; letter-spacing: 0.04em; }
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 12px;
  margin-bottom: 20px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--line);
  border-top: 3px solid var(--line-strong);
  border-radius: 5px;
  padding: 12px 14px 11px;
  min-width: 0;
}
.card-label {
  font-size: 10.5px;
  letter-spacing: 0.11em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 5px;
}
.card-value {
  font-size: 15px;
  font-weight: 600;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.card-value.mono { font-family: var(--mono); font-size: 12px; line-height: 1.45; }
.card-value.ok { color: var(--ok); }
.card-value.bad { color: var(--bad); }
.card-value.warn { color: var(--warn); }
.card-sub {
  margin-top: 4px;
  font-size: 11px;
  color: var(--muted);
  font-family: var(--mono);
  overflow-wrap: anywhere;
  word-break: break-word;
}
.panel {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 5px;
  padding: 18px 18px 16px;
  margin-bottom: 18px;
  box-shadow: 0 1px 2px rgba(15, 29, 43, 0.04);
}
.panel.accent-ok { border-left: 4px solid var(--ok); }
.panel.accent-bad { border-left: 4px solid var(--bad); }
.panel.accent-warn { border-left: 4px solid var(--warn); }
.panel.accent-violet { border-left: 4px solid var(--violet); }
.panel.accent-neutral { border-left: 4px solid var(--neutral); }
.table-scroll { overflow-x: auto; }
table.grid { width: 100%; border-collapse: collapse; font-size: 13px; }
table.grid th {
  text-align: left;
  padding: 8px 10px;
  background: #f4f7fa;
  border-bottom: 2px solid var(--line-strong);
  font-size: 11px;
  letter-spacing: 0.07em;
  text-transform: uppercase;
  color: var(--muted);
  white-space: nowrap;
}
table.grid td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--line);
  vertical-align: top;
  overflow-wrap: anywhere;
  word-break: break-word;
}
table.grid tr:last-child td { border-bottom: none; }
table.grid tbody tr:nth-child(even) td { background: #fbfcfd; }
.mono { font-family: var(--mono); font-size: 12px; }
.muted { color: var(--muted); }
.empty { color: var(--muted); margin: 4px 0 0; font-size: 13px; }
.badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 3px;
  font-family: var(--mono);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.05em;
  white-space: nowrap;
}
.badge.ok, .badge.pass { background: var(--ok-bg); color: var(--ok); }
.badge.bad, .badge.fail { background: var(--bad-bg); color: var(--bad); }
.badge.warn, .badge.error { background: var(--warn-bg); color: var(--warn); }
.badge.violet, .badge.unsupported { background: var(--violet-bg); color: var(--violet); }
.badge.neutral, .badge.inconclusive { background: var(--neutral-bg); color: var(--neutral); }
.diag { font-family: var(--mono); font-size: 11px; font-weight: 700; }
.diag.error { color: var(--bad); }
.diag.warning { color: var(--warn); }
.diag.info { color: var(--muted); }
.ff-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
  gap: 10px 18px;
}
.ff-item { min-width: 0; }
.ff-label {
  font-size: 10.5px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 2px;
}
.ff-value { font-family: var(--mono); font-size: 13px; overflow-wrap: anywhere; word-break: break-word; }
.ff-value.bad { color: var(--bad); font-weight: 700; }
.ff-value.ok { color: var(--ok); font-weight: 700; }
.ff-message {
  margin-top: 12px;
  padding: 9px 12px;
  background: var(--bad-bg);
  border-left: 3px solid var(--bad);
  font-family: var(--mono);
  font-size: 12px;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.fail-list { margin: 0; padding: 0; list-style: none; }
.fail-list li {
  padding: 4px 0;
  border-bottom: 1px dashed var(--line);
  font-family: var(--mono);
  font-size: 12px;
  overflow-wrap: anywhere;
  word-break: break-word;
}
.fail-list li:last-child { border-bottom: none; }
.fail-list .fail-msg { color: var(--bad); }
details.trace {
  border: 1px solid var(--line);
  border-radius: 4px;
  margin-bottom: 8px;
  background: #fcfdfe;
}
details.trace summary {
  cursor: pointer;
  padding: 10px 12px;
  font-weight: 600;
  font-size: 13px;
  list-style-position: inside;
}
details.trace summary .pill { margin-left: 8px; }
details.trace[open] summary { border-bottom: 1px solid var(--line); background: #f4f7fa; }
.trace-body { padding: 0; }
table.trace-grid td { font-family: var(--mono); font-size: 11.5px; }
table.trace-grid td.io { max-width: 430px; white-space: normal; }
table.trace-grid tr.row-fail td { background: var(--bad-bg) !important; }
table.trace-grid tr.row-fail td.row-flag { color: var(--bad); font-weight: 700; }
.footer {
  border-top: 3px solid var(--navy);
  background: var(--navy);
  color: #b9cad9;
  padding: 18px 0 22px;
  font-size: 12px;
}
.footer strong { color: #f0f5f9; letter-spacing: 0.04em; }
.footer p { margin: 4px 0; }
.denom-formula {
  font-family: var(--mono);
  font-size: 14px;
  padding: 10px 14px;
  background: #f4f7fa;
  border: 1px solid var(--line);
  border-radius: 4px;
  margin: 4px 0 14px;
  overflow-wrap: anywhere;
}
.excluded-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 12px;
}
.excluded-card {
  border: 1px dashed var(--line-strong);
  border-radius: 4px;
  padding: 10px 12px;
  background: #fafbfc;
}
.excluded-card .count { font-family: var(--mono); font-size: 22px; font-weight: 700; color: var(--neutral); }
.excluded-card .tag { font-size: 11px; color: var(--muted); }
@media (max-width: 640px) {
  .wrap { padding: 0 14px; }
  .hero h1 { font-size: 20px; }
  .hero-metric { font-size: 26px; }
}
@media print {
  body { background: #ffffff; }
  .panel, .card { box-shadow: none; }
  details.trace { break-inside: auto; }
  details.trace > summary { break-after: avoid; }
  details.trace .trace-body { display: block !important; }
  .table-scroll { overflow: visible !important; }
  a { color: inherit; text-decoration: underline; }
}
"""


# --------------------------------------------------------------------------- templates

_ACCEPTANCE_TEMPLATE = _JINJA.from_string(
    """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title>
<style>{{ css|safe }}</style>
</head>
<body>
<header class="hero tone-{{ outcome_class }}">
  <div class="wrap">
    <div class="eyebrow">PLC-FAT-Gym · Factory Acceptance Evidence · Simulation-only</div>
    <h1>验收证据报告<span class="sep">/</span>Acceptance Report</h1>
    <div class="hero-row">
      <span class="verdict-badge">{{ outcome }}</span>
      <span class="hero-sub">{{ case_scope_summary }}</span>
      <span class="hero-sub"><span class="mono">{{ scenario_id }}</span> · {{ scenario_name }}</span>
    </div>
  </div>
</header>
<main class="wrap">

  <section class="cards" aria-label="Run metadata">
    {% for card in meta_cards %}
    <div class="card">
      <div class="card-label">{{ card.label }}</div>
      <div class="card-value {{ card.value_class }}">{{ card.value }}</div>
      {% if card.sub %}<div class="card-sub">{{ card.sub }}</div>{% endif %}
    </div>
    {% endfor %}
  </section>

  <section class="panel accent-{{ outcome_class }}" aria-label="Compile diagnostics">
    <h2>编译诊断<span class="en">Compile Diagnostics</span></h2>
    {% if compile_diagnostics %}
    <div class="table-scroll">
      <table class="grid">
        <thead><tr><th scope="col">Severity</th><th scope="col">Code</th><th scope="col">Location</th><th scope="col">Message</th></tr></thead>
        <tbody>
        {% for d in compile_diagnostics %}
          <tr>
            <td><span class="diag {{ d.severity_class }}">{{ d.severity }}</span></td>
            <td class="mono">{{ d.code }}</td>
            <td class="mono">{{ d.location }}</td>
            <td>{{ d.message }}</td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
    {% else %}
    <p class="empty">无编译诊断。No compile diagnostics.</p>
    {% endif %}
  </section>

  <section class="panel {% if first_failure %}accent-bad{% else %}accent-neutral{% endif %}" aria-label="First failure">
    <h2>首次失败定位<span class="en">First Failure</span></h2>
    {% if first_failure %}
    <div class="ff-grid">
      <div class="ff-item"><div class="ff-label">Test Case / 用例</div><div class="ff-value">{{ first_failure.case_id }}</div></div>
      <div class="ff-item"><div class="ff-label">Scan / 扫描号</div><div class="ff-value">{{ first_failure.scan }}</div></div>
      <div class="ff-item"><div class="ff-label">Sim Time / 模拟时间戳</div><div class="ff-value">{{ first_failure.timestamp }}</div></div>
      <div class="ff-item"><div class="ff-label">Variable / 变量</div><div class="ff-value">{{ first_failure.variable }}</div></div>
      <div class="ff-item"><div class="ff-label">Expected / 期望值</div><div class="ff-value ok">{{ first_failure.expected }}</div></div>
      <div class="ff-item"><div class="ff-label">Actual / 实际值</div><div class="ff-value bad">{{ first_failure.actual }}</div></div>
      <div class="ff-item"><div class="ff-label">IEC Type / 容差</div><div class="ff-value">{{ first_failure.var_type }} · tol {{ first_failure.tolerance }}</div></div>
    </div>
    <div class="ff-message">{{ first_failure.message }}</div>
    {% else %}
    <p class="empty">未记录断言失败。No assertion failure recorded.</p>
    {% endif %}
  </section>

  <section class="panel" aria-label="Test case results">
    <h2>测试用例验收明细<span class="en">Test Case Results</span></h2>
    {% if test_results %}
    <div class="table-scroll">
      <table class="grid">
        <thead>
          <tr>
            <th scope="col">ID</th><th scope="col">Name</th><th scope="col">Category</th><th scope="col">Requirements</th>
            <th scope="col">Verdict</th><th scope="col">Scans</th><th scope="col">Termination</th><th scope="col">Failure Details</th>
          </tr>
        </thead>
        <tbody>
        {% for r in test_results %}
          <tr>
            <td class="mono">{{ r.test_case_id }}</td>
            <td>{{ r.name }}{% if r.name_en %}<div class="muted">{{ r.name_en }}</div>{% endif %}</td>
            <td>{{ r.category }}</td>
            <td class="mono">{{ r.requirement_ids or "—" }}</td>
            <td><span class="badge {{ r.verdict_class }}">{{ r.verdict }}</span></td>
            <td class="mono">{{ r.completed_scans }}</td>
            <td class="mono">{{ r.termination_reason or "—" }}</td>
            <td>
              {% if r.failures %}
              <ul class="fail-list">
                {% for f in r.failures %}
                <li>scan {{ f.scan }} · {{ f.variable }}: expected {{ f.expected }} → actual {{ f.actual }}
                  <div class="fail-msg">{{ f.message }}</div>
                </li>
                {% endfor %}
              </ul>
              {% endif %}
              {% if r.diagnostics %}
              <ul class="fail-list">
                {% for d in r.diagnostics %}
                <li><span class="diag {{ d.severity_class }}">{{ d.severity }}</span> {{ d.code }} {{ d.message }}</li>
                {% endfor %}
              </ul>
              {% endif %}
              {% if not r.failures and not r.diagnostics %}
              <span class="muted">—</span>
              {% endif %}
            </td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
    {% else %}
    <p class="empty">本次运行没有可评估的测试用例（编译失败或未选择用例）。No test-case results were produced.</p>
    {% endif %}
  </section>

  <section class="panel" aria-label="Per-scan trace timeline">
    <h2>逐扫描周期 I/O 时序轨迹<span class="en">Per-Scan Trace Timeline</span></h2>
    {% if has_traces %}
      {% for section in trace_sections %}
      <details class="trace" open>
        <summary>
          <span class="mono">{{ section.test_case_id }}</span>
          {% if section.name %} · {{ section.name }}{% endif %}
          <span class="badge {{ section.verdict_class }} pill">{{ section.verdict }}</span>
          {% if section.has_trace %}
          <span class="muted">({{ section.row_count }} scans)</span>
          {% else %}
          <span class="badge neutral pill">NO TRACE</span>
          {% endif %}
        </summary>
        {% if section.has_trace and section.rows %}
        <div class="table-scroll trace-body">
          <table class="grid trace-grid">
            <thead>
              <tr><th scope="col">Scan</th><th scope="col">Timestamp (ms)</th><th scope="col">Inputs</th><th scope="col">Outputs</th><th scope="col">Assert</th></tr>
            </thead>
            <tbody>
            {% for row in section.rows %}
              <tr{% if row.failed %} class="row-fail"{% endif %}>
                <td>{{ row.scan }}</td>
                <td>{{ row.timestamp_ms }}</td>
                <td class="io">{{ row.inputs_json }}</td>
                <td class="io">{{ row.outputs_json }}</td>
                <td class="row-flag">{% if row.failed %}FAIL{% else %}—{% endif %}</td>
              </tr>
            {% endfor %}
            </tbody>
          </table>
        </div>
        {% elif section.has_trace %}
        <div class="trace-body"><p class="empty" style="padding:10px 12px">该用例没有记录到轨迹行。No trace rows recorded for this test case.</p></div>
        {% else %}
        <div class="trace-body"><p class="empty" style="padding:10px 12px">{{ section.note }}</p></div>
        {% endif %}
      </details>
      {% endfor %}
      {% if not trace_sections and trace_message %}
      <p class="empty">{{ trace_message }}</p>
      {% endif %}
    {% else %}
    <p class="empty">本次导出未附带轨迹数据。No trace rows were attached to this export.</p>
    {% endif %}
  </section>

</main>
<footer class="footer">
  <div class="wrap">
    <p><strong>安全与认证边界声明 / Safety &amp; Certification Boundary</strong></p>
    <p>{{ disclaimer }}</p>
    <p>边界与安全说明（离线报告内嵌声明，不依赖外部链接）：docs/safety-boundaries.md</p>
    <p class="mono">run_id={{ run_id }} · program_sha256={{ program_sha256 }} · scenario_sha256={{ scenario_sha256 }}</p>
  </div>
</footer>
</body>
</html>
"""
)

_QUALITY_TEMPLATE = _JINJA.from_string(
    """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{ title }}</title>
<style>{{ css|safe }}</style>
</head>
<body>
<header class="hero tone-{{ tone }}">
  <div class="wrap">
    <div class="eyebrow">PLC-FAT-Gym · Test Quality Evidence · Simulation-only</div>
    <h1>测试质量报告<span class="sep">/</span>Defect Detection Quality Report</h1>
    <div class="hero-row">
      <span class="verdict-badge">{{ rate_text }}</span>
      <span class="hero-sub">有效非等价缺陷检出率 · Detection Rate = {{ numerator }} / {{ denominator }}</span>
    </div>
  </div>
</header>
<main class="wrap">

  <section class="cards" aria-label="Quality metadata">
    {% for card in meta_cards %}
    <div class="card">
      <div class="card-label">{{ card.label }}</div>
      <div class="card-value {{ card.value_class }}">{{ card.value }}</div>
      {% if card.sub %}<div class="card-sub">{{ card.sub }}</div>{% endif %}
    </div>
    {% endfor %}
  </section>

  <section class="panel accent-neutral" aria-label="Denominator policy">
    <h2>分母剥离策略<span class="en">Denominator Policy</span></h2>
    <div class="denom-formula">DR = detected_count / valid_non_equivalent_count = {{ numerator }} / {{ denominator }}{% if rate_text != "N/A" %} = {{ rate_text }}{% endif %}</div>
    <p class="muted">只有被观测为 <span class="mono">valid_non_equivalent</span> 的缺陷样本进入分母；以下三类样本单独计数并从分母中剔除：</p>
    <div class="excluded-grid">
      {% for ex in excluded %}
      <div class="excluded-card">
        <div class="tag">{{ ex.label }} · {{ ex.key }} · excluded from denominator</div>
        <div class="count">{{ ex.count }}</div>
        <div class="tag">{{ ex.note }}</div>
      </div>
      {% endfor %}
    </div>
  </section>

  <section class="panel accent-{{ quality_status_class }}" aria-label="Quality gate status">
    <h2>质量门禁判定<span class="en">Quality Gate Status</span></h2>
    <div class="denom-formula">{{ quality_status }} — {{ quality_status_label }}</div>
    {% if quality_failure_reasons %}
    <ul class="fail-list">
      {% for reason in quality_failure_reasons %}
      <li class="fail-msg">{{ reason }}</li>
      {% endfor %}
    </ul>
    {% else %}
    <p class="muted">参考程序通过，且无漏检、无不可判定、无声明不一致样本。</p>
    {% endif %}
  </section>

  <section class="panel" aria-label="Defect samples">
    <h2>缺陷样本逐项评估<span class="en">Defect Sample Evaluation</span></h2>
    {% if items %}
    <div class="table-scroll">
      <table class="grid">
        <thead>
          <tr>
            <th scope="col">Sample ID</th><th scope="col">Name</th><th scope="col">File</th><th scope="col">Source SHA-256</th><th scope="col">Declared</th><th scope="col">Observed</th>
            <th scope="col">Detected</th><th scope="col">Outcome</th><th scope="col">Failing Cases</th><th scope="col">First Failure / Diagnostics</th>
          </tr>
        </thead>
        <tbody>
        {% for item in items %}
          <tr>
            <td class="mono">{{ item.sample_id }}</td>
            <td>{{ item.name }}</td>
            <td class="mono">{{ item.file }}</td>
            <td class="mono">{{ item.source_sha256 }}</td>
            <td class="mono">{{ item.declared_category }}</td>
            <td class="mono">{{ item.observed_category }}</td>
            <td><span class="badge {{ item.detected_class }}">{{ item.detected_text }}</span></td>
            <td><span class="badge {{ item.outcome_class }}">{{ item.outcome }}</span></td>
            <td class="mono">{{ item.failing_cases or "—" }}</td>
            <td>
              {% if item.first_failure %}
              <div class="mono">scan {{ item.first_failure.scan }} · {{ item.first_failure.variable }}: expected {{ item.first_failure.expected }} → actual {{ item.first_failure.actual }}</div>
              <div class="fail-msg">{{ item.first_failure.message }}</div>
              {% endif %}
              {% if item.diagnostics %}
              <ul class="fail-list">
                {% for d in item.diagnostics %}
                <li><span class="diag {{ d.severity_class }}">{{ d.severity }}</span> {{ d.code }} {{ d.message }}</li>
                {% endfor %}
              </ul>
              {% endif %}
              {% if not item.first_failure and not item.diagnostics %}
              <span class="muted">—</span>
              {% endif %}
            </td>
          </tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
    {% else %}
    <p class="empty">该案例没有提供缺陷样本语料。No defect samples were provided for this scenario.</p>
    {% endif %}
  </section>

</main>
<footer class="footer">
  <div class="wrap">
    <p><strong>安全与认证边界声明 / Safety &amp; Certification Boundary</strong></p>
    <p>{{ disclaimer }}</p>
    <p>边界与安全说明（离线报告内嵌声明，不依赖外部链接）：docs/safety-boundaries.md</p>
    <p class="mono">run_id={{ run_id or "N/A" }} · created_at={{ created_at or "N/A" }} · scenario_sha256={{ scenario_sha256 or "N/A" }}</p>
    <p class="mono">scenario_id={{ scenario_id }} · backend={{ backend }}{% if snapshot_dir %} · snapshot={{ snapshot_dir }}{% endif %}</p>
  </div>
</footer>
</body>
</html>
"""
)


# --------------------------------------------------------------------------- writers

def _write_html(html_text: str, output_path: Path) -> Path:
    return atomic_write_text(Path(output_path), html_text)


def _build_acceptance_view(
    report: ScenarioRunReport,
    traces: dict[str, list[ScanTraceRow]] | None,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    outcome = report.outcome.value
    outcome_class = _OUTCOME_CLASS.get(outcome, "neutral")

    meta_cards: list[dict[str, Any]] = [
        {"label": "Run ID", "value": report.run_id, "value_class": "mono", "sub": report.created_at},
        {
            "label": "Scenario ID",
            "value": report.scenario_id,
            "value_class": "mono",
            "sub": f"sha256 {report.scenario_sha256}",
        },
        {
            "label": "Program",
            "value": report.program_id,
            "value_class": "mono",
            "sub": f"sha256 {report.program_sha256}",
        },
        {
            "label": "Backend",
            "value": f"{report.backend_name} {report.backend_version}",
            "value_class": "mono",
            "sub": f"scenario version {report.scenario_version}",
        },
        {
            "label": "Scan Interval",
            "value": f"{report.scan_interval_ms} ms",
            "value_class": "mono",
            "sub": f"seed {report.seed}",
        },
        {
            "label": "Compilation",
            "value": "PASS" if report.compilation_passed else "FAIL",
            "value_class": "ok" if report.compilation_passed else "bad",
            "sub": f"{len(report.compile_diagnostics)} diagnostic(s)",
        },
        {
            "label": "Passed / Total",
            "value": f"{report.passed_cases}/{report.total_cases}",
            "value_class": "ok" if report.passed_cases == report.total_cases and report.total_cases else "warn",
            "sub": " · ".join(
                [
                    f"fail {report.failed_cases}",
                    f"error {report.error_cases}",
                    f"unsupported {report.unsupported_cases}",
                    f"inconclusive {report.inconclusive_cases}",
                ]
            ),
        },
        {
            "label": "Termination Reason",
            "value": report.termination_reason,
            "value_class": "mono",
            "sub": f"outcome {outcome}",
        },
    ]

    compile_diagnostics = [_diag_view(d) for d in report.compile_diagnostics]
    first_failure = _failure_view(report.first_failure) if report.first_failure is not None else None

    test_results: list[dict[str, Any]] = []
    failed_scans: dict[str, set[int]] = {}
    for result in report.test_results:
        verdict = result.verdict.value
        failed_scans[result.test_case_id] = {
            f.scan for f in result.failures if isinstance(f.scan, int)
        }
        test_results.append(
            {
                "test_case_id": result.test_case_id,
                "name": result.name,
                "name_en": result.name_en,
                "category": result.category,
                "requirement_ids": ", ".join(result.requirement_ids) if result.requirement_ids else "",
                "verdict": verdict,
                "verdict_class": _VERDICT_CLASS.get(verdict, "neutral"),
                "completed_scans": result.completed_scans,
                "termination_reason": result.termination_reason,
                "failures": [_failure_view(f) for f in result.failures],
                "diagnostics": [_diag_view(d) for d in result.diagnostics],
            }
        )

    trace_map = dict(traces or {})
    if strict:
        validate_trace_bundle(report, trace_map)
    # Strict exports always render the trace panel: either verified per-case
    # traces, per-case NO-TRACE markers, or the explicit "no cases executed"
    # message.  Never fall back to the legacy "traces were not attached"
    # wording when strict verification was requested.
    has_traces = bool(trace_map) if not strict else True
    trace_sections: list[dict[str, Any]] = []
    if strict:
        result_by_id = {r.test_case_id: r for r in report.test_results}
        for result in report.test_results:
            case_id = result.test_case_id
            traced = case_requires_trace(result) and case_id in trace_map
            rows = _coerce_rows(trace_map.get(case_id) or []) if traced else []
            verdict = result.verdict.value
            scan_flags = failed_scans.get(case_id, set())
            trace_sections.append(
                {
                    "test_case_id": case_id,
                    "name": result.name,
                    "verdict": verdict,
                    "verdict_class": _VERDICT_CLASS.get(verdict, "neutral"),
                    "has_trace": traced,
                    "row_count": len(rows) if traced else None,
                    "trace_sha256": result.trace_sha256 if traced else None,
                    "note": (
                        ""
                        if traced
                        else "未记录轨迹证据（该用例未执行或无持久化轨迹）。"
                        "No trace recorded for this test case: it was not executed or no trace evidence was persisted."
                    ),
                    "rows": [
                        {
                            "scan": row.scan,
                            "timestamp_ms": row.timestamp_ms,
                            "inputs_json": _fmt_json(row.inputs),
                            "outputs_json": _fmt_json(row.outputs),
                            "failed": row.scan in scan_flags,
                        }
                        for row in rows
                    ],
                }
            )
    elif trace_map:
        result_by_id = {r.test_case_id: r for r in report.test_results}
        ordered_ids: list[str] = [r.test_case_id for r in report.test_results]
        seen = set(ordered_ids)
        ordered_ids.extend(sorted(cid for cid in trace_map if cid not in seen))
        for case_id in ordered_ids:
            if case_id not in trace_map:
                continue
            rows = _coerce_rows(trace_map[case_id])
            result = result_by_id.get(case_id)
            verdict = result.verdict.value if result is not None else "INCONCLUSIVE"
            scan_flags = failed_scans.get(case_id, set())
            trace_sections.append(
                {
                    "test_case_id": case_id,
                    "name": result.name if result is not None else "",
                    "verdict": verdict,
                    "verdict_class": _VERDICT_CLASS.get(verdict, "neutral"),
                    "has_trace": True,
                    "row_count": len(rows),
                    "trace_sha256": None,
                    "rows": [
                        {
                            "scan": row.scan,
                            "timestamp_ms": row.timestamp_ms,
                            "inputs_json": _fmt_json(row.inputs),
                            "outputs_json": _fmt_json(row.outputs),
                            "failed": row.scan in scan_flags,
                        }
                        for row in rows
                    ],
                }
            )

    return {
        "css": Markup(_BASE_CSS),
        "title": f"PLC-FAT-Gym Acceptance Report · {report.scenario_id} · {outcome}",
        "outcome": outcome,
        "case_scope_summary": report.case_scope_summary(),
        "outcome_class": outcome_class,
        "scenario_id": report.scenario_id,
        "scenario_name": report.scenario_name,
        "meta_cards": meta_cards,
        "compile_diagnostics": compile_diagnostics,
        "first_failure": first_failure,
        "test_results": test_results,
        "has_traces": has_traces,
        "trace_sections": trace_sections,
        "trace_message": (
            "本次运行没有可执行用例，因此没有产生轨迹证据（例如编译失败）。"
            "No test cases executed, so no trace evidence exists for this run."
            if strict and not trace_sections
            else ""
        ),
        "disclaimer": DISCLAIMER,
        "run_id": report.run_id,
        "program_sha256": report.program_sha256,
        "scenario_sha256": report.scenario_sha256,
    }


def export_html_report(
    report: ScenarioRunReport,
    output_path: Path,
    traces: dict[str, list[ScanTraceRow]] | None = None,
    *,
    strict: bool = False,
) -> Path:
    """Render a single-file, offline, auto-escaped HTML acceptance report."""

    view = _build_acceptance_view(report, traces, strict=strict)
    html_text = _ACCEPTANCE_TEMPLATE.render(**view)
    return _write_html(html_text, output_path)


def export_quality_html_report(
    report: TestQualityReport,
    output_path: Path,
    *,
    provenance: Mapping[str, Any] | None = None,
) -> Path:
    """Render a single-file, offline, auto-escaped HTML test-quality report."""

    rate_text = "N/A"
    if report.detection_rate_pct is not None:
        rate_text = f"{report.detection_rate_pct:.2f}%"
    if report.detection_rate_pct is None:
        tone = "neutral"
    elif report.detection_rate_pct >= 99.999:
        tone = "ok"
    elif report.detection_rate_pct >= 50.0:
        tone = "warn"
    else:
        tone = "bad"

    prov: dict[str, Any] = dict(provenance or {})
    run_id = prov.get("run_id")
    created_at = prov.get("created_at")
    scenario_sha256 = prov.get("scenario_sha256")
    snapshot_dir = prov.get("snapshot_dir")
    tool_version = prov.get("tool_version")
    status = quality_status(report)
    reasons = quality_failure_reasons(report)

    meta_cards: list[dict[str, Any]] = [
        {
            "label": "Run ID",
            "value": run_id or "N/A",
            "value_class": "mono",
            "sub": "quality evaluation run identifier",
        },
        {
            "label": "Created At",
            "value": created_at or "N/A",
            "value_class": "mono",
            "sub": f"tool version {tool_version or 'N/A'}",
        },
        {
            "label": "Scenario SHA-256",
            "value": scenario_sha256 or "N/A",
            "value_class": "mono",
            "sub": "serialized scenario bundle digest",
        },
        {"label": "Scenario ID", "value": report.scenario_id, "value_class": "mono", "sub": "test-quality evaluation"},
        {
            "label": "Backend",
            "value": f"{report.backend_name} {report.backend_version}",
            "value_class": "mono",
            "sub": "virtual PLC backend",
        },
        {
            "label": "Reference Program",
            "value": "PASSED" if report.reference_passed else "NOT PASSED",
            "value_class": "ok" if report.reference_passed else "bad",
            "sub": f"reference outcome {report.reference_outcome.value if report.reference_outcome is not None else 'n/a'}",
        },
        {
            "label": "Total Samples",
            "value": str(report.total_samples),
            "value_class": "mono",
            "sub": "all reviewed defect samples",
        },
        {
            "label": "Valid Non-Equivalent",
            "value": str(report.valid_non_equivalent_count),
            "value_class": "mono",
            "sub": "detection-rate denominator",
        },
        {
            "label": "Detected",
            "value": str(report.detected_count),
            "value_class": "ok" if report.detected_count else "mono",
            "sub": "numerator",
        },
        {
            "label": "Missed",
            "value": str(report.missed_count),
            "value_class": "bad" if report.missed_count else "mono",
            "sub": ", ".join(report.missed_sample_ids) if report.missed_sample_ids else "none",
        },
    ]

    excluded = [
        {
            "key": "compile_error",
            "label": "编译失败",
            "count": report.compile_error_count,
            "note": "Samples that failed to compile are never counted in the denominator.",
        },
        {
            "key": "equivalent_mutant",
            "label": "等价变异",
            "count": report.equivalent_mutant_count,
            "note": "Functionally equivalent mutants are excluded from the denominator.",
        },
        {
            "key": "inconclusive",
            "label": "不可判定",
            "count": report.inconclusive_count,
            "note": "ERROR / UNSUPPORTED / INCONCLUSIVE outcomes are excluded from the denominator.",
        },
    ]

    items: list[dict[str, Any]] = []
    for item in report.items:
        detected = bool(item.detected)
        outcome = item.outcome.value
        items.append(
            {
                "sample_id": item.sample_id,
                "name": item.name,
                "file": item.file,
                "source_sha256": item.source_sha256,
                "declared_category": item.declared_category.value,
                "observed_category": item.observed_category.value,
                "detected": detected,
                "detected_text": "YES" if detected else "NO",
                "detected_class": "ok" if detected else "bad",
                "outcome": outcome,
                "outcome_class": _OUTCOME_CLASS.get(outcome, "neutral"),
                "failing_cases": ", ".join(item.failing_test_cases) if item.failing_test_cases else "",
                "first_failure": _failure_view(item.first_failure) if item.first_failure is not None else None,
                "diagnostics": [_diag_view(d) for d in item.diagnostics],
            }
        )

    view = {
        "css": Markup(_BASE_CSS),
        "title": f"PLC-FAT-Gym Test Quality Report · {report.scenario_id}",
        "tone": tone,
        "rate_text": rate_text,
        "numerator": report.detected_count,
        "denominator": report.valid_non_equivalent_count,
        "meta_cards": meta_cards,
        "excluded": excluded,
        "items": items,
        "disclaimer": DISCLAIMER,
        "scenario_id": report.scenario_id,
        "backend": f"{report.backend_name} {report.backend_version}",
        "run_id": run_id,
        "created_at": created_at,
        "scenario_sha256": scenario_sha256,
        "snapshot_dir": snapshot_dir,
        "tool_version": tool_version,
        "quality_status": status,
        "quality_status_class": "ok" if status == "PASS" else "bad",
        "quality_status_label": "质量门禁通过 · quality gate passed" if status == "PASS" else "质量门禁未通过 · quality gate failed",
        "quality_failure_reasons": reasons,
    }
    html_text = _QUALITY_TEMPLATE.render(**view)
    return _write_html(html_text, output_path)


__all__ = [
    "export_html_report",
    "export_quality_html_report",
    "export_quality_json_report",
]
