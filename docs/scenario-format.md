# 场景格式规范（`schema_version: "1.0"`）

PLC-FAT-Gym 的每个工业场景是一个目录，内置 `scenario.yaml`（场景定义）、`tests.yaml`（确定性测试用例集）与可选的 `defective_examples/manifest.yaml`（缺陷样本清单）。三者均由 Pydantic 模型校验，并由 `ScenarioValidator` 导出 JSON Schema 到 `schemas/` 目录。**所有 YAML 映射禁止重复键，所有模型禁止未知字段（`extra="forbid"`）。**

```
scenarios/<scenario_id>/
├── scenario.yaml                    # 必需：场景规格（ScenarioSpec）
├── tests.yaml                       # 必需：测试套件（ScenarioTestSuite）
├── reference.st                     # 可选：参考实现（ST 源码）
└── defective_examples/
    ├── manifest.yaml                # 可选：缺陷样本清单（DefectsManifest）
    ├── missing_latch.st             # 每个清单条目一个单层文件名
    └── ...
```

`<scenario_id>` 与测试用例 / 缺陷样本 ID 必须匹配 `^[a-z0-9][a-z0-9_-]{1,63}$`。任何路径穿越、绝对路径、盘符、`..`、控制字符或 Windows 保留设备名（`CON`、`NUL` 等）都会被拒绝。

**安装包内的数据布局：** 源码检出直接使用仓库根目录的 `scenarios/`、`schemas/` 与 `docs/`。构建后的 wheel 把这些目录映射到 `plc_fat_gym/_data/scenarios`、`plc_fat_gym/_data/schemas` 与 `plc_fat_gym/_data/docs`；场景加载器在找不到仓库检出目录（例如从其他工作目录运行已安装的 CLI）时，通过 `importlib.resources` 从包内数据读取，因此内置 5 个场景在仓库外也可用。

---

## 1. `scenario.yaml`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `schema_version` | `"1.0"` | 固定版本号 |
| `id` | `^[a-z0-9][a-z0-9_-]{1,63}$` | 场景唯一标识，也是目录名 |
| `name` / `name_en` | 非空字符串 / 字符串 | 场景名称（中文 / 英文） |
| `description` / `description_en` | 字符串 | 场景描述 |
| `category` | 非空字符串 | 分类标签（如 `motor_control`、`counting`） |
| `difficulty` | `beginner` \| `intermediate` \| `advanced` | 难度，默认 `beginner` |
| `environment` | `EnvironmentSpec` | 执行环境约束，见下表 |
| `inputs` | `dict[str, IOSpec]`，至少 1 项 | PLC 输入变量声明 |
| `outputs` | `dict[str, IOSpec]`，至少 1 项 | PLC 输出变量声明 |
| `requirements` | `list[RequirementSpec]` | 功能需求条目（可被测试用例引用） |

### 1.1 `environment`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `simulation_only` | 必须为 `true` | 仅允许隔离的内存仿真环境；`false` 或其它值直接校验失败 |
| `scan_interval_ms` | 整数 `1..10000`，默认 `10` | 扫描周期（毫秒） |
| `duration_ms` | 整数 `1..60000`，默认 `1000` | 场景标称时长（毫秒） |
| `max_scans` | 整数 `1..1000` 或 `null` | 显式最大扫描数；缺省时取 `min(1000, max(1, duration_ms // scan_interval_ms))` |
| `dialect` | 字符串，默认 `iec61131-3-ed2` | ST 方言标识 |
| `supported_scan_intervals` | `list[int]` 或 `null`，默认 `null` | 场景支持的扫描周期列表。`null` 表示不额外限制（合法的 1..10000 均可请求）；非空列表表示只有列表内的周期可用于该场景。内置的 `traffic_light_003`、`multi_conveyor_005`、`conveyor_sorting_001` 声明 `[10]`（其定时断言的证据只在 10 ms 周期下成立），其余场景为 `null` |

**有效最大扫描数（effective max scans）**：`max_scans` 非空时取 `max_scans`，否则取 `min(1000, max(1, duration_ms // scan_interval_ms))`。测试步骤的 `scan` 必须严格小于该值。

**扫描周期限制（`supported_scan_intervals`）**：显式请求的 `scan_interval_ms`（Python API、CLI `--scan-interval-ms` 或 MCP `run_scenario`）若与场景声明的非空列表不符，执行入口必须明确报错并以非零状态退出，不得静默改用其它周期，也不得把在该周期下产生的 `REJECTED` 当作有效证据。`null` 只表示场景未声明周期限制，不表示所有周期下的定时行为都已获得实测验证。

