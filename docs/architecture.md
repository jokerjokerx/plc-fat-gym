# PLC-FAT-Gym 系统架构规范

> **文档编号**: DOC-ARCH-001  
> **状态**: Wave 1 基线（供团队 3/4/5/6 号成员共同遵循）  
> **版本**: 0.1（与 `scenario schema v0.1.0` 对齐）  
> **撰写**: Agent-1（系统架构师）  
> **依赖约束**: 竞品/许可事实以 `docs/research.md` 为准；安全红线见 `docs/safety-boundaries.md`

---

## 1. 设计目标与原则

**PLC-FAT-Gym** 是“面向 AI Agent 的工业控制程序自动化验收（FAT）与实训基础设施”，不是 PLC 编程 IDE，也不是真实硬件连接 MCP。架构必须满足：

1. **协议解耦**：核心引擎只依赖 Python API；CLI、MCP Server 是可选接入层。`import mcp` 只允许出现在 `mcp_server/` 内。
2. **运行时解耦**：核心只依赖 `PLC Runtime Adapter Protocol`；V0.1 后端为 IronPLC，后续 OpenPLC / PLCSIM Advanced / CODESYS 通过同一协议接入。
3. **确定性判定**：所有验收判定由确定性 `AssertionEngine` 计算；**严禁 LLM 参与 PASS/FAIL 判定**，禁止在断言求值中调用任何模型、网络或时钟相关启发式。
4. **证据可复现**：每次运行产生逐扫描周期的 JSONL trace、稳定哈希指纹与结构化报告；同一输入、同一后端版本、同一方言选项必须得到同一 `trace_sha256`（在 backend 声明确定性能力范围内）。
5. **诚实的能力边界**：任何后端不支持的能力必须显式返回 `UNSUPPORTED` 并列出缺失能力；禁止伪造轨迹、禁用断言、静默跳过。
6. **纯虚拟环境**：只面向隔离的虚拟软件 PLC 后端；不实现真实 PLC/现场总线/真实执行器接口（见 safety-boundaries）。
7. **编译 PASS ≠ 验收 PASS**：编译/校验通过只是进入运行与验收的前提条件，不是判定结论。
8. **可测试的契约**：层与层之间通过 Pydantic v2 模型/JSON Schema/JSONL/JSON 文件契约通信，契约变化必须版本化。

**非目标（V0.1–V0.3）**：不重写 IEC 61131-3 编译器/VM；不做 3D/物理仿真；不提供真实 PLC 下载；不做自动随机变异并直接计入测试质量分母；不声称任何功能安全认证。

---

## 2. 总体四层解耦架构

### 2.1 总体架构图

```mermaid
flowchart TB
    subgraph ACCESS["① 接入层 Access Layer（协议无关核心之外）"]
        direction LR
        SDK["Python SDK API<br/>plc_fat_gym.sdk"]
        CLI["Typer CLI<br/>plc-fat-gym"]
        MCPS["MCP Server<br/>mcp_server (stdio)"]
    end

    subgraph CORE["② 核心验证与实训层 PLC-FAT-Gym Core"]
        direction TB
        SCN["scenarios<br/>YAML loader · Pydantic v2 · JSON Schema"]
        COR["core<br/>VirtualClock · IOMapper · Session · Engine"]
        VER["verification<br/>AssertionEngine · RegressionEngine · TestQualityEngine"]
        TR["trace & reports<br/>TraceRecorder · TraceReplay · TraceDiff · JSON/HTML"]
        SCN --> COR
        COR --> VER
        COR --> TR
        VER --> TR
    end

    subgraph ADP["③ 统一后端适配层 PLC Runtime Adapter Protocol"]
        PROTO["PLCBackendAdapter<br/>capabilities() · validate() · compile() · reset() · execute() · read_trace() · close()"]
        REG["AdapterRegistry<br/>allowlist + capability negotiation"]
    end

    subgraph RT["④ 虚拟软件 PLC 运行时层 Virtual PLC Runtimes"]
        direction LR
        IRON["V0.1 IronPLC<br/>ironplcc / ironplcvm / ironplcmcp<br/>MIT"]
        OPLC["V0.2 OpenPLC Runtime<br/>外部进程/容器 · GPL 隔离"]
        PLCSIM["V0.3 PLCSIM Advanced<br/>预留 stub"]
        CODESYS["V0.4 CODESYS<br/>预留 stub"]
    end

    SDK --> COR
    CLI --> COR
    MCPS --> COR
    COR --> PROTO
    VER --> PROTO
    PROTO --> IRON
    PROTO -. "未来" .-> OPLC
    PROTO -. "预留" .-> PLCSIM
    PROTO -. "预留" .-> CODESYS
    REG -. "选择/能力校验" .-> PROTO
```

### 2.2 分层职责与边界

| 层 | 模块 | 核心职责 | 明确不做 / 禁止 |
|---|---|---|---|
| ① 接入层 | `sdk.py`、`cli.py`、`mcp_server/` | 参数解析、展示、JSON 输出、MCP 工具 schema；调用 Core 公共 API | 不实现判定逻辑；不直接调用运行时二进制；不 import `adapters` 具体实现（只通过 Engine/runtime 名解析）；MCP 工具不接受 host/URL/网络扫描参数 |
| ② 核心层·场景 | `scenarios/` | 版本化 YAML 解析、Pydantic v2 校验、JSON Schema（Draft 2020-12）生成与校验、规范化哈希、案例目录管理 | 不包含 Python 业务逻辑代码；不执行候选程序；不允许未知字段静默忽略 |
| ② 核心层·核心 | `core/` | `VirtualClock`、`IOMapper`（输入保持/输出采样/类型检查/浮点容差）、`Session` 资源生命周期、`Engine` 编排、沙箱目录、哈希、错误分类 | 不做断言判定（交给 `verification`）；不直接解析 backend 私有格式（交给 adapter） |
| ② 核心层·验证 | `verification/` | 五态裁决、确定性断言求值、回归对比、测试质量评估（分类计数+严格分母） | 严禁 LLM/网络参与判定；不得吞掉 `UNSUPPORTED`/`INCONCLUSIVE`；不得把编译错误混入功能断言失败 |
| ② 核心层·证据 | `trace/`、`reports/` | `TraceRecorder` 逐扫描周期 JSONL、`TraceReplay`、`TraceDiff`、JSON/HTML 验收报告、哈希与证据链 | 不生成虚假扫描；超出容量上限必须终止并报告 `limit_exceeded`；HTML 必须转义不可信内容 |
| ③ 适配层 | `adapters/base.py`、`capabilities.py`、`registry.py`、具体 adapter | 定义 `PLCBackendAdapter` 协议与 capability 协商；把候选源文件编译/执行/轨迹转换为统一模型；资源清理 | 不自行判定 PASS/FAIL；不得虚报能力；不得在 MIT 核心内链接/复制 GPL 代码；`unsupported` 必须显式抛出/返回 |
| ④ 运行时层 | 外部软件 PLC（V0.1 IronPLC 等） | 真实的 IEC 61131-3 ST 编译、字节码/机器码执行、变量读取 | 仅限隔离虚拟后端；不得连接真实 PLC/现场总线/真实执行器；子进程受沙箱/超时约束 |

---

## 3. 核心数据模型与契约

### 3.1 术语与约定

- **scan**：0-based 扫描周期索引；一次 task 的 scheduling round 对该任务产生一次 scan。
- **scan_period_ms**：场景声明的虚拟扫描周期（毫秒，≥1 整数）；`t_ms = scan * scan_period_ms`。
- **输入保持语义**：一个输入信号在下一次 `stimulus` 步骤修改它之前，**每个后续 scan 都保持该值**（IEC 输入映像冻结语义）；每次修改从目标 `at_scan` 的输入冻结开始生效。
- **输出采样语义**：每个 scan 的输出在**该 scan 执行结束时**采样一次（输出刷新后的值）。
- **观测范围**：默认断言只读取场景 `io.outputs` 中声明的输出；`internals` 不在 V0.1 场景契约中（若 backend 支持可选记录，仅作诊断，不进入验收断言与五态判定）。
- **固定确定性序列化**：UTF-8（无 BOM）、JSON `sort_keys=True`、`separators=(",", ":")`、`ensure_ascii=False`；禁止把运行时间/耗时/随机 UUID 纳入指纹；浮点使用 IEEE 754 可精确表示值，`NaN/Infinity` 在 trace 输出中非法（应判 `ERROR` 诊断）。

### 3.2 场景模型（Scenario YAML v0.1.0）

`src/plc_fat_gym/scenarios/models.py`（Pydantic v2；`model_config = ConfigDict(extra="forbid")`）。

