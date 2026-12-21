# PLC-FAT-Gym MCP 工具参考

> 适用实现：`src/plc_fat_gym/mcp_server/`（官方 MCP Python SDK **`mcp` 2.x**，`from mcp.server.mcpserver import MCPServer`）。
> 版本约束：`pyproject.toml` 要求 `mcp>=2.0,<3`，`uv.lock` 锁定 2.3.0；代码依赖的 `mcp.server.mcpserver.MCPServer` 在 1.x 中不存在，因此 1.x 不受支持。
> 传输方式：**仅 stdio**（`server.run(transport="stdio")`）。`stdout` 只承载 MCP JSON-RPC 帧，诊断日志不写 `stdout`。

## 0. 虚拟隔离与安全边界声明

**Simulation-only virtual PLC environment — no physical hardware access.**

- 所有编译、执行、断言与证据报告只在隔离的**虚拟软件 PLC**（V0.1 IronPLC 工具链）中完成；不连接真实 PLC、现场总线、SCADA 或任何工业设备，不监听网络端口。
- 全部 13 个工具**不接受** `host` / `ip` / `port` / `url` / `endpoint` / `hostname` 之类的网络目标参数（见每个工具的 `input_schema`；参数集合固定，无网络目标字段）。
- 工具只接受受管本地标识：`scenario_id` 必须匹配 `^[a-z0-9][a-z0-9_-]{1,63}$`；`run_id` 必须通过 `[A-Za-z0-9_.-]+` 标识符校验并解析在 `artifacts_dir` 之下，`..`、绝对路径、路径分隔符一律抛出 `SandboxViolationError` 并返回 `sandbox_violation`。
- 不返回宿主机安装路径：`get_scenario` 不返回 `scenario_dir`；`list_backends` 从能力描述中移除了 `binary_paths`；工具错误消息中的 Windows/POSIX 绝对路径会被替换为 `<path>` / `<managed-root>`（URL 保留）。`run_scenario`、`run_suite`、`export_report` 等证据工具会故意返回受管 `artifacts_dir` 下报告/轨迹的绝对路径，供本机调用方直接打开；调用方不能通过参数指定任意宿主路径。
- 报告（HTML/JSON）均为**证据产物**，不构成 IEC 61508 / ISO 13849 功能安全认证，也不替代现场 FAT/SAT 验收。HTML 报告对所有来自候选程序、诊断、变量值与需求描述的字符串执行严格自动转义，离线单文件、无脚本、无外链。
- `import mcp` 只出现在 `src/plc_fat_gym/mcp_server/`；`core/`、`verification/`、`reports/`、`cli.py` 顶层均不导入 `mcp`。

## 1. 包结构与入口

| 文件 | 职责 |
|---|---|
| `src/plc_fat_gym/mcp_server/tools.py` | `PlcFatGymTools`：13 个强类型工具服务函数（全部委托 `AcceptanceEngine` 与 `reports`），统一参数校验、错误归一、路径清理、轨迹响应上限 |
| `src/plc_fat_gym/mcp_server/server.py` | `create_mcp_server(scenarios_dir=None, artifacts_dir=None) -> MCPServer`；`run_stdio_server(...) -> None`；MCP 工具注册与安全注解 |
| `src/plc_fat_gym/mcp_server/__init__.py` | 导出 `create_mcp_server`、`run_stdio_server`、`PlcFatGymTools`、常量 |
| `src/plc_fat_gym/mcp_server/__main__.py` | 支持 `python -m plc_fat_gym.mcp_server` |

`create_mcp_server` 接受 `scenarios_dir` / `artifacts_dir`，用于协议级测试指向隔离临时目录；`lifespan` 在服务退出时调用 `engine.close()` 释放虚拟 PLC 子进程与缓存。

服务名 `plc-fat-gym`，版本 `0.1.1`；`initialize` 返回的 `instructions` 包含上述虚拟隔离声明与「编译通过 ≠ 功能验收」提示。

## 2. 启动方式

```bash
# 作为 PLC-FAT-Gym CLI 的子命令（推荐）
uv run plc-fat-gym mcp-serve
uv run plc-fat-gym mcp-serve --scenarios-dir ./scenarios --artifacts-dir ./artifacts

# 作为模块直接启动
uv run python -m plc_fat_gym.mcp_server
uv run python -m plc_fat_gym.mcp_server --scenarios-dir ./scenarios --artifacts-dir ./artifacts

# 直接用虚拟环境解释器（客户端配置里最稳）
C:/path/to/plc-fat-gym/.venv/Scripts/python.exe -m plc_fat_gym.mcp_server
```