### 1.2 `inputs` / `outputs` 条目（`IOSpec`）

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `type` | 受支持的 IEC 61131-3 类型 | `BOOL`、`SINT`、`INT`、`DINT`、`LINT`、`USINT`、`UINT`、`UDINT`、`ULINT`、`REAL`、`LREAL`、`BYTE`、`WORD`、`DWORD`、`LWORD`、`TIME`、`STRING`、`WSTRING`（大小写不敏感，统一归一为大写） |
| `initial` | `bool` \| `int` \| `float` \| `str` \| `null` | 初始值；输入未声明 `initial` 时使用该类型零值（`BOOL→false`、整数→`0`、浮点→`0.0`、`TIME→0`、字符串→`""`） |
| `tolerance` | 非负浮点数或 `null` | 该输出变量的默认绝对容差（仅输出比较用） |
| `description` / `description_en` | 字符串 | 变量描述 |

### 1.3 `requirements` 条目

| 字段 | 说明 |
|---|---|
| `id` | 需求 ID（1–64 字符，如 `R001`） |
| `description` | 需求描述（非空） |
| `description_en` | 英文描述（可选） |

---

## 2. `tests.yaml`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `schema_version` | `"1.0"` | 固定版本号 |
| `scenario_id` | 字符串或 `null` | 可选场景 ID 回填 |
| `test_cases` | `list[TestCaseSpec]`，至少 1 项 | 测试用例列表，ID 不得重复 |

### 2.1 `TestCaseSpec`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `^[a-z0-9][a-z0-9_-]{1,63}$` | 用例 ID（场景内唯一） |
| `name` / `name_en` | 字符串 | 用例名称 |
| `category` | `normal` \| `fault` \| `boundary` \| `recovery` \| `initialization` | 用例类别，默认 `normal` |
| `requirement_ids` | `list[str]` | 引用的需求 ID；若场景声明了 `requirements`，未知 ID 校验失败 |
| `scan_interval_ms` | 整数 `1..10000` 或 `null` | 单用例扫描周期覆盖（可选） |
| `total_scans` | 整数 `1..1000` 或 `null` | 总扫描数；缺省取 `max(step.scan) + 1` |
| `steps` | `list[TestStepSpec]`，至少 1 项 | 激励与期望步骤 |

### 2.2 `TestStepSpec`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `scan` | 整数 `>= 0` | 0 基扫描索引 |
| `set` | `dict[str, Any]` | 在该扫描周期设置的输入变量；键必须是已声明的 `inputs` |
| `expect` | `dict[str, Any]` | 在该扫描周期结束时断言输出变量；键必须是已声明的 `outputs` |
| `tolerance` | `float` 或 `dict[str, float]` 或 `null` | 本步骤的容差覆盖（标量作用于该步骤全部期望；字典按变量名覆盖） |

### 2.3 语义校验规则

- `set` 只能引用 `inputs`，`expect` 只能引用 `outputs`，否则校验失败。
- 同一用例内 `scan` 必须**严格递增**（不允许相等或回退）。
- 每个 `step.scan < effective_max_scans`。
- 每个用例的有效总扫描数：`max(total_scans if set else 0, max(step.scan) + 1)`；至少为 `max(step.scan) + 1`。
- 未声明的 `requirement_ids`（当场景 `requirements` 非空时）校验失败。

---

## 3. `defective_examples/manifest.yaml`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `schema_version` | `"1.0"` | 固定版本号 |
| `defects` | `list[DefectSampleSpec]` | 缺陷样本列表，ID 不得重复 |

### 3.1 `DefectSampleSpec`

| 字段 | 类型 / 约束 | 说明 |
|---|---|---|
| `id` | `^[a-z0-9][a-z0-9_-]{1,63}$` | 样本 ID（唯一） |
| `file` | 单层安全文件名（≤256，无分隔符、无 `..`、非保留名） | 相对 `defective_examples/` 的 ST 源文件名 |
| `name` / `name_en` | 非空字符串 / 字符串 | 样本名称 |
| `description` / `description_en` | 字符串 | 缺陷说明 |
| `category` | `valid_non_equivalent` \| `compile_error` \| `equivalent_mutant` \| `inconclusive` | 声明的缺陷类别（默认 `valid_non_equivalent`） |
| `defect_type` | 字符串，默认 `logic` | 缺陷类型标签（如 `off_by_one`） |
| `target_requirement_ids` | `list[str]` | 关联需求 ID |
| `reviewed_by` | 字符串，默认 `human_curated` | 审核标记 |

`file` 解析后必须仍位于 `defective_examples/` 目录内，且每个清单条目对应的源文件必须存在。

### 3.2 测试质量统计口径（`TestQualityEngine`）

每个缺陷样本的 `observed_category` 依据**实际执行证据**判定（声明优先于观察的旧行为已废弃），检出率分母**只包含** `valid_non_equivalent`：