```python
SignalType = Literal["BOOL", "SINT", "INT", "DINT", "USINT", "UINT", "UDINT",
                      "REAL", "LREAL", "BYTE", "WORD", "DWORD", "TIME", "STRING"]

class SignalSpec(BaseModel):
    name: str                              # ^[A-Za-z_][A-Za-z0-9_]{0,63}$
    type: SignalType
    address: str | None = None             # 可选，例如 "%IX0.0"（信息性/后端映射用，不作为安全边界）
    initial: Any | None = None             # 输入初始值；缺省用类型零值（BOOL=False, 数值=0, STRING=""）
    description: str = ""

class StimulusStep(BaseModel):
    at_scan: int                           # >= 0；必须 < timing.max_scans
    set: dict[str, Any]                    # 仅允许 io.inputs 中的名称

class AssertionSpec(BaseModel):
    id: str                                # 场景内唯一；^[A-Za-z0-9_.-]{1,64}$
    kind: Literal["value_at", "window_all", "window_never", "edge_within",
                  "response_within", "stable_range"]
    signal: str                            # 仅允许 io.outputs 中的名称
    at_scan: int | None = None
    from_scan: int | None = None
    to_scan: int | None = None
    trigger_scan: int | None = None
    within_scans: int | None = None
    op: Literal["eq", "ne", "gt", "ge", "lt", "le"] | None = None
    value: Any | None = None
    tolerance: Tolerance | None = None     # {rel: float, abs: float}；仅数值类型
    description: str = ""

class Timing(BaseModel):
    scan_period_ms: int                    # >= 1
    max_scans: int                         # >= 1；必须执行完 scan 0..max_scans-1

class Limits(BaseModel):
    wall_clock_s: float = 30.0             # Engine 强制上限；场景可更小
    max_trace_bytes: int = 8_388_608       # 8 MiB 缺省
    max_adapter_output_bytes: int = 2_097_152

class Scenario(BaseModel):
    schema_version: Literal["0.1.0"]
    id: str                                # ^[a-z0-9][a-z0-9-]{2,63}$
    title: str
    description: str = ""
    category: str                          # 例如 interlock / timer / counter / sequence / latch
    difficulty: Literal["basic", "intermediate", "advanced"] = "basic"
    tags: list[str] = []
    standard_refs: list[str] = []          # 可选：IEC 61131-3 条款笔记（仅说明性）
    timing: Timing
    io: IOSpec                             # inputs: list[SignalSpec]; outputs: list[SignalSpec]
    stimulus: list[StimulusStep] = []
    assertions: list[AssertionSpec]        # min_length=1
    limits: Limits = Limits()
    provenance: Provenance                 # 来源、作者、审签、许可信息（案例库必备）
```

**JSON Schema 校验**：
- `schemas/scenario-0.1.0.schema.json` 由 Pydantic 模型导出（`model_json_schema()` 后补 `$schema: https://json-schema.org/draft/2020-12/schema`）；
- 加载器 `loader.py` 必须：(1) 解析 YAML 时禁止重复键（自定义 `SafeLoader`）；(2) 用 `jsonschema.Draft202012Validator` 对 `schema.json` 校验；(3) 用 Pydantic v2 `Scenario.model_validate` 复核；(4) 交叉一致性测试保证两者都拒绝同一批非法 fixture；(5) 返回 `LoadedScenario(scenario, sha256, source_path)`；
- 校验错误统一为 `ScenarioValidationError(code, path, message)`；不合法场景不得进入 Engine。

**场景 YAML 示例（可执行契约示例）**：

```yaml
schema_version: "0.1.0"
id: conveyor-start-stop-001
title: "Conveyor start/stop latch with stop priority"
description: "Start latches motor_run; release start does not stop; stop clears it."
category: interlock
difficulty: basic
tags: [conveyor, latch]
standard_refs: []
timing:
  scan_period_ms: 10
  max_scans: 100
io:
  inputs:
    - { name: start_button, type: BOOL, initial: false }
    - { name: stop_button,  type: BOOL, initial: false }
  outputs:
    - { name: motor_run, type: BOOL }
stimulus:
  - { at_scan: 5,  set: { start_button: true } }
  - { at_scan: 8,  set: { start_button: false } }
  - { at_scan: 60, set: { stop_button: true } }
assertions:
  - { id: A1-initial-off, kind: window_all, from_scan: 0, to_scan: 4,
      signal: motor_run, op: eq, value: false }
  - { id: A2-start-latch, kind: response_within, trigger_scan: 5,
      signal: motor_run, op: eq, value: true, within_scans: 2 }
  - { id: A3-hold-run,    kind: window_all, from_scan: 10, to_scan: 59,
      signal: motor_run, op: eq, value: true }
  - { id: A4-stop-clears, kind: response_within, trigger_scan: 60,
      signal: motor_run, op: eq, value: false, within_scans: 2 }
limits: { wall_clock_s: 30, max_trace_bytes: 8388608 }
provenance:
  author: "plc-fat-gym-team"
  license: "MIT"
  reviewed_by: "scenario-review-agent"
  reviewed_at: "2026-12-16"
```

**断言求值语义（`AssertionEngine`，确定性纯函数）**：

| `kind` | 必填字段 | 通过对条件 |
|---|---|---|
| `value_at` | `at_scan`、`signal`、`op`、`value` | 扫描 `at_scan` 的输出满足 `op(output, value)` |
| `window_all` | `from_scan`、`to_scan`、`signal`、`op`、`value` | 对闭区间 `[from_scan, to_scan]` 内每一个 scan 均满足 |
| `window_never` | `from_scan`、`to_scan`、`signal`、`op`、`value` | 闭区间内没有任何 scan 满足 `op(output, value)` |
| `edge_within` | `trigger_scan`、`signal`、`within_scans`、`op`、`value` | 在 `[trigger_scan, trigger_scan+within_scans]` 内至少一个 scan 首次满足 `op(output,value)`（用于模拟 rising/falling 判定，`op` 通常为 `eq`） |
| `response_within` | `trigger_scan`、`signal`、`op`、`value`、`within_scans` | 同 `edge_within`，语义别名：要求响应在 trigger 后 `within_scans` 个扫描内成立 |
| `stable_range` | `from_scan`、`to_scan`、`signal`、`value`（可选 `tolerance`） | 闭区间内所有 scan 的输出彼此相等且在 `value` 容差内；用于“无抖动保持” |

- 比较规则：
  - `BOOL`：只允许 `eq/ne`，严格布尔相等；
  - 整数：`eq/ne/gt/ge/lt/le` 精确比较（值按 `SignalSpec.type` 做范围校验）；
  - `REAL/LREAL`：用 `math.isclose(actual, expected, rel_tol=tol.rel, abs_tol=tol.abs)`（默认 `rel=1e-6, abs=1e-9`）计算 `eq`；`ne` 取反；大小比较先判 NaN（NaN 一律 fail 并附诊断）；
  - `TIME`：以毫秒整数语义比较；`STRING`：只允许 `eq/ne`，区分大小写（如需 `--iec` 大小写语义由后续 schema 升级引入）。
- 断言缺必需字段/引用了不存在的 signal → **场景校验 ERROR**（不是运行期 FAIL）；窗口越界或 `from_scan > to_scan` → 场景校验 ERROR。
- 断言引擎只返回逐断言结果：`{id, status: "pass"|"fail", expected, observed, evidence_scans, message}`；不直接生成五态，五态由 verdict 合成器根据结果/执行状态裁决。

### 3.3 IOMapper 与 VirtualClock

`core/io_mapper.py`:

```python
class IOMapper:
    def __init__(self, scenario: Scenario): ...
    def validate_stimulus(self) -> None: ...           # 引用/类型/时间范围检查
    def inputs_for_scan(self, scan: int) -> dict[str, Any]:
        """Apply all stimulus steps with at_scan == scan in YAML order (start-of-scan),
        then return a deep-copied frozen input snapshot. Previous values persist."""
    def coerce_input(self, name: str, value: Any) -> Any: ...
    def coerce_output(self, name: str, value: Any) -> Any: ...
    def normalize_outputs(self, scan: int, outputs: Mapping[str, Any]) -> dict[str, Any]:
        """Type-check outputs at end-of-scan; missing required output -> TraceIntegrityError."""
```

- `IOMapper` 是**期望输入时间表与类型语义的唯一来源**；Adapter 的 `StimulusPlan` 应直接由 `IOMapper` 生成（`list[StimulusStep]`），防止两处实现漂移。
- 输入初始值：优先 `SignalSpec.initial`，否则类型零值；输出不在场景中预置初值（由候选程序运行时确定；首周期输出由 scan 0 末采样）。
- 严格类型检查：`BOOL` 仅接受 bool（不接受 0/1）；整数按声明宽度范围校验（如 `SINT` −128..127）；`REAL/LREAL` 接受 int/float 并转 float；`TIME` 接受 int ms；`STRING` 接受 str；`None` 仅允许 `initial` 缺省，trace 输出 `None` → `TraceIntegrityError`（对应判 `ERROR`）。
- 任何 adapter 返回值与声明类型不符/缺输出信号/多输出 → 归入 `ERROR`（`error_source=adapter`，`error_kind=trace_integrity`）；不得在断言里做隐式类型转换来掩盖。

`core/clock.py`:

```python
class VirtualClock:
    """Deterministic scan/time bookkeeping for one run. Not a wall-clock timer."""
    def __init__(self, scan_period_ms: int, max_scans: int): ...
    @property
    def scan_index(self) -> int: ...
    @property
    def time_ms(self) -> int: ...
    def advance(self) -> int: ...               # 返回已完成的 scan 索引；超过 max_scans 抛 ClockExhausted
    def is_complete(self) -> bool: ...
```

- `VirtualClock` 生成/校验规范时间轴（`t_ms = scan * scan_period_ms`），用于 `IOMapper`、`TraceRecorder` 与报告；**不参与后端内部调度**。实际模拟时间由 adapter 传给后端（例如 IronPLC `duration_ms` 与任务 INTERVAL/freewheeling_interval_ms）；若后端无法保证一一对应的 scan 计数，adapter 必须在能力中声明或在执行结果中报告，Engine 不伪造 scan。

### 3.4 逐扫描周期 Trace JSONL（`trace schema v0.1.0`）

文件路径：`<run_dir>/trace.jsonl`；UTF-8；每行一个 JSON；第一行 header，其后严格 `scan = 0..scan_count-1` 连续。

```json
{"kind":"trace_header","schema_version":"0.1.0","run_id":"20261216T120000Z-6f1f...","scenario_id":"conveyor-start-stop-001","scenario_sha256":"<64-hex>","program_sha256":"<64-hex>","backend":{"id":"ironplc","version":"0.x.y","dialect":"iec61131-3-ed2"},"scan_period_ms":10,"scan_count":100,"scan_index_base":0,"input_hold_semantics":"hold_until_changed","output_sampling":"end_of_scan"}
{"kind":"scan","scan":0,"t_ms":0,"inputs":{"start_button":false,"stop_button":false},"outputs":{"motor_run":false},"diagnostics":[]}
{"kind":"scan","scan":1,"t_ms":10,"inputs":{"start_button":false,"stop_button":false},"outputs":{"motor_run":false},"diagnostics":[]}
```

规则：
- `trace_header` 的 `scan_count` 在运行前由 `timing.max_scans` 给出；实际记录数不足/超出由 verdict 合成处理；`TraceRecorder` 写入每一条 scan 时校验 `scan == expected`、`t_ms == scan * scan_period_ms`、输入/输出键集合与类型完全一致；
- `diagnostics`：可选数组，元素 `{code, severity, message}`；不参与断言；
- `trace_sha256 = sha256(文件字节)`；`TraceRecorder` 在运行结束后计算并写入 `run.json`；
- 超 `limits.max_trace_bytes`：立即停止写入并抛 `TraceLimitExceeded`（Engine 终止后端并判 `ERROR`/`error_kind=trace_limit`；不得截断后当作完整 trace）；
- `TraceReplay` 读取时校验：header、schema_version、行顺序、JSON 语法、哈希；失败抛 `TraceFormatError`（报告 `INCONCLUSIVE`/`ERROR` 由调用场景决定；CLI 报错 exit 2）。

### 3.5 运行报告模型（`report schema v0.1.0`）

`reports/json_report.py` 生成 `<run_dir>/run.json`（Pydantic `RunReport`）：

```text
{
  "schema_version": "0.1.0",
  "run_id": "...",
  "scenario": {"id", "title", "sha256"},
  "program": {"sources": [{"name","sha256","bytes"}], "program_sha256"},
  "backend": {"adapter_id", "backend_id", "backend_version", "dialect", "compile_options_sha256"},
  "verdict": "PASS|FAIL|ERROR|UNSUPPORTED|INCONCLUSIVE",
  "verdict_reason": "...",
  "capabilities_used": {...},
  "missing_capabilities": [],
  "error": {"source": "candidate|harness|adapter|infrastructure|null", "kind": "...", "message": "..."},
  "scan_count_executed": 100,
  "sim_time_ms": 1000,
  "trace": {"path": "trace.jsonl", "sha256": "...", "bytes": 12345, "truncated": false},
  "assertions": [{"id","status","expected","observed","evidence_scans","message"}],
  "compile_diagnostics": [...],
  "runtime_diagnostics": [...],
  "created_at": "2026-12-16T12:00:00Z"
}
```

`created_at`/`run_id`/墙钟耗时属于元数据，不参与 `scenario_sha256/program_sha256/trace_sha256`。HTML 报告 `<run_dir>/report.html` 自包含（内联 CSS；无外部资源）、逐块转义场景/程序名/诊断文本；页脚附带安全边界与“仅虚拟调试，不具功能安全认证”声明。

---

## 4. 五态判定规范

### 4.1 五个状态

| 状态 | 含义 | 触发条件（合成器判定） | 是否计入候选程序失败（验收视角） |
|---|---|---|---|
| **PASS** | 验收通过 | 前置校验无 FAIL/ERROR/UNSUPPORTED/INCONCLUSIVE；`validate`+`compile` 成功；后端执行完成到必要扫描数；trace 完整（恰好 `timing.max_scans` 条 scan 且类型/哈希合法）；**全部 assertions 为 pass**；无 harness/adapter 错误 | 否（通过） |
| **FAIL** | 功能验收失败 | 编译/运行前置条件均满足，trace 完整可判定，且**至少一条断言为 fail** | 是 |
| **ERROR** | 流程/环境/编译/资源错误，不能得出功能验收结论 | 场景 schema 非法；`validate` 编译/语义错误；候选程序运行期 trap/watchdog/超限；adapter 协议错误；沙箱/路径/IO 错误；trace 类型/长度完整性问题；墙钟超时；trace 超限；后端返回错误且无法归属为功能失败 | 若是 candidate 侧编译/trap 则分类为候选缺陷；否则不是 |
| **UNSUPPORTED** | 后端能力不满足场景要求 | 运行前能力协商缺失（例如后端 `per_scan_input_injection = "none"` 但场景有多步 stimulus；`per_scan_trace = false`；不支持声明类型/方言；不支持关闭闭环要求）；adapter 显式 `NotSupportedError(missing_capabilities=[...])` | 否；必须显式报告，不得降级为 FAIL/PASS |
| **INCONCLUSIVE** | 证据不足以判定且非明确错误/不归因候选 | 执行无错误但缺少必要可观测性且不属于能力声明缺失（例如后端对某输出返回 `null` 导致无法求值）；或 replay 一致性检查发现非确定性证据；或测试质量语料该类样本被人工标注为不可判定；或运行被外部中断导致缺少 scans 且没有候选/harness 错误证据 | 否 |

### 4.2 裁决优先级与不可混淆规则

```text
UNSUPPORTED  >  ERROR  >  INCONCLUSIVE  >  FAIL  >  PASS
```

- 能力协商先于运行：若 `negotiate(capabilities, scenario)` 发现缺失 → 直接 `UNSUPPORTED`，**不得调用后端假装运行，也不得返回 FAIL**。
- 编译/校验失败 → `ERROR`（`error.source` 可为 `candidate`，`error.kind = "compile_error"` / `"validation_error"`），**不得**判 `FAIL`；反之，**编译/校验成功绝不能单独给出 PASS**。
- 断言失败仅在 trace 完整且 error-free 时判 `FAIL`。
- 任何 `ERROR`/`UNSUPPORTED`/`INCONCLUSIVE` 必须写 `verdict_reason` 与结构化证据；报告不可只写颜色。
- `RunReport.verdict` 是唯一顶层结论；子项 `assertions` 可有 pass/fail；编译诊断单列 `compile_diagnostics`，不混入断言列表。

---

## 5. 验证引擎规范

### 5.1 AssertionEngine（`verification/assertions.py`）

```python
@dataclass(frozen=True)
class AssertionResult:
    id: str
    status: Literal["pass", "fail"]
    expected: Any
    observed: Any
    evidence_scans: tuple[int, ...]
    message: str

def evaluate_assertions(scenario: Scenario, trace: TraceView,
                        *, float_tolerance: Tolerance | None = None) -> list[AssertionResult]: ...
```

- 纯函数、无 I/O、无随机、无网络、无 LLM、无墙钟依赖；输入 `TraceView` 已通过 schema 与完整性校验；
- 逐断言结果确定性排序（按 `scenario.assertions` 顺序）；数值容差来自断言（`tolerance`）或默认；浮点比较统一走同一 `compare_values(spec, op, expected, tolerance)`；
- `window_all` / `window_never` 区间可为开放？V0.1 仅闭区间；越界拒绝；
- 缺失 trace scan → 抛 `TraceIntegrityError`，由 Engine 判 `ERROR`（`error.source=adapter`）。

### 5.2 RegressionEngine（`verification/regression.py`）

输入两次运行（baseline 与 candidate）的 `RunReport` + `TraceView`（同一 `scenario_id`）：

```python
def compare_runs(baseline: RunArtifacts, candidate: RunArtifacts,
                 *, float_tolerance: Tolerance | None = None) -> RegressionReport: ...
```