## 3. 客户端配置示例

以下 `C:/path/to/plc-fat-gym` 请替换为实际仓库根目录（Windows 路径在 JSON 中写正斜杠或转义反斜杠）。

### 3.1 Claude Code（项目 `.mcp.json` 或 `claude mcp add`）

```json
{
  "mcpServers": {
    "plc-fat-gym": {
      "command": "C:/path/to/plc-fat-gym/.venv/Scripts/python.exe",
      "args": [
        "-m",
        "plc_fat_gym.mcp_server",
        "--scenarios-dir",
        "C:/path/to/plc-fat-gym/scenarios",
        "--artifacts-dir",
        "C:/path/to/plc-fat-gym/artifacts"
      ],
      "cwd": "C:/path/to/plc-fat-gym"
    }
  }
}
```

等价命令：`claude mcp add plc-fat-gym -- "C:/path/to/plc-fat-gym/.venv/Scripts/python.exe" -m plc_fat_gym.mcp_server`

### 3.2 Codex（`~/.codex/config.toml`）

```toml
[mcp_servers.plc-fat-gym]
command = "C:/path/to/plc-fat-gym/.venv/Scripts/python.exe"
args = [
  "-m", "plc_fat_gym.mcp_server",
  "--scenarios-dir", "C:/path/to/plc-fat-gym/scenarios",
  "--artifacts-dir", "C:/path/to/plc-fat-gym/artifacts",
]
cwd = "C:/path/to/plc-fat-gym"
```

### 3.3 OpenCode（`opencode.json`）

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "plc-fat-gym": {
      "type": "local",
      "command": [
        "C:/path/to/plc-fat-gym/.venv/Scripts/python.exe",
        "-m",
        "plc_fat_gym.mcp_server",
        "--scenarios-dir",
        "C:/path/to/plc-fat-gym/scenarios",
        "--artifacts-dir",
        "C:/path/to/plc-fat-gym/artifacts"
      ],
      "enabled": true
    }
  }
}
```

### 3.4 通用 stdio JSON-RPC（手工调试）

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"debug","version":"0.0.1"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"list_scenarios","arguments":{}}}
```

## 4. 统一返回与错误处理

- **成功**：返回可 JSON 序列化的对象，顶层 `ok` 字段语义随工具而定：
  - 验收/列举/读取类工具：`ok: true` 表示调用成功；
  - `validate_program` / `compile_program`：`ok` 同时表示校验/编译是否通过（`valid` / `compiled` 同值），失败时仍返回完整诊断列表而非异常。
- **结构化错误**（任何参数非法、未知场景、路径穿越、未知后端或运行异常都被捕获，不崩溃协议进程、不泄露栈轨迹）：

```json
{
  "ok": false,
  "error_type": "invalid_argument",
  "message": "scan_interval_ms must be between 1 and 10000"
}
```

| `error_type` | 触发条件 | 示例 |
|---|---|---|
| `sandbox_violation` | `SandboxViolationError`：`run_id`/`test_case_id` 路径穿越、非法标识符、源码超限、NUL 字节 | `get_test_results(run_id="../escape")` |
| `scenario_validation_error` | `ScenarioValidationError`：未知/非法 `scenario_id`、场景 YAML 校验失败 | `get_scenario(scenario_id="../../etc/passwd")` |
| `not_found` | `FileNotFoundError` / `KeyError`：run、result.json、trace 或文件不存在 | `get_trace(run_id="missing_run")` |
| `invalid_argument` | `ValueError` / `TypeError`：参数越界、后端名未知、类型错误、空 `items` | `get_trace(max_rows=0)`、`run_suite(items=[])` |
| `internal_error` | 其他未预期异常 | 兜底 |

- `message` 经过清理：换行折叠为空格、宿主机绝对路径替换为占位符、长度截断到 600 字符。
- MCP SDK 依据类型注解在协议层拒绝坏类型参数（如 `scan_interval_ms: "abc"`）。
- 本服务没有、也不接受任何 `host`/`ip`/`port`/`url`/`endpoint` 参数。

## 5. 枚举与状态

- `Verdict`（单用例判定）：`PASS` / `FAIL` / `ERROR` / `UNSUPPORTED` / `INCONCLUSIVE`
- `AcceptanceOutcome`（整次运行结论）：`ACCEPTED` / `REJECTED` / `ERROR` / `UNSUPPORTED` / `INCONCLUSIVE`
  - 聚合优先级：`UNSUPPORTED` > `FAIL`（`REJECTED`）> `ERROR` > `INCONCLUSIVE` > 全部 `PASS` 才 `ACCEPTED`。