1. 编译失败（`compilation_passed == false`）→ `compile_error`，`detected = false`（**不计入分母**），无论清单声明为何类。
2. 否则，结果 `REJECTED` → `valid_non_equivalent`，`detected = true`（**计入分子与分母**）；即使清单声明为 `equivalent_mutant` 或 `compile_error` 也如此（观察优先于声明，并保留声明不一致证据）。
3. 否则，结果 `ACCEPTED`：若清单声明为 `equivalent_mutant`，判为 `equivalent_mutant`，`detected = false`（**不计入分母**）；其它声明一律判为 `valid_non_equivalent` 漏检（`detected = false`，计入分母并进入 `missed_sample_ids`）。
4. 否则（结果为 `ERROR` / `UNSUPPORTED` / `INCONCLUSIVE`）→ `inconclusive`，`detected = false`（**不计入分母**）。

报告的 `TestQualityReport` 保留 `valid_non_equivalent_count`、`detected_count`、`missed_count`、`compile_error_count`、`equivalent_mutant_count`、`inconclusive_count`、`detection_rate`（分母为 0 时为 `null`）、`detection_rate_pct`、`missed_sample_ids` 与 `items`。每个缺陷样本项新增 `observed_case_ids`（实际观测到的用例 ID）与 `declaration_matches_observation`（声明类别是否与实际一致），用于审阅声明与证据的差异。

`detection_rate = detected_count / valid_non_equivalent_count`；分母为 0 时 `detection_rate` 与 `detection_rate_pct` 均为 `null`。例如 2 个检出 + 1 个漏检的有效缺陷，另有 1 个编译失败、1 个等价变异、1 个不可判定样本时，检出率是 `2/3 = 66.67%`，而不是 `3/6`。

---

## 4. 时序语义

- 扫描索引 `scan` 从 **0** 开始；第 `scan` 行的仿真时间戳为 `timestamp_ms = scan * scan_interval_ms`（确定性虚拟时钟 `VirtualClock`）。
- **输入保持（sticky）语义**：`set` 中的输入值从该扫描周期开始生效，并一直保持到后续某步骤再次覆盖它；未出现的输入保持初始值（`initial` 或类型默认值）。`IOMapper.expand_inputs_timeline` 可展开为逐扫描周期快照。
- **采样点**：trace 行记录该扫描周期执行完 PLC 逻辑后的输出值（end-of-scan），以及该扫描周期生效的输入值。
- **用例隔离**：每个测试用例都在 `backend.reset()` 之后独立执行，前一个用例的状态、定时器、计数器不会泄漏到下一个用例。
- **扫描数**：单个用例执行 `total_scans = max(case.total_scans or 0, max(step.scan) + 1)` 个扫描周期。实际使用的 `scan_interval_ms` 优先级：`run_scenario(..., scan_interval_ms=...)` 显式参数 > 用例 `scan_interval_ms` > 场景 `environment.scan_interval_ms`；显式周期若不在场景的非空 `supported_scan_intervals` 列表中，则入口明确报错并非零退出（不静默执行或重解释结果）。
- **硬安全上限**（`ExecutionLimits`）：`hard_max_scans = 1000`、`hard_max_duration_ms = 60000`、`wall_clock_timeout_s = 5.0`（>0 且 ≤5.0）、`max_source_bytes = 256 KiB`、`max_trace_bytes = 8 MiB`。超出扫描/时长上限的用例被标记为 `UNSUPPORTED`；源码超限直接抛出 `SandboxViolationError`。
- **场景文件解析上限**：单个 YAML 文本 ≤1 MiB、别名事件 ≤100（防止别名膨胀）；场景目录内被读取的 `scenario.yaml`、`tests.yaml`、`reference.st`、`manifest.yaml` 与缺陷样本必须解析到场景目录内，符号链接越界直接拒绝。
- **缺失 trace 行不是通过**：若断言引用的 `scan` 在 trace 中找不到对应行，该用例记为 `ERROR` 并生成 `AssertionFailure`（`variable="*"`, `var_type="TRACE"`），绝不静默跳过。

---

## 5. 浮点容差与比较规则

- 期望变量与 trace 输出值按 IEC 类型**严格比较**：
  - `BOOL`：两侧必须都是 `bool`（`True` 与 `1` 不相等，类型不同直接失败）。
  - 整数类型：两侧必须都是 `int` 且不能是 `bool`（`bool` 被拒绝）。
  - `REAL` / `LREAL`：两侧必须是数值；若任一侧为 `NaN` / `Inf`，该用例判定 `ERROR`（非普通失败）；否则判定通过条件为
    `abs(a - b) <= max(abs_tol, rel_tol * max(|a|, |b|))`，默认 `abs_tol = 1e-4`、`rel_tol = 1e-4`。
  - `TIME`：接受整数毫秒、浮点毫秒或 IEC 字面量（`T#50ms`、`TIME#1s500ms`、`T#2m`、`t#1.5s`、`T#1h30m` 等，支持下划线分隔符），统一换算为整数毫秒后按 `abs_tol` 比较（默认容差 `1e-4`），例如 `T#50ms` 与 `50` 相等。
  - `STRING` / `WSTRING`：精确字符串相等。