输出（`regression_report.json`）：
- `verdict_transition`: `{"baseline": "...", "candidate": "..."}`；
- `assertion_summary`: baseline/candidate 各自 `n_pass/n_fail/n_total`，`pass_rate_delta = cand_rate - base_rate`；
- `assertion_flips`: 按 id 列出 `pass→fail`（regression）与 `fail→pass`（improvement）；
- `first_output_diff`: 首个 `(scan, signal)` 上输出不同点 `{scan, t_ms, signal, baseline, candidate}`；无差异为 `null`；
- `scan_count_delta`、`trace_sha_equal`；
- 任一侧缺 trace 或 verdict 非 PASS/FAIL → 以 `status: "inconclusive"` 返回并解释原因；不得静默半对比。

### 5.3 TestQualityEngine（`verification/test_quality.py`）

#### 5.3.1 人工审核缺陷样本与四类划分

语料库条目 `DefectSample`（JSON/YAML 目录，V0.3 启用；字段由 `TestQualityEngine` 校验）：

```python
class DefectSample(BaseModel):
    id: str
    scenario_id: str
    reference_program_sha256: str            # 参考正确程序
    defect_sources: list[ProgramSource]      # 缺陷程序源文件（保留原始/来源）
    source_origin: Literal["handcrafted", "reviewed_mutation", "external"]
    defect_type: str                          # 缺陷类别（如 timer_preset, edge_polarity, ...）
    classification: Literal["valid_non_equivalent", "compile_error",
                            "equivalent", "inconclusive"]
    rationale: str                            # 人工审核理由；非等价缺陷应给 witness/依据
    review: {"reviewer": str, "reviewed_at": date, "status": "approved"|"rejected"}
    provenance: {"license": str, "source_url": str | None}
```

**四类定义（互斥且穷尽）**：
1. **Valid Non-Equivalent Defect（有效非等价缺陷）**：相对于参考程序存在可观察的语义差异，且在至少一个合法输入序列下会产生与参考/规范不同输出；人工审核确认其违背场景的验收要求，属于“正确验收测试集应当检出的缺陷”。
2. **Compile Error（编译失败）**：缺陷程序本身无法通过后端 validate/compile（语法/类型/不支持特性）；不计入功能检出率，单独统计编译错误率。
3. **Equivalent Mutant（等价变异）**：在所有合法输入/扫描序列下与参考程序可观察行为等价（人工审核/证明）；任何验收测试集都无法也无需检出，单独统计。
4. **Inconclusive（不可判定）**：无法建立等价证明也无法给出非等价 witness（如样本依赖不可观测内部状态、后端限制导致无法构建差分证据、语料元数据不完整）；单独统计并待复核。

**语料库约束**：`C = V ⊎ CE ⊎ EQ ⊎ INC`，四类两两不相交且并集为全部 approved 样本；`review.status != approved` 的样本不得进入任何分母（单独计 `rejected`）。

#### 5.3.2 检出判定

对已归类为 `valid_non_equivalent` 的样本 d，用被评估套件（同一 `scenario_id` + 其与候选程序的 `Engine.run` 端到端验收）运行得到 `Verdict` + `error`：

```text
detected(S, d) :=  verdict == FAIL
                OR (verdict == ERROR AND error.source == "candidate"
                    AND error.kind IN {"runtime_trap", "watchdog_timeout", "sim_limit_exceeded"})
```

- 编译错误样本已预先在 `CE` 类中排除出 `V`；若某 `V` 样本意外触发编译失败，说明语料分类或环境有缺陷，必须报告 `corpus_audit_warning`，**不得**悄悄计入或剔除；建议转为 `CE` 前先复核（不可自动改类）；
- `ERROR(source=harness|adapter|infrastructure)`、`UNSUPPORTED`、`INCONCLUSIVE` **不算 detected**；单独汇总为 `evaluation_errors` 供查修，不得计入分母/分子；
- 每个 `V` 样本的判定明细须写入报告（`sample_id`, `verdict`, `detected`, `detected_by` = fail/Trap, `assertions_failed`）。

#### 5.3.3 严格公式与统计输出

设：

- `V`：approved 且 `classification == valid_non_equivalent` 的样本集合；
- `Detected_V = { d ∈ V : detected(S,d) }`；
- `CE`、`EQ`、`INC` 分别为 compile_error / equivalent / inconclusive 集合；
- `C = V ∪ CE ∪ EQ ∪ INC`（approved 总数）。

则：

```text
Detection Rate (DR)        = |Detected_V| / |V|                （|V| == 0 时输出 null + "no_valid_defects"，不得写 0.0）
Compile Error Ratio (CR)   = |CE| / |C|
Equivalent Ratio (ER)      = |EQ| / |C|
Inconclusive Ratio (IR)    = |INC| / |C|
Rejected Count             = |{approved? no}|                   （单列，不入任何比率分母）
```

**强制输出字段**：`n_total_approved = |C|`、`n_valid_non_equivalent = |V|`、`n_detected_valid = |Detected_V|`、`detection_rate`（数值或 null）、`n_compile_error`、`compile_error_ratio`、`n_equivalent`、`equivalent_ratio`、`n_inconclusive`、`inconclusive_ratio`、`n_rejected`、`evaluation_errors`（按原因分类计数）、`per_sample[]`、`corpus_sha256`、`suite_id/scenario_sha256`、`backend`、`generated_at`。

**禁止**：
- 把 `CE/EQ/INC` 任意一类混入 `DR` 的分母或分子；
- 用“通过率”“变异杀死率”替代/改名 `DR` 以掩盖分母差异；
- 在语料分类缺失时把未知样本默认当 `V` 或默认当 `EQ`。

**报告附带**（不改变主指标）：`precision_of_classification` 仅为人工审核覆盖率字段（如 `reviewed_samples / total_samples`），不是模型指标；可以另列 `invalid_suite_verdicts` 供调试。

---

## 6. 统一后端适配层：PLC Runtime Adapter Protocol

### 6.1 协议方法

`src/plc_fat_gym/adapters/base.py`：

```python
@dataclass(frozen=True)
class ProgramSource:
    name: str          # 逻辑文件名（校验：非空、<=256 bytes printable ASCII、无 / \ .. 等）
    content: str       # UTF-8 文本；不直接写磁盘路径

@dataclass(frozen=True)
class CompileOptions:
    dialect: str = "iec61131-3-ed2"
    feature_flags: Mapping[str, bool] = field(default_factory=dict)
    extra: Mapping[str, str] = field(default_factory=dict)  # 仅允许 adapter 白名单键

@dataclass(frozen=True)
class Capabilities:
    adapter_id: str
    backend_id: str
    backend_version: str
    supported_dialects: tuple[str, ...]
    per_scan_trace: bool                                  # 能否输出逐扫描周期观测
    stimulus_mode: Literal["native", "source_testbench", "none"]
    feedback_stimulus: bool                               # 是否支持运行时按输出反馈改变激励
    supported_types: tuple[SignalType, ...]
    max_scans: int | None
    max_sim_time_ms: int | None
    compile_diagnostics: bool = True
    runtime_diagnostics: bool = True

@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    diagnostics: tuple[Diagnostic, ...] = ()

@dataclass(frozen=True)
class CompileResult:
    ok: bool
    artifact_ref: str | None = None
    diagnostics: tuple[Diagnostic, ...] = ()
    artifact_sha256: str | None = None

@dataclass(frozen=True)
class ExecuteRequest:
    session_id: str
    scenario: Scenario
    artifact_ref: str
    scan_period_ms: int
    max_scans: int
    stimulus_plan: tuple[StimulusStep, ...]
    limits: Limits
    sandbox_dir: Path
    run_id: str

@dataclass(frozen=True)
class ExecutionResult:
    execution_id: str
    status: Literal["completed", "timeout", "trap", "limit_exceeded", "aborted"]
    scan_count: int
    sim_time_ms: int
    terminated_reason: str
    diagnostics: tuple[Diagnostic, ...] = ()
    trace_fidelity: Literal["per_scan", "aggregate", "none"] = "none"

@dataclass(frozen=True)
class RawScanSample:
    scan: int
    t_ms: int
    inputs: Mapping[str, Any]
    outputs: Mapping[str, Any]
    diagnostics: tuple[Diagnostic, ...] = ()

class PLCBackendAdapter(Protocol):
    def capabilities(self) -> Capabilities: ...
    def validate(self, request: ValidateRequest) -> ValidationResult: ...
    def compile(self, request: CompileRequest) -> CompileResult: ...
    def reset(self, handle: RuntimeHandle) -> None: ...
    def execute(self, request: ExecuteRequest) -> ExecutionResult: ...
    def read_trace(self, handle: ExecutionHandle) -> Iterable[RawScanSample]: ...
    def close(self, handle: RuntimeHandle | None = None) -> None: ...
```

方法契约语义：