- `DefectCategory`（测试质量样本分类）：`valid_non_equivalent` / `compile_error` / `equivalent_mutant` / `inconclusive`

## 6. 资源限制与保护上限

| 项 | 限制 | 出处 |
|---|---|---|
| 候选源码大小 | ≤ 256 KiB（UTF-8 字节），禁止 NUL | `ExecutionLimits.max_source_bytes` |
| `scan_interval_ms` | 1 – 10000 | `AcceptanceEngine._validate_scan_interval` |
| 单用例扫描数 | ≤ 1000（`hard_max_scans`） | `ExecutionLimits.hard_max_scans` |
| 单用例模拟时长 | ≤ 60000 ms | `ExecutionLimits.hard_max_duration_ms` |
| 单次后端执行墙钟 | ≤ 5 s | `ExecutionLimits.wall_clock_timeout_s` |
| 轨迹 JSONL 字节 | ≤ 8 MiB；超限终止并报 `limit_exceeded` / `UNSUPPORTED`，绝不静默截断 | `ExecutionLimits.max_trace_bytes` |
| `get_trace.max_rows` | 默认 200；上限 1000；>1000 自动钳制并返回 `max_rows_clamped: true`；<1 返回 `invalid_argument` | `MAX_TRACE_ROWS` / `DEFAULT_TRACE_ROWS` |
| `run_suite.items` | 1 – 50 项 | `MAX_SUITE_ITEMS` |
| `compile_program` 返回的 `metadata` | 跳过 `composed_source` 等大字段，字符串≤300 字符、容器≤50 项、深度≤4 | `_sanitize_metadata` |

## 7. 工具一览（13 个）

| # | 工具 | 读/写 | 输入 | 一句话 |
|---|---|---|---|---|
| 1 | `list_scenarios` | 只读 | — | 列出全部场景摘要 |
| 2 | `get_scenario` | 只读 | `scenario_id` | 场景元数据、需求、I/O、用例与缺陷样本清单 |
| 3 | `get_io_schema` | 只读 | `scenario_id` | 输入输出变量 schema |
| 4 | `list_backends` | 只读 | — | 虚拟后端与真实能力矩阵 |
| 5 | `validate_program` | 只读计算 | `source_code`, `scenario_id?`, `backend?` | 语法与类型语义校验 |
| 6 | `compile_program` | 只读计算 | `source_code`, `program_id?`, `scenario_id?`, `backend?` | 编译并返回诊断与 SHA-256 |
| 7 | `run_scenario` | 写证据 | `scenario_id`, `source_code`, `program_id?`, `backend?`, `scan_interval_ms?`, `seed?`, `test_case_ids?` | 运行验收并返回完整报告 + 证据路径 |
| 8 | `run_suite` | 写证据 | `items[]`, `backend?`, `scan_interval_ms?`, `seed?` | 批量运行多个场景 |
| 9 | `get_test_results` | 只读 | `run_id` | 读取持久化验收结果 |
| 10 | `get_trace` | 只读 | `run_id`, `test_case_id?`, `start_scan?`, `end_scan?`, `max_rows?` | 分页/区间读取逐扫描轨迹 |
| 11 | `compare_runs` | 只读 | `run_id_a`, `run_id_b` | 跨版本回归与轨迹差异对比 |
| 12 | `export_report` | 写证据 | `run_id`, `format?` (`html`/`json`/`both`) | 在 `artifacts/<run_id>/` 导出报告 |
| 13 | `evaluate_test_quality` | 只读计算 | `scenario_id`, `backend?`, `scan_interval_ms?`, `seed?` | 缺陷检出率（严格分母） |

所有工具 `description` 末尾均带 `Simulation-only virtual PLC environment — no physical hardware access.` 只读工具的 `ToolAnnotations` 为 `readOnlyHint=true, destructiveHint=false, openWorldHint=false`；`run_scenario` / `run_suite` / `export_report` 为 `readOnlyHint=false, destructiveHint=false, openWorldHint=false`。

---

### 7.1 `list_scenarios`

- 输入：无。
- 返回：