- **容差解析优先级**：
  1. `step.tolerance`：若为标量浮点数，作用于该步骤全部期望变量；若为字典，取 `step.tolerance[variable]`（字典中没有该变量时继续向下回退）；
  2. `outputs[variable].tolerance`；
  3. 默认值 `1e-4`。
- 该容差同时写入 `AssertionFailure.tolerance` 便于复现。非 `expect` 步骤的 `set` 不触发任何断言；一个用例若完全没有带 `expect` 的步骤，判定为 `INCONCLUSIVE`。

---

## 6. 五态判定（验收语义速查）

| 层级 | 取值 |
|---|---|
| 用例 `Verdict` | `PASS` / `FAIL` / `ERROR` / `UNSUPPORTED` / `INCONCLUSIVE` |
| 场景 `AcceptanceOutcome` | `ACCEPTED` / `REJECTED` / `ERROR` / `UNSUPPORTED` / `INCONCLUSIVE` |

场景聚合优先级：编译失败 → `REJECTED`（编译通过 ≠ 功能正确）；无测试用例 → `INCONCLUSIVE`；存在 `UNSUPPORTED` → `UNSUPPORTED`；存在 `FAIL` → `REJECTED`；存在 `ERROR` → `ERROR`；存在 `INCONCLUSIVE` → `INCONCLUSIVE`；全部 `PASS` → `ACCEPTED`。

---

## 7. 完整最小示例

`scenarios/lamp_latch/scenario.yaml`：

```yaml
schema_version: "1.0"
id: lamp_latch
name: 灯锁存控制
name_en: Lamp Latch Control
description: Start 置位并锁存 Motor，Stop 立即复位。
category: motor_control
difficulty: beginner
environment:
  simulation_only: true
  scan_interval_ms: 10
  duration_ms: 1000
  max_scans: 100
  dialect: iec61131-3-ed2
inputs:
  Start:
    type: BOOL
    initial: false
    description: 启动按钮
  Stop:
    type: BOOL
    initial: false
    description: 停止按钮
outputs:
  Motor:
    type: BOOL
    initial: false
    description: 输出指示
requirements:
  - id: R001
    description: Motor 在 Start 置位后锁存，直到 Stop 复位。
```

`scenarios/lamp_latch/tests.yaml`：

```yaml
schema_version: "1.0"
scenario_id: lamp_latch
test_cases:
  - id: tc01_latch
    name: 置位锁存与停止复位
    name_en: Latch on start and reset on stop
    category: normal
    requirement_ids: [R001]
    steps:
      - scan: 0
        set: { Start: false, Stop: false }
        expect: { Motor: false }
      - scan: 1
        set: { Start: true, Stop: false }
        expect: { Motor: true }
      - scan: 2
        set: { Start: false, Stop: false }
        expect: { Motor: true }
      - scan: 3
        set: { Start: false, Stop: true }
        expect: { Motor: false }
```

`scenarios/lamp_latch/defective_examples/manifest.yaml`：

```yaml
schema_version: "1.0"
defects:
  - id: ignores_stop
    file: ignores_stop.st
    name: 忽略停止按钮
    name_en: Ignores stop button
    category: valid_non_equivalent
    defect_type: reset_logic
    target_requirement_ids: [R001]
  - id: refactor_equivalent
    file: refactor_equivalent.st
    name: 等价重命名
    name_en: Equivalent refactor
    category: equivalent_mutant
    defect_type: equivalent
```

带浮点容差的步骤示例：

```yaml
      - scan: 5
        set: { Enable: false }
        expect: { Level: 0.5 }
        tolerance: { Level: 0.01 }
```

该步骤对 `Level` 使用绝对容差 `0.01`；其他变量回退到输出声明或默认 `1e-4`。

---

## 8. 校验与加载入口

```python
from pathlib import Path
from plc_fat_gym.scenarios import ScenarioLoader, ScenarioValidator

ScenarioValidator.export_json_schemas(Path("schemas"))   # 导出三份 JSON Schema
loader = ScenarioLoader("scenarios")
summaries = loader.list_scenarios()
bundle = loader.load_scenario("lamp_latch")
print(bundle.scenario_sha256, len(bundle.tests.test_cases))
```

`scenario_sha256` 是对 `scenario.yaml`、`tests.yaml`、可选 `reference.st`、可选 `manifest.yaml` 以及按缺陷 ID 排序的全部缺陷源码的规范化 UTF-8 字节流（换行统一为 `\n`）计算的 SHA-256 摘要，用于报告中的场景版本绑定与回归比对。