| 方法 | 输入 | 成功语义 | 失败/能力语义 |
|---|---|---|---|
| `capabilities()` | 无 | 返回真实能力清单（每次 Session 开始探测；构建信息/版本来自二进制或固定常量） | 不得返回 advertise 但未实现的 capability；不确定的能力按 `False/"none"` 报告，并在报告 `capabilities_used` 中保留 |
| `validate()` | `ValidateRequest(session_id, scenario, program_sources, compile_options, sandbox_dir)` | 检查源文件/接口/方言语法；返回 `ok + diagnostics` | `ok=False` → Engine `ERROR(validation_error)`；如为不支持方言/特性 → `NotSupportedError(missing_capabilities)` → `UNSUPPORTED` |
| `compile()` | `CompileRequest`（含已校验源、选项、sandbox） | 生成 artifact；返回 `artifact_ref` + 可选 sha；必须在沙箱内、受超时/资源限制 | 编译错误 → `CompileResult(ok=False, diagnostics=...)` → Engine `ERROR`（候选侧 `compile_error`）；超时/沙箱故障 → `ERROR(infrastructure/adapter)` |
| `reset()` | `RuntimeHandle`（可空） | 清空运行状态/临时产物，使下一次 execute 等价于冷启动（RETAIN/持久状态按 backend 语义重置为初始值） | 不支持 reset 时抛 `NotSupportedError`；Engine 可退化为新建 Session（capabilities 中应说明） |
| `execute()` | `ExecuteRequest` | 在资源限制内执行候选程序至指定 scans/终止条件；返回 status/scan_count/sim_time_ms/terminated_reason；**只能返回实际观测到的 scan 数** | `limit_exceeded/timeout/trap` 需要 `terminated_reason` 与诊断；若判定错误归属：trap 默认 candidate；超时/资源超限若由 adapter/基础设施引起则 `ERROR(adapter/infrastructure)`；`trace_fidelity` 不足时 `ERROR`/`UNSUPPORTED` 按能力协商处理，不编造 |
| `read_trace()` | `ExecutionHandle` | 返回**严格按 scan 0..N-1 有序且完整**的 `RawScanSample`；每个样本含该 scan 的冻结输入快照与 scan 末输出；可延迟/流式，但必须满足 schema | 缺失 scan、乱序、类型不符 → 抛 `TraceIntegrityError`（Engine `ERROR`）；如果后端只能给出聚合/非逐周期数据且已声明 `per_scan_trace=False` → 运行前就应 `UNSUPPORTED`，不得运行时伪造 |
| `close()` | handle 可空 | 杀子进程/终止容器连接、释放缓存（如 IronPLC `container_drop`）、删除沙箱临时目录（Engine 最终兜底删除） | 清理异常要日志化并尽量完成其余清理；不得泄漏长期进程/端口/临时文件 |

**错误模型**（`adapters/base.py` 或 `core/errors.py`）：

```python
class AdapterError(Exception): ...
class NotSupportedError(AdapterError):
    def __init__(self, missing_capabilities: Sequence[str], detail: str = ""): ...
class TraceIntegrityError(AdapterError): ...
class CompileErrorResult(...): ...  # 体现为 CompileResult.ok=False
class ResourceLimitError(AdapterError): ...
```

- `NotSupportedError` 被 Engine 转为 `UNSUPPORTED`，且 `missing_capabilities` 写入报告；**不得**被捕获后当成 pass/fail；
- `AdapterError` 被转为 `ERROR(error_source="adapter")`；`TraceIntegrityError` 同上；
- 错误对象必须可被 JSON 报告序列化（不依赖异常字符串堆栈作为唯一信息）。

### 6.2 能力协商（Capability Negotiation）

Engine 在创建 Sandbox 后、调用 `validate/compile` 前执行：

```python
def negotiate(caps: Capabilities, scenario: Scenario,
              *, required_outputs_observable: bool = True) -> list[str]:
    """Returns missing capability identifiers (empty means compatible)."""
```

必需能力规则（V0.1）：

| 场景需求 | 检查 | 缺失时 |
|---|---|---|
| 任意验收场景 | `caps.per_scan_trace is True` | `UNSUPPORTED`（`missing_capabilities += ["per_scan_trace"]`） |
| 存在 stimulus 步骤（含多步不同输入） | `caps.stimulus_mode in {"native", "source_testbench"}`；如 `"none"` 则缺失 | `UNSUPPORTED`（`["per_scan_input_injection"]`） |
| 场景包含需要闭环反馈的扩展（schema 未来字段） | `caps.feedback_stimulus is True` | `UNSUPPORTED`（`["feedback_stimulus"]`） |
| 场景声明类型 | 所有 `io.inputs/outputs` 类型 ∈ `caps.supported_types` | `UNSUPPORTED`（`["signal_type:<T>"]`） |
| 场景方言/代码选项 | 与 `caps.supported_dialects`/adapter 校验一致 | `UNSUPPORTED`（`["dialect:<...>"]`） |
| 场景 `timing.max_scans` > `caps.max_scans` | 若 caps.max_scans 非 None 且更小 | `UNSUPPORTED`（`["max_scans"]`） |

说明：`source_testbench` 的能力是 adapter 对其自身支持的“输入测试台形态/候选契约”的诚实声明；若某候选程序（例如无 `FUNCTION_BLOCK` 封装且后端为单 PROGRAM）无法套用该 adapter 的 testbench，则 `validate`/`compile` 阶段抛 `NotSupportedError(["testbench_contract"])` → `UNSUPPORTED`。详细 IronPLC 限制见 `docs/research.md` §2.1.6–2.1.8。

### 6.3 V0.1 IronPLC Adapter（`adapters/ironplc.py`）

**目标**：首个真实后端，MIT 许可，外部进程调用；不重写 IronPLC。

- 进程接口（择一，按 Agent-2 的实际 .tools 环境定；两者均需可清理）：
  - `ironplcmcp` MCP stdio（JSON-RPC；`compile` 缓存 `container_id`，`run` 用 `duration_ms`/`freewheeling_interval_ms`/`variables`/`trace_outputs`，`container_drop` 释放）；
  - 或 `ironplcc` 生成 `.iplc` + `ironplcvm run --scans N --dump-vars`（注意 dump-vars 仅结束快照、聚合类型只能显示 `<TYPE>`，不能独立满足 per-scan trace 要求，除非配合测试台/变量采集方案并实测）；
- 能力声明（**必须诚实**，实测后填值，不得照抄本表为已验证）：
  - `backend_id = "ironplc"`；`backend_version` 从二进制/MCP version 获取；
  - `supported_dialects = ("iec61131-3-ed2", "iec61131-3-ed3")`（按 `list_options` 实测）；
  - 公开 `ironplcmcp.run` **无外部逐扫描输入注入参数** → 若 adapter 不实现 ST 测试台/Rust sidecar，则 `stimulus_mode = "none"`；若实现多源 ST 测试台（候选按 `FUNCTION_BLOCK` 契约）且实测可行，则 `stimulus_mode = "source_testbench"`，`feedback_stimulus` 仅在实测 harness 支持后置真；
  - 若 IronPLC 的 MCP `run` trace 无法直接产出逐扫描全量快照（只有 time-ordered trace / 聚合类型 null），adapter 必须按实测结果设置 `per_scan_trace`；**若不能兑现，`per_scan_trace=False` → 相应场景 `UNSUPPORTED`**。不得为了让 V0.1 demo 通过而伪报 `True`；
  - 若要兑现真正逐周期外部注入（native），需按 `docs/research.md` §2.1.8 引入 Rust sidecar（`ironplc-vm` + `ironplc-vm-variables`，pin commit + Cargo.lock），作为独立 adapter 能力/版本发布；单 PROGRAM 限制 issue #1613 和多 PROGRAM P9999 必须在 `validate` 中识别并明确报 `UNSUPPORTED`。
- `validate`：MCP `check`/`parse` 或 `project_io`；映射诊断 `{code,file,start,end,severity,message}` 到本项目 `Diagnostic`；`compile` 前总是先 `check`。
- `execute`：`compile` 得到 `container_id` 后调 `run`；`duration_ms`/task 周期由 `scan_period_ms`×`max_scans`（或按任务 INTERVAL 换算）生成，freewheeling 任务必须按场景 `scan_period_ms` 传 `freewheeling_interval_ms`（或要求场景/候选声明固定 task interval，并在报告中记录 `summary.interval_ms`）；`variables` 从场景 outputs + 测试台可观测标量生成；`limits` 只收紧不放松；失败处理：`ok:false` → 诊断转 `ERROR`/`UNSUPPORTED`；运行结束后 `container_drop`。
- `read_trace`：把 MCP `trace` + `summary` 转换为 `RawScanSample`，并校验：
  - 能证明每个 scan 的观察值/冻结输入 → `per_scan`；否则返回 `trace_fidelity="aggregate"` 并让 Engine 判 `ERROR/UNSUPPORTED`（Output 缺失）。
- `close`：释放 MCP client/subprocess、调用 `container_drop`（若持有）、等待退出、超时杀进程树、删除临时目录。
- **MCP/CLI 边界**：adapter 可调用 `ironplcmcp` 或本地二进制；不把 IronPLC 源码复制进本项目。

### 6.4 预留后端