```json
{
  "ok": true,
  "count": 5,
  "scenarios": [
    {
      "id": "motor_start_stop_001",
      "name": "电机启停与自锁急停控制",
      "name_en": "Motor Start-Stop with Latch and E-Stop",
      "category": "basic_control",
      "difficulty": "beginner",
      "scan_interval_ms": 10,
      "duration_ms": 3000,
      "test_case_count": 8,
      "defect_sample_count": 5,
      "scenario_sha256": "…64 位十六进制…"
    }
  ]
}
```

### 7.2 `get_scenario`

- 输入：`scenario_id: string`（必填）。
- 返回 `scenario` 对象字段：`id`、`name`、`name_en`、`description`、`description_en`、`category`、`difficulty`、`schema_version`、`scenario_sha256`、`environment`、`requirements[]`、`io_schema`、`test_cases[]`（`id`、`name`、`name_en`、`category`、`requirement_ids`、`scan_interval_ms`、`total_scans`、`step_count`、`expect_step_count`）、`test_case_count`、`has_reference_program`、`defect_samples[]`（`id`、`name`、`name_en`、`category`、`defect_type`、`target_requirement_ids`）、`defect_sample_count`。
- 不返回 `scenario_dir` 等宿主机路径。

### 7.3 `get_io_schema`

- 输入：`scenario_id: string`。
- 返回：`ok`、`scenario_id`、`scan_interval_ms`、`duration_ms`、`inputs: {name: {type, initial, tolerance, description, description_en}}`、`outputs: {...}`。`type` 为 IEC 61131-3 大写类型（`BOOL`/`INT`/`REAL`/`TIME` 等）。

### 7.4 `list_backends`

- 输入：无。
- 返回：`ok`、`count`、`backends[]`，每个后端为 `BackendCapabilities` 的 JSON：
  `backend_name`、`backend_version`、`available`、`dialect`、`supports_validation`、`supports_compilation`、`supports_explicit_scan_interval`、`supports_simulated_time`、`supports_deterministic_stimulus`、`supports_interactive_step_ipc`、`supports_continuous_state`、`supports_per_scan_trace`、`stimulus_mode`、`supported_types`、`supported_standard_fbs`、`unsupported_features[]`、`notes[]`。
- `binary_paths`（宿主机工具链路径）在 MCP 输出中被剥离。
- 当前实测：`ironplc 0.241.0`，`available=true`，`supports_interactive_step_ipc=false` 且 `unsupported_features` 明确列出该项；确定性激励通过 `compiled_iec_harness` 实现。

### 7.5 `validate_program`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `source_code` | string | — | 候选 IEC 61131-3 Structured Text |
| `scenario_id` | string \| null | `null` | 提供时按场景 I/O 契约做语义校验 |
| `backend` | string | `"ironplc"` | 虚拟后端 id（白名单：`ironplc`） |

- 返回：`ok`（=校验是否通过）、`valid`、`backend_name`、`backend_version`、`diagnostics[]`（`severity`、`message`、`code`、`line`、`column`）、`scenario_id`、`note`。
- 校验通过 ≠ 功能正确：仅语法与类型语义，不产生字节码；验收必须调用 `run_scenario`。
- 失败校验返回 `ok: false, valid: false` + 诊断；参数/场景/后端错误返回 `error_type`。
- 只读注解：`readOnlyHint=true`。

### 7.6 `compile_program`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `source_code` | string | — | 候选 Structured Text |
| `program_id` | string | `"candidate"` | 安全标识符（`[A-Za-z0-9_.-]+`） |
| `scenario_id` | string \| null | `null` | 提供时按场景 I/O 契约编译 |
| `backend` | string | `"ironplc"` | 虚拟后端 id |

- 返回：`ok`（=编译是否成功）、`compiled`、`program_id`、`program_name`、`program_sha256`（候选源码 UTF-8 的 SHA-256，与 `run_scenario` 报告的 `program_sha256` 一致）、`backend_name`、`backend_version`、`diagnostics[]`、`metadata`（已裁剪，剔除 `composed_source`）、`scenario_id`、`note`。
- `artifact_path` 与 `container_id` 属于后端临时会话内部状态，不对外暴露为可读路径。
- 失败编译返回 `ok: false, compiled: false` + 诊断（行号列号映射回候选源码）。

### 7.7 `run_scenario`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `scenario_id` | string | — | 受管场景 id |
| `source_code` | string | — | 候选 Structured Text |
| `program_id` | string | `"candidate"` | 安全标识符，写入报告 |
| `backend` | string | `"ironplc"` | 虚拟后端 id |
| `scan_interval_ms` | int \| null | `null` | 覆盖场景扫描周期（1–10000）；`null` 用场景默认 / 用例覆盖值。若场景 `environment.supported_scan_intervals` 非空，只允许列表内的周期；默认值、用例覆盖值与显式参数都会校验，不在列表内时拒绝（`invalid_argument`，CLI 退出码 2） |
| `seed` | int | `42` | 确定性种子，记录在报告中 |
| `test_case_ids` | string[] \| null | `null` | 仅运行指定用例；未知 id 返回 `invalid_argument` |

- 返回：`ok`（调用成功即 `true`）、`outcome`、`accepted`（仅 `ACCEPTED` 为 `true`）、`run_id`、`report`（完整 `ScenarioRunReport`）、`evidence`、`console_report`（终端验收报告文本）、`note`。
- 运行快照中的 `case_scope` 为 `full` / `subset` / `unknown`；`declared_case_count` 与 `selected_case_ids` 来自运行当时的场景。旧快照两者为空，不能证明整套通过。`total_cases` 仍是有结果的用例数，不是场景中声明的数量。
- `report` 关键字段：`run_id`、`created_at`、`scenario_id`、`scenario_name`、`scenario_sha256`、`program_id`、`program_sha256`、`backend_name`、`backend_version`、`scan_interval_ms`、`seed`、`compilation_passed`、`compile_diagnostics[]`、`total_cases`、`passed_cases`、`failed_cases`、`error_cases`、`unsupported_cases`、`inconclusive_cases`、`outcome`、`termination_reason`、`first_failure`（`test_case_id`、`scan`、`timestamp_ms`、`variable`、`expected`、`actual`、`var_type`、`tolerance`、`message`）、`test_results[]`（`test_case_id`、`name`、`name_en`、`category`、`requirement_ids`、`verdict`、`completed_scans`、`termination_reason`、`failures[]`、`first_failure`、`trace_path`、`trace_sha256`、`diagnostics[]`）、`artifact_dir`、`trace_path`、`result_json_path`。
- `evidence` 字段：`artifact_dir`、`trace_path`、`result_json_path`、`report_html_path`、`report_json_path`（HTML/JSON 验收报告写入 `artifacts/<run_id>/`）。
- 编译失败时也返回 `ok: true`、`outcome: "REJECTED"`、`termination_reason: "compile_failed"`、空 `test_results`，并仍导出证据报告。
- 典型错误：未知 `scenario_id` → `scenario_validation_error`；`scan_interval_ms=0` → `invalid_argument`；`program_id="../x"` → `sandbox_violation`。

### 7.8 `run_suite`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `items` | array of object | — | 1–50 项；每项 `{"scenario_id": str, "source_code": str, "program_id"?: str}` |
| `backend` | string | `"ironplc"` | 虚拟后端 id |
| `scan_interval_ms` | int \| null | `null` | 统一覆盖扫描周期；同样受 `environment.supported_scan_intervals` 约束 |
| `seed` | int | `42` | 确定性种子 |

- 返回：`ok`、`suite_id`、`backend_name`、`total_scenarios`、`accepted_scenarios`、`rejected_scenarios`、`results[]`。每个结果含 `run_id`、`scenario_id`、`program_id`、`outcome`、`accepted`、`passed_cases`、`total_cases`、`report`（完整 `ScenarioRunReport`）、`evidence`（同 `run_scenario`，含 HTML/JSON 报告路径）。
- 空数组、项缺少 `scenario_id`/`source_code`、超过 50 项 → `invalid_argument`。

### 7.9 `get_test_results`