- **V0.2 `adapters/openplc.py`**：只通过外部独立进程/容器（REST localhost HTTPS 8443 或受控 CLI/文件交换）与 OpenPLC Runtime（GPL-3.0/商业）交互；默认仅回环、禁止局域网扫描/现场总线；能力声明需实测（逐扫描 trace/强制输入/scan-level recorder 等）；不可用时 `UNSUPPORTED`；MIT 核心内不得 import/copy GPL；发布 Docker 时按 GPL 义务处理。架构接口与 IronPLC 完全相同。
- **V0.3 `adapters/plcsim.py`**：仅保留 `PLCBackendAdapter` 的 stub，`capabilities()` 返回 `supported_dialects=()`、`per_scan_trace=False`、`stimulus_mode="none"` 等并抛 `NotSupportedError`；任何调用返回 `UNSUPPORTED`；不得伪造具体 PLCSIM API（待实际接入时调研/实现）。
- **V0.4 `adapters/codesys.py`**：同上，stub；接口规范先行。
- **AdapterRegistry**：`register(id, factory)`、`create(id)`、allowlist 只包含显式注册的 adapter；拒绝 `runtime=...` 任意模块导入；CLI `--runtime` 仅接受已注册 id。

---

## 7. Session、Engine 执行流程与隔离

### 7.1 生命周期（`core/engine.py`、`core/session.py`）

```text
Engine.run(scenario, program_sources, adapter, config) -> RunReport
  1. load/validate Scenario（若传路径）；计算 scenario_sha256
  2. 校验 ProgramSource 名称/内容/大小；计算 program_sha256
  3. 创建 Session：mkdtemp(prefix="plc-fat-gym-", dir=<configured tmp root>)，权限收紧；
     规范化路径、拒绝符号链接/穿越；写入 candidate 源文件副本（只读/不可执行）
  4. caps = adapter.capabilities()；negotiate(caps, scenario) -> missing ? UNSUPPORTED -> 报告 -> 清理
  5. adapter.validate() / adapter.compile()；失败 -> ERROR（diagnostics）-> 清理
  6. adapter.reset()（如适用）；调用 adapter.execute()（ExecRequest 含 IOMapper 生成的 stimulus_plan）；
     在子进程/后端外层施加墙钟超时（<limits.wall_clock_s）与输出字节上限
  7. 读取 adapter.read_trace() -> TraceRecorder 校验/写入 trace.jsonl；计算 trace_sha256
  8. 根据 ExecutionResult + trace 完整性 + AssertionEngine 输出，按优先级合成五态 verdict
  9. 写 run.json + report.html；返回 RunReport
 10. finally：adapter.close()；kill 残余子进程；删除沙箱临时目录
```

- **Session** 持有：`sandbox_dir`、`adapter handle`、`TraceRecorder`、取消标志、已用资源账本；每 Session 只运行一次逻辑验收（多次可重复运行采用新 Session 或显式 reset+新 run_id）；
- **EngineConfig**（本地可调，不可被场景突破）：全局硬上限 `hard_max_scans`、`hard_wall_clock_s`（如 120 s）、`hard_max_trace_bytes`、`scenario_root`、`tmp_root`；场景 `limits` 可收紧但不可放宽超过 Engine 硬上限（Engine 取 `min(...)`）；
- **超时强杀**：后端进程必须可以被强制终止（含进程树），不能仅依赖线程 interrupt；超时后仍要尝试读取已有诊断/terminated_reason 并写入 `ERROR(infrastructure/timeout)`；保持沙箱清理；
- **重放/复现**：相同输入/后端/选项两次运行应得到相同 `trace_sha256`（adapter 声明确定性前提下）；`RegressionEngine`/contract tests 需包含两次运行对比。

### 7.2 指纹与规范化

`core/hashing.py`：

```python
def canonical_json_bytes(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

def scenario_sha256(scenario: Scenario) -> str:
    # dump mode='json', exclude runtime-only fields; canonical JSON then sha256
    return sha256(canonical_json_bytes(scenario.model_dump(mode="json"))).hexdigest()

def program_sha256(sources: Sequence[ProgramSource]) -> str:
    # 以逻辑名升序；每项注入分帧："name\0<len>" + b":" + content_bytes + b"\0"
    h = hashlib.sha256()
    for src in sorted(sources, key=lambda s: s.name):
        b = src.content.encode("utf-8")
        h.update(src.name.encode("ascii")); h.update(b"\0"); h.update(str(len(b)).encode("ascii")); h.update(b":"); h.update(b); h.update(b"\0")
    return h.hexdigest()

def compile_options_sha256(opts: CompileOptions) -> str: ...
def trace_sha256(trace_path: Path) -> str: ...  # sha256 of file bytes
```

- 指纹写入 `run.json`/`trace_header`/HTML footer；测试固定向量（空输入、单文件、多文件顺序无关等）；
- 任何“同一逻辑内容、不同换行符/文件顺序”的变化如影响候选源码字节，都视为不同 `program_sha256`（不做规范化换行）；如需忽略 BOM/换行，由未来版本明确约定，V0.1 不隐式规范化。

### 7.3 隔离与资源限制（与 safety-boundaries 对应）

- 每次运行独立临时沙箱目录；chmod 限制在当前用户范围内；路径解析必须 `resolved.is_relative_to(sandbox_root)`；拒绝 `..`、绝对路径、symlink target 越界；ProgramSource 名称仅允许 ASCII 文件名（禁止分隔符）；
- 候选源文件只读复制；不允许候选代码引用绝对路径（ST 语言无文件 I/O 能力，但 adapter/测试台生成文件要限域；不允许把任意用户路径传给 backend）；
- 最大模拟时长 `timing.max_scans × scan_period_ms`；最大扫描数 `timing.max_scans`；墙钟超时 `limits.wall_clock_s`（钩子强制 kill）；trace 大小上限 `limits.max_trace_bytes`；adapter 输出上限 `limits.max_adapter_output_bytes`（截断时结束并报 limit_exceeded，不能当完整）；
- 环境变量白名单；不把宿主凭据/代理/SSH key 透传给子进程；子进程工作目录固定为 sandbox；不开放入站端口；仅允许必需的回环后端通信；
- 审计日志：run 目录保留 `run.json`、`trace.jsonl`、`report.html`、可选 `diagnostics.json`；不保留临时源码在沙箱外（或按配置保留受控 `artifacts/` 并标注）。

---

## 8. 接入层规范

### 8.1 Python SDK（`src/plc_fat_gym/sdk.py`）

面向脚本/测试/CI 的稳定门面（只暴露 Core API，不暴露 adapter 细节给普通用户；高级用户可传 adapter 实例）：

```python
from plc_fat_gym import (
    Scenario, ProgramSource, RunReport, Verdict,
    load_scenario, list_scenarios, run_scenario,
    replay_trace, diff_traces, evaluate_test_quality,
    register_adapter, get_adapter,
)
```

- `load_scenario(path) -> Scenario`；`list_scenarios(root) -> list[ScenarioSummary]`；
- `run_scenario(scenario: Scenario | Path | str, program_sources: Sequence[ProgramSource] | Mapping[str, str],
                *, runtime: str = "ironplc", output_dir: Path | None = None,
                compile_options: CompileOptions | None = None, engine_config: EngineConfig | None = None) -> RunReport`；
- `replay_trace(trace_path) -> TraceView`；`diff_traces(a: TraceView, b: TraceView, ...) -> TraceDiff`；
- `evaluate_test_quality(scenario: Scenario, corpus_dir: Path, *, runtime="ironplc", output_dir=None) -> TestQualityReport`（V0.3）；
- 所有公共异常从 `plc_fat_gym.errors` 导出（`ScenarioValidationError`、`UnsupportedCapabilityError`、`TraceFormatError`、`SandboxViolationError` 等）；返回对象均可 `model_dump()` 序列化。

### 8.2 Typer CLI（`src/plc_fat_gym/cli.py`）

命令名 `plc-fat-gym`（`pyproject.toml` 的 `[project.scripts]`）：

| 命令 | 作用 | 关键参数 | 退出码 |
|---|---|---|---|
| `plc-fat-gym version` | 版本/支持 schema | — | 0 |
| `plc-fat-gym scenario validate PATH` | 场景校验（schema + 语义） | `--json` | 0 合法 / 2 非法 |
| `plc-fat-gym scenario list DIR` | 列出案例（id/title/category） | `--json` | 0 |
| `plc-fat-gym run SCENARIO --program PATH...` | 跑单场景验收 | `--runtime ironplc`、`--dialect`、`--out DIR`、`--json`（可多个 `--program` 源文件） | 0 PASS / 1 FAIL / 2 ERROR / 3 UNSUPPORTED / 4 INCONCLUSIVE / 64 用法错误 |
| `plc-fat-gym replay TRACE.jsonl` | 校验并查看 trace | `--json`、`--summary` | 0 / 2 trace 非法 |
| `plc-fat-gym diff A.jsonl B.jsonl` | trace 对比 | `--json` | 0 无差异 / 1 有差异 / 2 非法 |
| `plc-fat-gym test-quality --scenario SCENARIO --corpus DIR` | 测试质量评估（V0.3） | `--runtime`、`--out DIR`、`--json` | 0 完成 / 2 错误（无有效样本时仍 0 且 detection_rate=null） |
| `plc-fat-gym report render RUN_DIR` | 重新生成 HTML | `--out` | 0 / 2 |
| `plc-fat-gym mcp serve` | 启动 MCP stdio server | — | 按 MCP 运行 |