- 输入：`run_id: string`。
- 返回：`ok`、`run_id`、`outcome`、`report`（`ScenarioRunReport`，自 `artifacts/<run_id>/result.json` 重新加载）。
- 未知 run → `not_found`；`run_id` 含 `..`、`/`、`\`、绝对路径 → `sandbox_violation`。

### 7.10 `get_trace`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `run_id` | string | — | 受管 run id |
| `test_case_id` | string \| null | `null` | 限定某个用例；`null` 返回跨用例聚合轨迹 |
| `start_scan` | int | `0` | 起始 scan（含），≥0 |
| `end_scan` | int \| null | `null` | 结束 scan（不含）；`null` 到末尾；必须 ≥ `start_scan` |
| `max_rows` | int | `200` | 1 – 1000；>1000 钳制为 1000 并返回 `max_rows_clamped: true` |

- 返回：`ok`、`run_id`、`test_case_id`、`start_scan`、`end_scan`、`max_rows`（生效值）、`max_rows_limit`（1000）、`max_rows_clamped`、`total_rows`（满足区间条件的总行数）、`returned_rows`、`truncated`、`rows[]`。
- `rows[]` 每行：`scan`、`timestamp_ms`、`inputs`、`outputs`、`internals`。
- 资源保护：单次响应最多 1000 行；`max_rows` 默认 200。
- 指定用例回放时，逐用例轨迹缺失可尝试读取聚合 `trace.jsonl`。能返回回放行并不表示归档完整，也不能替代 `export_report` 或 CLI 只读摘要的严格校验。

### 7.11 `compare_runs`

- 输入：`run_id_a: string`（基线 A）、`run_id_b: string`（候选 B）。
- 返回：`ok`、`comparison`（`RegressionReport`）、`summary`（`scenario_id_a`、`scenario_id_b`、`outcome_a`、`outcome_b`、`passed_delta`、`regressions[]`、`fixes[]`）。
- `comparison` 字段：`run_id_a`、`run_id_b`、`scenario_id_a`、`scenario_id_b`、`program_sha256_a`、`program_sha256_b`、`outcome_a`、`outcome_b`、`passed_delta`、`regressions[]`、`fixes[]`、`case_comparisons[]`（`test_case_id`、`verdict_a`、`verdict_b`、`status`、`trace_diff`）。
- `status`：`regressed` / `fixed` / `unchanged_pass` / `unchanged_fail` / `changed` / `only_in_a` / `only_in_b`。
- `trace_diff`（`identical`、`total_scans_a`、`total_scans_b`、`first_divergence`、`differences[]`）按记录顺序逐行比较两侧轨迹。即使 I/O 值相同，扫描号或虚拟时间戳不同也会报告 `section: "timeline"`，并在 `value_a`、`value_b` 中给出两侧值；这不改变用例本身的通过/失败判定。

- `comparison.comparison_scope` 区分当时选案与实际共同结果：`a` / `b` 各记录 `case_scope`、声明数/选中数/已记录结果数；`selection_relation` 是 `same_full_suite`、`same_subset`、`overlap`、`disjoint`、`empty` 或 `unknown`；`status` 是 `comparable_case_scope`、`shared_results_only`、`not_comparable` 或 `unknown_selection`。`shared_selected_case_count` 在旧证据未记录选案时为 `null`，`shared_result_count` 只计双方都记录了结果的用例。`ok: true` 表示生成了比较；零共同结果不是「零回归」保证。匹配只说明用例范围，没有判定输入、后端版本或证据来源等同。原有 `passed_delta` 仍是原始通过数之差。

### 7.12 `export_report`

- 输入：`run_id: string`；`format: "html" | "json" | "both"`（默认 `"both"`）。
- 返回：`ok`、`run_id`、`format`、`artifact_dir`、`html_path`（未导出则 `null`）、`json_path`（未导出则 `null`）。
- 写入位置固定为 `artifacts/<run_id>/report.html` 与 `artifacts/<run_id>/report.json`（经由 `resolve_within_root` 校验，不可逃逸）。
- 严格导出需完整的原始运行目录，含 `result.json` 以及已记录的聚合和逐用例轨迹；只保留可回放的聚合文件可能不够。需要在只读归档中审阅时，使用 [CLI 的 `summary-json`](../README.md#publish-acceptance-cases-to-a-ci-test-dashboard)，不写出或替换报告。
- `report.json` 结构：`schema_version: "1.0"`、`kind: "acceptance_run"`、`generated_by`、`disclaimer`、`report`（完整 `ScenarioRunReport`）、`trace_summary[]`（`test_case_id`、`row_count`、`first_scan`、`last_scan`、`first_timestamp_ms`、`last_timestamp_ms`、`trace_sha256`）。确定性输出：`sort_keys=True, indent=2, ensure_ascii=False`，相同输入字节级一致。
- `report.html`：单文件离线工业仪表盘风格；顶部结论横幅（`ACCEPTED` 绿 / `REJECTED` 红 / `ERROR` 橙 / `UNSUPPORTED` 紫 / `INCONCLUSIVE` 灰）、元数据卡片、编译诊断、首次失败高亮面板、用例明细表、逐扫描周期 `<details>` 时序轨迹（高亮失败扫描行）、页脚边界声明。Jinja2 `autoescape=True`，无 `<script>`、无外链、无 CDN。

### 7.13 `evaluate_test_quality`

- 输入：

| 参数 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `scenario_id` | string | — | 受管场景 id |
| `backend` | string | `"ironplc"` | 虚拟后端 id |
| `scan_interval_ms` | int \| null | `null` | 覆盖扫描周期；同样受 `environment.supported_scan_intervals` 约束 |
| `seed` | int | `42` | 确定性种子 |

- 返回：`ok`、`scenario_id`、`backend_name`、`backend_version`、`detection_rate`（0–1 或 `null`）、`detection_rate_pct`（0–100 两位小数或 `null`）、`valid_non_equivalent_count`、`detected_count`、`missed_count`、`excluded_from_denominator`（`compile_error`、`equivalent_mutant`、`inconclusive`）、`report`（完整 `TestQualityReport`）。
- 严格分母：**`DR = detected_count / valid_non_equivalent_count`**。只有被观测为 `valid_non_equivalent` 的样本进入分母；`compile_error`、`equivalent_mutant`、`inconclusive` 单独计数并剔除出分母，既不放大也不稀释检出率。分母为 0 时 `detection_rate = null`、`detection_rate_pct = null`。
- 观测优先于声明：编译失败 → `compile_error`（不检出，无论声明类别）；否则 `REJECTED` → `valid_non_equivalent`（检出，即使声明为 `equivalent_mutant` 或 `compile_error`）；否则 `ACCEPTED` 时，声明 `equivalent_mutant` → `equivalent_mutant`（不检出，全部用例通过作为等价证据），其他声明 → 漏检的 `valid_non_equivalent`；其余 `ERROR`/`UNSUPPORTED`/`INCONCLUSIVE` → `inconclusive`。声明 `compile_error` 但实际编译通过时按实际结局归类。
- `report.items[]`：`sample_id`、`file`、`name`、`source_sha256`、`declared_category`、`observed_category`、`detected`、`outcome`、`failing_test_cases[]`、`first_failure`、`diagnostics[]`、`observed_case_ids[]`、`declaration_matches_observation`。`observed_case_ids` 是实际执行并观测到的用例 id；`declaration_matches_observation` 表示声明类别与观测类别是否一致。
- 该工具不落盘（内部 `save_artifacts=False`）；如需 HTML/JSON 质量报告，使用 CLI `plc-fat-gym quality <scenario_id> --html`。CLI 会先写入不可变快照 `artifacts/quality/<scenario_id>/runs/<quality_run_id>/quality_report.json`（`--html` 时另有 `quality_report.html`），再写入兼容“latest”视图 `artifacts/quality/<scenario_id>/quality_report.{json,html}`；两者字节与 provenance 一致。JSON 顶层含 `denominator_policy`、`excluded_counts`、`provenance` 与 `artifacts` 路径。`quality` 退出码：0 = 质量门禁 PASS；1 = FAIL（参考程序未 ACCEPTED、漏检、inconclusive、声明与观测不一致或无有效 non-equivalent 缺陷）；参数/证据错误为 2。

## 8. 证据目录结构

```text
artifacts/
├── <run_id>/                          # 每次 run_scenario / run_suite 一项
│   ├── result.json                    # 引擎写入：ScenarioRunReport
│   ├── report.json                    # export_json_report：带 schema_version / disclaimer / trace_summary
│   ├── report.html                    # export_html_report：单文件离线 HTML
│   ├── trace.jsonl                    # 跨用例聚合轨迹（每行带 test_case_id）
│   └── traces/<test_case_id>.jsonl    # 逐用例轨迹（逐行 SHA-256 可复算）
└── quality/<scenario_id>/
    ├── quality_report.json            # 兼容 latest 视图：严格分母测试质量 JSON
    ├── quality_report.html            # 兼容 latest 视图（--html 时生成）
    └── runs/<quality_run_id>/
        ├── quality_report.json        # 不可变快照：严格分母测试质量 JSON
        └── quality_report.html        # 不可变快照（--html 时生成）
```

`run_id` 形如 `motor_start_stop_001_20261217T063937357307_91b9e8db`，由场景 id + UTC 时间戳 + 随机 8 位十六进制组成，通过安全标识符校验后作为目录名。

## 9. 报告安全与转义

- 所有进入 HTML 的字段——场景名/描述、需求、用例名、失败消息、`expected`/`actual`、诊断消息与代码、缺陷样本名/文件名、I/O 值——全部通过 Jinja2 `autoescape=True` 输出；模板内不使用 `|safe`（仅静态 CSS 常量）。
- 测试示例：把 `<script>alert("xss")</script><img src=x onerror=alert(1)>` 写入场景名、失败消息、期望值、诊断，生成 HTML 中不存在原始 `<script` / `<img src=x`，只存在 `&lt;script&gt;` / `&lt;img` 转义形式。
- 生成物不含 `<script>`、`<link>`、`http://`、`https://` 或任何外部资源引用。
- 终端验收报告与 CLI 表格输出会中和控制字符（ESC/BEL 等），避免候选 STRING 值注入终端转义序列；JSON 输出由 `json.dumps` 转义控制字符。

## 10. 实测验证命令（本机 2026-12-16，`.venv` / `mcp 2.3.0`）

```bash
uv run plc-fat-gym --help
uv run plc-fat-gym backends
uv run plc-fat-gym scenarios
uv run plc-fat-gym run motor_start_stop_001 scenarios/motor_start_stop_001/reference.st --html
uv run plc-fat-gym quality motor_start_stop_001 --html

# 协议层：13 个工具注册检查（in-memory）
uv run python -c "import asyncio; from plc_fat_gym.mcp_server import create_mcp_server; print(sorted(t.name for t in asyncio.run(create_mcp_server().list_tools())))"

# 协议层：真实 stdio 握手
uv run python -m plc_fat_gym.mcp_server   # 由 MCP 客户端经 stdin/stdout 驱动
```