- CLI 只做参数解析/调用 SDK/打印人类或 JSON 摘要；默认人读摘要包含 `verdict`、断言失败列表、报告/轨迹路径；`--json` 输出机器可读 `RunReport` 摘要（不混入日志）；
- 标准输出不打印大 trace；日志走 stderr；所有路径参数做本地存在性与规范化检查；
- 不提供 `--host`、`--url`、`--plc-ip` 等真实目标连接参数。

### 8.3 MCP Server（`src/plc_fat_gym/mcp_server/`）

- 实现使用官方 `mcp` Python SDK（v2：`from mcp.server import MCPServer`；**锁定版本**，若团队文档写 `FastMCP` 需改为 `MCPServer`；`mcp.run()` 默认 stdio；日志走 stderr，不放 stdout；见 `docs/research.md` §2.9）；
- 薄封装：tools 调用 SDK/Core；工具输入 schema 由类型注解+docstring/Pydantic 自动生成；绝不把内部 trace 文件路径当任意读取入口；
- 建议工具集（V0.1）：

| Tool | 读/写 | 输入 | 输出 |
|---|---|---|---|
| `list_scenarios` | 只读 | `category?`, `tag?` | summaries（id/title/category/difficulty/schema_version） |
| `get_scenario` | 只读 | `scenario_id` | scenario YAML 规范化 JSON（不含宿主绝对路径） |
| `validate_scenario` | 只读 | `scenario_id` 或 `yaml_text` | `{ok, diagnostics}` |
| `get_runtime_capabilities` | 只读 | `runtime`（白名单） | Capabilities JSON |
| `run_scenario` | 计算（不修改外部状态） | `scenario_id`, `program_sources`（name/content 数组）、`runtime?`、`compile_options?` | RunReport 摘要（含 verdict、assertions、trace sha、run_id、artifact 路径/URI 仅限 run 目录内） |
| `get_run_report` | 只读 | `run_id` | 该 run 的 RunReport JSON（限受管 run 目录） |
| `replay_trace` | 只读 | `run_id`（或受管 trace id） | trace 摘要/记录（限量） |
| `diff_traces` | 只读 | `baseline_run_id`, `candidate_run_id` | TraceDiff 摘要 |
| `evaluate_test_quality` | 计算（V0.3） | `scenario_id`, `corpus_id?` | TestQualityReport（只读本地已审核语料） |
| `get_safety_boundaries` | 只读 | — | 安全边界/认证声明文本（提示调用方） |

- 工具注解：只读工具 `ToolAnnotations(read_only_hint=True, open_world_hint=False)`；所有工具都不访问公网/内网任意地址；
- MCP 层 `run_scenario` 的 `run_id` 与 artifacts 仅保存在受管输出根（`output_root/{run_id}/`）；拒绝 `../`、绝对路径等；
- **协议级集成测试**：使用 `Client(mcp, raise_exceptions=True)` in-memory 测试所有工具 schema 与结果；另用 `StdioServerParameters` 启动子进程（stdio）测试真实传输；工具入参坏类型/越界由 SDK 拒绝并断言可读错误（见 `docs/research.md` §2.9 引用文档）；
- MCP 只是外部协议之一；**删除 MCP 依赖后，Python SDK/CLI 与 Core 必须完整可运行**（CI 需有 `import-plc_fat_gym-core` 不 import `mcp` 的测试：如 `python -c "import plc_fat_gym; ..."` 断言 `mcp` 未被加载）。

---

## 9. 仓库目录规范

```text
plc-fat-gym/
├── docs/
│   ├── research.md                    # 本调研 docs/research.md（已完成）
│   ├── architecture.md                # 本文档
│   └── safety-boundaries.md           # 安全与隔离边界
├── pyproject.toml                     # 包元数据/依赖/脚本入口（Agent-2 负责）
├── src/plc_fat_gym/
│   ├── __init__.py
│   ├── sdk.py
│   ├── cli.py
│   ├── config.py                      # EngineConfig/默认路径/硬上限
│   ├── errors.py
│   ├── scenarios/
│   │   ├── __init__.py
│   │   ├── models.py                  # Pydantic v2 Scenario 模型
│   │   ├── loader.py                  # YAML 加载/安全解析/哈希
│   │   └── schema.py                  # JSON Schema 导出/校验
│   ├── core/
│   │   ├── __init__.py
│   │   ├── clock.py                   # VirtualClock
│   │   ├── io_mapper.py               # IOMapper
│   │   ├── hashing.py                 # SHA-256 规范算法
│   │   ├── sandbox.py                 # 临时沙箱/路径校验/清理
│   │   ├── session.py                 # Session 资源账本
│   │   └── engine.py                  # Engine 编排/裁决
│   ├── verification/
│   │   ├── __init__.py
│   │   ├── verdicts.py                # 五态枚举/优先级/合成
│   │   ├── assertions.py              # AssertionEngine
│   │   ├── regression.py              # RegressionEngine
│   │   └── test_quality.py            # TestQualityEngine
│   ├── trace/
│   │   ├── __init__.py
│   │   ├── recorder.py                # TraceRecorder（JSONL）
│   │   ├── replay.py                  # TraceReplay/TraceView
│   │   ├── diff.py                    # TraceDiff
│   │   └── models.py                  # TraceHeader/ScanRecord
│   ├── reports/
│   │   ├── __init__.py
│   │   ├── json_report.py             # run.json / TestQualityReport
│   │   └── html_report.py             # report.html（转义/无外链）
│   ├── adapters/
│   │   ├── __init__.py
│   │   ├── base.py                    # Protocol + dataclasses + errors
│   │   ├── capabilities.py            # Capabilities/negotiate
│   │   ├── registry.py                # AdapterRegistry allowlist
│   │   ├── ironplc.py                 # V0.1 真实后端
│   │   ├── openplc.py                 # V0.2 预留（外部进程）
│   │   ├── plcsim.py                  # V0.3 stub
│   │   └── codesys.py                 # V0.4 stub
│   └── mcp_server/
│       ├── __init__.py
│       ├── tools.py
│       └── server.py                  # MCPServer("plc-fat-gym"); stdio 默认
├── schemas/
│   ├── scenario-0.1.0.schema.json     # 由 model_json_schema 生成，CI 校验一致
│   ├── trace-0.1.0.schema.json
│   └── report-0.1.0.schema.json
├── scenarios/
│   ├── <category>/<scenario-id>.yaml
│   └── defects/<scenario-id>/...      # V0.3 人工审核缺陷语料（样本+manifest）
├── tests/
│   ├── unit/                          # 纯函数/模型/断言/IOMapper/哈希
│   ├── contract/                      # schema 契约/五态/能力协商/适配器协议
│   ├── integration/                   # IronPLC 端到端/沙箱逃逸/超限/回放
│   └── fixtures/                      # 最小合法/非法场景、示例 ST、期望 trace
└── .tools/                            # 本机工具/环境（Agent-2 负责；不入 Python 包）
```

**命名与模块约束**：
- 核心模块不得从 `adapters.ironplc` 直接 import 到 `cli.py`/`sdk.py`/`mcp_server`；依赖方向：`access → core/verification/trace/reports → adapters.base`；具体 adapter 由 `registry` 在 Engine 内解析；
- 所有跨层数据尽量不可变 dataclass/Pydantic；共享枚举从 `verification/verdicts.py`、`adapters/base.py` 导出；
- 版本化字段：`schema_version` 出现在每个序列化文件；不兼容改动必须 bump schema（`0.1.0` → `0.2.0` 或 `1.0.0`）。

---

## 10. 开发里程碑（V0.0.1 → V1.0.0）