实测结果摘要（`Observed`）：

- `run ... reference.st --html`：`Result: ACCEPTED`，`Passed: 8/8`，退出码 0；生成 `result.json`、`trace.jsonl`、`traces/*.jsonl`、`report.json`、`report.html`。
- 缺陷样本 `start_overrides_stop.st`：`Result: REJECTED`，`Passed: 6/8`，首个失败 `tc04_stop_overrides_start / scan 3 / Motor`，CLI 退出码 1。
- `quality motor_start_stop_001 --html`：`Detection rate: 100.00% (3/3 valid non-equivalent defects, missed=0)`；`Excluded from denominator: compile_error 1, equivalent_mutant 1, inconclusive 0`。
- `create_mcp_server().list_tools()`：13 个工具，名称与上表一致；所有 description 含 `Simulation-only virtual PLC environment — no physical hardware access.`；全部 `input_schema.properties` 不含 `host/ip/port/url/endpoint`。
- 真实 stdio 子进程：`initialize` 返回 `plc-fat-gym 0.1.0`，`tools/list` 13 个，`tools/call list_scenarios` 返回 5 个场景。
- `uv run pytest --cov=plc_fat_gym --cov-report=term-missing --cov-fail-under=80`：2026-12-17 审计修复后全量复跑 200 passed、语句覆盖率 83.68%，覆盖率门槛保持 80%（Python 3.12.13 + 真实 IronPLC v0.241.0）；测试数量随开发变化，以实际 `pytest --collect-only -q` 为准。

## 11. 常见错误排查

| 症状 | 原因 | 处理 |
|---|---|---|
| `error_type: scenario_validation_error` | 场景 id 非法/不存在，或场景 YAML 校验失败 | 先 `list_scenarios` 确认 id |
| `error_type: sandbox_violation` | `run_id` / `test_case_id` 含 `..`、`/`、`\`、绝对路径、空格或控制字符；源码超 256 KiB | 使用受管 id 与规范源码 |
| `error_type: invalid_argument` | `scan_interval_ms` 越界或不在场景的 `supported_scan_intervals` 内、`max_rows<1`、空的 `items`、`format` 非 `html/json/both`、未知后端 | 按第 6 节范围与 `get_scenario.environment.supported_scan_intervals` 修正 |
| `outcome: UNSUPPORTED` | 虚拟后端如实报告不支持（如不支持的能力或超出硬上限） | 查看 `report.compile_diagnostics` / `test_results[].diagnostics` 与 `list_backends.unsupported_features` |
| `outcome: REJECTED` 且 `compilation_passed: false` | 编译失败（语法/类型错误） | 看 `compile_diagnostics`，先 `validate_program` / `compile_program` |
| `outcome: REJECTED` 且 `compilation_passed: true` | 断言失败（编译通过 ≠ 功能正确） | 看 `first_failure` 与 `test_results[].failures` |
| MCP 客户端收不到响应 | 服务端 stdout 被外部打印污染 | 仅使用 `plc-fat-gym mcp-serve` / `python -m plc_fat_gym.mcp_server` 启动；日志走 stderr |