| 版本 | 主题 | 关键交付 | 出口验收（Definition of Done） |
|---|---|---|---|
| **V0.0.1** | 骨架与数据契约 | package skeleton、`pyproject.toml`、Scenario Pydantic v2 模型 + `scenario-0.1.0.schema.json`、YAML loader（拒重复键/非法字段）、`VirtualClock`、`IOMapper`（单位测试）、`TraceRecorder/TraceReplay` 基础、`plc-fat-gym scenario validate`、错误模型 | 合法/非法场景 fixture 全部通过；schema 与 Pydantic 行为一致；CI 单测通过；不依赖真实 PLC/网络 |
| **V0.0.2** | IronPLC Adapter MVP | `adapters/base.py` 协议与 `Capabilities`、`registry`、`ironplc.py` 接入 `ironplcmcp`/`ironplcvm`（validate/compile/execute/read_trace/close/container_drop 清理）；能力协商与 `UNSUPPORTED` 路径；基础断言 `value_at/window_all/window_never`；`run` 端到端最小示例；沙箱/墙钟超时/清理 | 一条场景（如 conveyor-start-stop-001）在 IronPLC 上真实跑通并被正确裁决（FAIL 样例也被正确检出）；能力缺失时明确 `UNSUPPORTED` 而非伪造；无 GPL 依赖；无 `mcp` import 泄漏进 core |
| **V0.0.3** | 验收闭环与证据 | 全部 V0.1 断言、五态合成优先级表、`run.json` + `report.html`（转义/无外链）、SHA-256 指纹（scenario/program/trace）、`TraceDiff`、`RegressionEngine`、`reset/replay` 一致性测试、资源上限/错误分类完整覆盖 | 单元+契约+集成测试通过；trace schema 校验通过；回放与首次 run `trace_sha256` 一致（在确定性后端上）；超限/超时/坏 trace 得到定义的 ERROR/INCONCLUSIVE |
| **V0.1.0** | Public Alpha | Python SDK + Typer CLI + MCP Server（stdio、in-memory+子进程测试）三接入层；开放 YAML 场景库 ≥10 条（覆盖 latch/interlock/timer/counter/sequence 等，带 provenance/review）；完成安全边界测试（路径穿越/非法文件名/超限/孤儿进程清理）；docs（research/architecture/safety）完整 | 外部用户可 `pip install -e .` 后按 README 跑通 CLI 与 Python SDK；MCP 工具通过 schema 测试；≥10 场景通过 IronPLC 或多场景明确标注 `UNSUPPORTED`（不得假 PASS）；CI 绿灯；发布 tag 与 CHANGELOG |
| **V0.2.0** | 多后端与 GPL 隔离 | `adapters/openplc.py`（外部独立进程/容器 + 回环 REST/CLI；GPL 许可隔离与 `THIRD_PARTY_NOTICES.md`）；跨后端 capability negotiation 回归；IronPLC Rust 变量注入 sidecar 评估/可选实现（若实现则按 `ironplc-vm-variables` 文档与测试）；PLCSIM/Codesys stub 显式 `UNSUPPORTED` | 同一场景可在两端运行且五态结果/证据可比较；GPL 代码不出现在 MIT 包源码/链接中；capability 报告真实；stub adapter 不伪造能力；许可文档通过审查 |
| **V0.3.0** | Test Quality Alpha | `TestQualityEngine`、`DefectSample` schema、人工审核流程/审批字段、四类分类与严格分母、`TestQualityReport`（JSON/HTML）、至少 1 个场景的 reviewed 缺陷语料到齐（含 valid_non_equivalent、compile_error、equivalent、inconclusive 示例）；MCP `evaluate_test_quality`；回归/审计测试 | 公式单测（含 null 分母、类别互斥/完备）通过；报告可复算 `DR = |Detected_V|/|V|`；CE/EQ/INC 不进入分母；人工审核记录完备；每种分类有 fixture 覆盖 |
| **V0.4.0** | Regression/CI 与基准扩展 | 场景库扩展（≥30 案例，DEFECTS 正/负样本）、`RegressionEngine` 多版本基线、CI 集成、性能与资源预算（trace 大小/运行耗时上限）、MCP/CLI 稳定性 | 基准可重复运行；回归对比报告可读；性能预算不退化；文档含贡献新场景/新缺陷样本流程 |
| **V1.0.0** | 稳定版 | `schema 1.0.0` 冻结（兼容政策：新增可选字段 minor，破坏性 major）；多后端可用性诚实标注（IronPLC 完整；OpenPLC 外部；PLCSIM/Codesys 按实际）；完整 API/CLI/MCP 文档、迁移指南、许可证与安全声明审计、benchmark release | 冻结 schema 与契约测试全过；许可证审计（无 GPL/无许可代码混入）；> = 3 个后端/适配器状态与 capability 文档一致；对外发布清单完成 |

---

## 11. 多成员协作契约（边界与交付纪律）

> Wave 1 仅 Agent-1（本文档与 research/safety）与 Agent-2（运行时/适配层/pyproject/src/tests/scenarios/.tools）并行；本表供后续成员认领模块与评审使用。

| 领域 | 拥有模块/文件 | 必须消费的契约 | 不得越界 |
|---|---|---|---|
| 调研与架构（Agent-1） | `docs/research.md`, `docs/architecture.md`, `docs/safety-boundaries.md` | — | 不创建/修改 `pyproject.toml`、`src/`、`tests/`、`scenarios/`、`.tools/` |
| 运行时与适配层（Agent-2） | `pyproject.toml`, `src/plc_fat_gym/adapters/**`, `src/plc_fat_gym/core/sandbox.py`, `.tools/**`, `tests/contract/adapters_*`, `tests/integration/**` | 本文档 §6（Adapter Protocol）、§7（Session/Engine 约束）、safety-boundaries | 不在 `adapters` 中做 verdict 判定；不在 core 中复制 GPL 代码；不得绕过 sandbox |
| 场景与模型 | `src/plc_fat_gym/scenarios/**`, `schemas/**`, `scenarios/**`, `tests/fixtures/scenarios*` | §3.2 Scenario 模型/§3.4 Trace schema | 不在 YAML 引入任意 host/url/网络字段；未知字段不得放行 |
| 核心/验证/证据 | `src/plc_fat_gym/core/**`（sandbox 除外按 Agent-2 协调）、`verification/**`, `trace/**`, `reports/**` | §3.3–§5、§9 | 断言引擎不得引入 LLM/网络；不得把编译通过当 PASS；TestQuality 不得污染分母 |
| 接入层 | `src/plc_fat_gym/sdk.py`, `cli.py`, `mcp_server/**`, `tests/contract/mcp_*` | §8 | MCP 层不得直连具体 adapter/二进制；不得暴露任意路径读取；核心不得依赖 `mcp` |
| 测试/质量 | `tests/**`（按模块归属分工） | 上述全部契约 | 必须为关键路径提供：schema 正/负例、五态矩阵、能力协商、超时/沙箱、公式分母、MCP 协议级 | 

**评审门槛**：
1. 任何实现性 PR 必须能通过 `pytest -q`（单元+契约+可行的集成测试）；未通过不得标 done；
2. 修改公共模型/schema/verdict/protocol 必须同步本文档或提 ADR（架构决策记录）并 bump schema 版本（若破坏兼容）；
3. 新增场景必须带 `provenance`（author/reviewed_by/at/license）；新增缺陷语料必须 `review.status=approved` 且分类明确；
4. 禁止把未实测的能力写成 `True`（IronPLC `run` 无逐扫描外部注入是已知事实；只有实测通过的 adapter 能力才可 advertise）；
5. 任何安全边界相关修改必须同步 `docs/safety-boundaries.md` 与安全测试。

---

## 12. 关键架构决策摘要（供评审快速回忆）

| ID | 决策 | 理由 |
|---|---|---|
| AD-01 | 核心不依赖 MCP；MCP 只是接入层 | 协议解耦；MCP v2/协议仍在演进（`FastMCP→MCPServer`）；去掉 MCP 仍可用 |
| AD-02 | V0.1 首选 IronPLC（MIT）外部进程；不重写编译器/VM | 许可证干净、确定性 VM/诊断/轨迹；降低 V0.1 风险 |
| AD-03 | OpenPLC/matiec 只允许 V0.2+ 外部进程/容器适配 | GPL-3.0 隔离，MIT 核心不链接/不复制；Docker 分发履行 GPL |
| AD-04 | 五态：PASS/FAIL/ERROR/UNSUPPORTED/INCONCLUSIVE；优先级 `UNSUPPORTED > ERROR > INCONCLUSIVE > FAIL > PASS` | 避免把编译/基础设施/能力缺失误报为功能失败；编译 PASS ≠ 验收 PASS |
| AD-05 | 测试质量四分类、严格分母、detected 定义（FAIL 或 candidate runtime ERROR） | 自动变异/声明式测试的噪声必须剔除；指标可复算、审计 |
| AD-06 | Trace 为版本化 JSONL（header + 每 scan 一行），含输入快照/输出采样/哈希 | 逐周期证据链、可 replay/diff；与 IronPLC MCP trace 解耦 |
| AD-07 | 断言引擎纯确定性，不使用 LLM/墙钟/网络 | 评审可复现；避免 AI 判定漂移 |
| AD-08 | 能力协商前置；`source_testbench` 与 `native` 明确区分；不虚报 | 诚实表达 IronPLC `run` 无逐周期外部刺激的现状；为 Rust 变量注入预留 |
| AD-09 | 所有不可信源码在独立沙箱/子进程执行，硬超时/上限/清理 | AI 生成代码视为不可信输入；满足安全边界 |
| AD-10 | 场景/缺陷语料有人工审签与 provenance | 参考 conformance traces 的 AI-generated provenance 风险；保证 oracle 可信 |

---

*本文档与 `docs/research.md`（许可证/竞品事实）及 `docs/safety-boundaries.md`（红线/免责声明）共同构成 V0.1 架构基线。*
