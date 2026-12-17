# PLC-FAT-Gym 竞品与生态技术调研

> **文档编号**: DOC-RESEARCH-001  
> **状态**: 调研快照（2026-12-16）；实现落地与实测以 docs/backend-adapter.md、docs/architecture.md 为准
> **调研日期**: 2026-12-16
> **调研与撰写**: PLC-FAT-Gym 项目团队
> **适用范围**: PLC-FAT-Gym 项目立项依据、许可证兼容性决策、差异化定位与 V0.1 后端选型

---

## 1. 调研时间、方法与证据说明

### 1.1 调研执行记录

| 项目 | 内容 |
|---|---|
| 调研执行日期 | 2026-12-16（本机日期） |
| 元数据来源 | GitHub REST API v3：`GET /repos/{owner}/{repo}`、`GET /repos/{owner}/{repo}/git/trees/{branch}?recursive=1`、`GET /repos/{owner}/{repo}/issues/{number}`、`GET /search/repositories` |
| 原文来源 | `raw.githubusercontent.com/{owner}/{repo}/{branch}/...` 读取 README、LICENSE、Cargo.toml、spec 文档与关键源码 |
| 官方文档来源 | `ironplc.com`、`py.sdk.modelcontextprotocol.io`、`botrail.github.io`、`s-celles.github.io/iec61131-conformance` |
| 源码级核对 | 对 `thiagoralves/OpenPLC_v3` 执行 `git clone --depth 1` 后本地检索 `webserver/scripts/compile_program.sh`、`webserver/core/main.cpp`、`modbus.cpp`、`interactive_server.cpp`、`ladder.h` |
| PyPI 元数据 | `https://pypi.org/pypi/botrail/json` |
| 证据时点 | 仓库 star 数、fork 数、`pushed_at`、commit 均为 2026-12-16 抓取时快照；这些值会随时间变化 |

### 1.2 证据标记约定

本报告对关键结论使用以下标记：

- **[Observed]**：直接读取仓库元数据、源码、官方文档页面得到的事实，给出文件路径或 URL。
- **[Inferred]**：由已观察事实推导出的工程判断，不声称已实测。
- **[Assumed]**：调研时未验证的实现假设，必须附带验证动作；V0.1 的已落地能力与实测结果见 docs/backend-adapter.md，未落地项见各文档的已知限制。

### 1.3 未获取或受限信息（如实记录）

| 对象 | 实际检索状态 | 处理方式 |
|---|---|---|
| `mkabir13/IEC61131-3_ST_SCL_Mutation_Generator` | 仓库存在且可读取 README；GitHub API `license` 为 `null`；`raw .../LICENSE` 返回 404；README 自己写明 “Add a `LICENSE` before publishing”；语言被 GitHub 标记为 `Smalltalk`（疑为误识别） | 只作为概念对照；**不复制其代码**，不存在可依赖的开源许可 |
| `botrail` | GitHub 仓库存在（46 stars），仓库 `license.spdx_id = NOASSERTION`；官方 `docs/license.md` 明确为 source-available（PolyForm Small Business 1.0.0 / PolyForm Noncommercial 1.0.0 双选 + 商业许可），自 0.6.0 起**不是 OSI 开源软件**；PyPI 当前版本 0.15.0 | 仅作产品/API 设计参照；不引用其代码与文档正文 |
| `salman` | 仓库可访问；README 明确 **v0.1.0, Pre-alpha**，创建于 2026-08-18，抓取时 0 stars/0 forks | 按早期项目评估；其文档声明了很多不在范围内的能力（无 UI、无 AI 层） |
| `SemaPLC` | 仓库可访问；最新提交 `fea1b87`（2026-10-20）；README 链接的 arXiv 编号 2608.18565 属于 2026-08 预印本；论文全文未逐页审阅 | 以仓库 README、`sema-plc-tools/README.md`、`THIRD_PARTY_NOTICES.md` 为准 |
| `ironplc` 的 MCP `run` 运行时字段 | 官方文档完整给出输入/返回；调研时未实机执行 `ironplcmcp` 验证返回 JSON 字段类型细节 | V0.1 已按真实工具链联调：MCP 字段与适配实现见 docs/backend-adapter.md 的 Observed 实测记录 |
| 各付费/云产品（PLCSIM Advanced、CODESYS 等） | 本轮未做许可证或接口抓取，仅作为 V0.3/V0.4 预留概念 | 不写成事实性实现细节；架构层只定义扩展占位 |

---

## 2. 逐项目调研结论

### 2.1 IronPLC — `ironplc/ironplc`

#### 2.1.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/ironplc/ironplc> |
| 官网/MCP 文档 | <https://www.ironplc.com/reference/mcp/tools.html> |
| 许可证 | **MIT**（根 `LICENSE` 为 “MIT License / Copyright (c) 2022 Garret Fick”；`compiler/Cargo.toml` 中 `license = "MIT"`） |
| star / fork | 143 / 22（2026-12-16 抓取） |
| 语言 | Rust |
| 创建 / 最近 push | 2022-08-21 / 2026-12-17（API 时间） |
| 抓取时 main 提交 | `e74152d` — “Move TwinCAT Structured Text reconstruction into its own module (#2901)” |
| 仓库规模概况 | recursive tree 共 3004 个条目（含文档目录）；Rust workspace 成员 24 个（`compiler/Cargo.toml`） |

#### 2.1.2 产品与 Rust 组件 [Observed]

README（`README.md`）描述 IronPLC 是 “An open-source toolchain and runtime for IEC 61131-3, written in safe Rust”，包含以下几类能力：

- 编译器：`ironplcc`（`compiler/ironplc-cli/Cargo.toml` 的 `[[bin]] name = "ironplcc"`）；
- 虚拟机运行时：`ironplcvm`，以及 DAP 调试服务器二进制 `ironplcvmd`（`compiler/vm-cli/Cargo.toml` 同时声明两个 `[[bin]]`：`ironplcvm` → `src/main.rs`，`ironplcvmd` → `src/dap_main.rs`）；
- MCP 服务器：`ironplcmcp`（`compiler/mcp/Cargo.toml`：package `ironplc-mcp`，`[[bin]] name = "ironplcmcp"`）；
- 变量值级访问库：`ironplc-vm-variables`（`compiler/vm-variables/Cargo.toml`，crate name `ironplc-vm-variables`）；
- VS Code 扩展、浏览器 playground（WASM）；
- 支持多种源格式：Structured Text（`.st`、`.iec`）、PLCopen XML（`.xml`）、TwinCAT（`.TcPOU`、`.TcGVL`、`.TcDUT`）；
- 工作区 lint 设置：`unsafe_code = "deny"`、`deprecated = "deny"`、`warnings = "deny"`；**全程 safe Rust**（README）。

许可证与代码复用约束：
- MIT 与 PLC-FAT-Gym 计划中的 MIT 核心完全兼容；可采用“依赖固定版本 + 外部二进制/外部工具 + 保留版权声明”的方式引用。
- 本项目 MIT 代码可以依赖/编译 IronPLC 的 MIT crate；但仍建议对候选 ST 的程序编译运行**通过受控 adapter 边界**隔离，以保留将来替换为 OpenPLC 等运行时的能力。

#### 2.1.3 IEC 61131-3 方言/版本支持 [Observed]

官方语言参考页 `https://www.ironplc.com/reference/language/edition-support.html`：

- 默认支持 **Edition 2 (2003)** 特性，不需要额外 flag；
- **Edition 3 (2013)** 特性需要 `--dialect iec61131-3-ed3`（CLI）或 `ironplc.dialect: iec61131-3-ed3`（VS Code）；
- Edition 3 特性列表（文档表格）：`LTIME`、`LDATE`、`LTIME_OF_DAY`、`LDATE_AND_TIME`、`REF_TO`、`REF()`、`^`、`NULL`、部分访问 `.%Xn/.%Bn/.%Wn/.%Dn/.%Ln`、`EXTENDS`、`IMPLEMENTS`、`ABSTRACT`、`INTERFACE`、`METHOD`、`THIS`/`SUPER`、显式枚举值；
- MCP 工具 `list_options` 用于枚举构建版本支持的方言与 feature flag；工具页举例 dialect id：`iec61131-3-ed2`、`iec61131-3-ed3`、`rusty`，并举例布尔 feature flag `allow_c_style_comments`；
- 官方文档没有宣称已通过完整 IEC 61131-3 认证；本项目也不应把“能编译/能跑”包装成标准符合性结论。

#### 2.1.4 `ironplcmcp` 工具参数逐项核查 [Observed]

来源：`https://www.ironplc.com/reference/mcp/tools.html` 与 `https://www.ironplc.com/reference/mcp/overview.html`、`docs/reference/mcp/tools.rst`。

传输与状态模型：
- `ironplcmcp` 通过 **stdio JSON-RPC** 通信（MCP 客户端启动子进程，写 stdin/读 stdout，日志走 stderr；不监听网络端口）；
- 默认无跨请求项目状态，但 `compile` 会把编译产物放入进程内 LRU 缓存并返回 `container_id`，执行工具通过 `container_id` 引用；`container_drop` 主动释放（LRU 压力也会自动驱逐）。

所有源文件输入型工具共享两个字段：`sources`（数组，必填；每项 `name` 为逻辑文件名，非空、≤256 字节 printable ASCII、数组内唯一；`content` 为完整源代码；可选 `project` 字段，用于库前缀/多项目归属）与 `options`（对象，必填；包含 `dialect` 如 `iec61131-3-ed2` / `iec61131-3-ed3` / `rusty`，可含 feature-flag 覆盖）。诊断统一为对象数组，字段：`code`、`message`、`file`、`start`、`end`、`severity`。

工具分组与参数：

| 组 | 工具 | 关键输入 | 关键输出 / 行为 |
|---|---|---|---|
| 分析 | `list_options` | 无 | 返回支持的 dialect 与 feature flag 及默认值 |
| 分析 | `explain_diagnostic` | `code`（必填，大小写不敏感，去空白） | `found`、`code`、`title`、`description`、可选 `suggested_fix` |
| 分析 | `parse` | `sources`、`options` | `ok`、顶层声明结构数组、`diagnostics`；仅语法检查 |
| 分析 | `check` | `sources`、`options` | `ok`、`diagnostics`；完成语义分析的主校验入口；官方要求改完代码先 `check` 再 `compile` |
| 分析 | `symbols` | `sources`、`options`、可选 `pou`（大小写不敏感） | 程序/功能/功能块/变量/用户自定义类型；响应上限 256 KiB，超过返回空结果并 `truncated: true` |
| 上下文 | `project_manifest` | `sources`、`options` | 文件、程序/函数/FB 名、按种类分组的 UDT 摘要 |
| 上下文 | `project_io` | `sources`、`options` | `ok`、`inputs`、`outputs`、`diagnostics`；每项含 `name`、`type`、`address`；`inputs` 含 program `VAR_INPUT`/`VAR_IN_OUT`/`VAR_EXTERNAL`、无地址 global、`%I` 地址变量；`outputs` 含 `VAR_OUTPUT`/`VAR_IN_OUT`、无地址 global、`%Q` 地址变量；`%M` 地址两者都不进；`CONSTANT`/编译器视为常量/`__SYSTEM_UP_TIME` 等永不进 `inputs` |
| 执行 | `compile` | `sources`、`options`、可选 `include_bytes`（默认 false） | `ok`、`container_id`（缓存句柄）、可选 `container_base64`、`tasks`、`programs`、`diagnostics`；`tasks` 中 freewheeling 任务标 `kind: "freewheeling"` |
| 执行 | `run` | **`container_id`（必填）**、**`duration_ms`（必填）**、`freewheeling_interval_ms`（可选，容器含无 INTERVAL 的任务时必填）、`variables`（可选，全限定变量名数组）、`trace_outputs`（可选布尔，默认 false）、`limits`（可选对象，只能收紧服务器限制，不能放宽） | `ok`、`trace`（时间有序数组）、`truncated`、`terminated_reason`、`summary`（final values、completed cycles per task、`interval_ms`）、`diagnostics` |
| 执行 | `container_drop` | `container_id`（必填） | `ok`、`removed`（条目存在且被驱逐时为 true）、`diagnostics` |

`run` 的返回与语义补充（官方工具页）：
- 模拟时间由 `duration_ms` 指定，扫描周期数由每个 task 的 cycle time 推出；
- 对没有声明 `INTERVAL` 的 freewheeling 任务，`run` **不会**擅自选择周期，必须由调用者给 `freewheeling_interval_ms`，否则 `ok: false` 并给诊断；返回的 `summary.interval_ms` 告知实际使用周期；
- trace 中值的 JSON 形态：`BOOL` → boolean；≤32 位整数/BYTE/WORD/DWORD → number；`LINT/ULINT/LWORD` → 十进制字符串；`REAL/LREAL` → number 或 `"NaN"/"Infinity"/"-Infinity"`；`STRING/WSTRING` → string；时长/日期/时间 → IEC 字面量字符串；枚举 → 类型名+枚举值字符串；**结构体、数组、功能块实例、引用 → `null`**。

#### 2.1.5 `ironplcvm run --scans --dump-vars` 行为 [Observed]

来源：`https://www.ironplc.com/reference/runtime/ironplcvm.html`、`specs/design/vm-cli.md`、`docs/reference/runtime/overview.rst`。

- `ironplcvm [OPTIONS] COMMAND`；全局选项 `-v/--verbose`（可重复）、`-l/--log-file FILE`；
- `ironplcvm run [OPTIONS] FILE`：加载并执行 `ironplcc` 产生的 `.iplc` 字节码容器；
- `--scans N`：恰好执行 N 个 scheduling rounds 后停止（`REQ-VC-vm-cli-003`）；不给时持续运行直到 `SIGINT/Ctrl+C`（`REQ-VC-vm-cli-011`）；每轮之间按 `next_due` 休眠避免忙等（`REQ-VC-vm-cli-012`）；
- `--dump-vars FILE`：执行停止后把所有变量值写入文件（正常关机与运行时错误后都 dump）；每行 `NAME: VALUE`，名字来自容器 debug section；无名变量写 `var[N]`；各类型按 IEC 字面量渲染（时长以毫秒精确表示 `T#1500ms`）；无法读取的字符串写 `<unavailable>` 或 `<invalid>`；**结构体、数组、功能块实例只显示 `<TYPE>` 名称占位**（当前未记录足够布局信息读回内容）；
- 运行模型：每轮扫描读取单调时钟，收集 interval 到期的 tasks，按优先级排序后在单线程协作执行；若任务超时则跳过错过的周期并前移下一次到期时间，记录 overrun；watchdog 超时则 VM 故障停止；
- **CLI 与 MCP 的 run 都没有“外部逐扫描周期输入刺激”的显式参数**：没有 `--inputs`、`--stimulus`、`--set-var-per-scan` 之类参数；`run` 唯一可外部干预的是静态程序输入/环境与模拟时长/周期。`--dump-vars` 是运行结束后的全量快照，不是逐扫描周期外部驱动接口。

#### 2.1.6 核心事实：公开 `run` 接口缺少逐扫描周期外部输入刺激参数

**结论 [Observed + Inferred]**：

1. 公开 MCP `run` 只接受 `container_id`、`duration_ms`、`freewheeling_interval_ms`、`variables`、`trace_outputs`、`limits`，返回变量轨迹与 summary；**没有逐扫描周期的外部输入设置/注入参数**（例如按 scan index 给出一组输入赋值）。
2. 公开 `ironplcvm run` 只有 `--scans`、`--dump-vars`，也没有逐周期外部输入注入参数；它在程序启动前无法由命令行逐周期改变 `VAR_INPUT`。
3. `project_io` 声明了“caller 可以驱动的 inputs”和“可观察 outputs”，并建议在规划执行前调用它选择 stimuli；但对应“run stimuli”的公开调用面在文档里并未实现。IronPLC 设计文档 `specs/design/vm-variable-access.md`（status: **implemented**，日期 2026-12-04）在 “Not in scope” 中明确把 **“Designing the surfaces themselves: MCP `run` stimuli and traces, FMI, the debugger’s `setVariable` and forcing, the command line”** 列为尚未构建的调用面，而底层值级访问 API 本身已经实现并被 conformance suite 的 harness 使用。

这意味着：**如果 PLC-FAT-Gym 仅通过 `ironplcmcp.run` / `ironplcvm run` 作为黑色进程调用，只能做“预置输入/无动态反馈”的测试，无法实现真正的逐周期外部刺激。** 要达成逐扫描周期输入控制，必须采用下面两条补充路径之一，或组合使用。

#### 2.1.7 补充路径 A：多源文件 IEC 61131-3 确定性激励测试台（Stimulus Testbench Harness）

设计思路（**Assumed / 需实测**）：利用 IronPLC `sources` 支持多文件（多个 POU 源文件作为一次编译单元）的事实，把“候选控制逻辑”与“确定性激励器”放在同一次编译中，由激励器在扫描周期内生成输入值，再由 `run` 采集变量轨迹。关键是**不能篡改候选程序的语义**。

已核实的关键约束 [Observed]：
- IronPLC 目前**每个容器只能运行一个 `PROGRAM` 实例**。GitHub issue **#1613** “Support more than one PROGRAM in a compiled container” 仍为 **open**（创建于 2026-09-03），其正文明确：编译器与 VM 每个容器运行恰好一个 `PROGRAM`；“A configuration that declares more than one `PROGRAM`, or a `RESOURCE` that instantiates more than one program (including two instances of the same program type), is rejected at code generation with P9999 (not implemented).” 设计文档 `vm-variable-access.md` 亦注明：作用域排除 “a configuration runs one program instance today (issue 1613)”。
- 因此，“另写一个 `PROGRAM Harness` 与 `PROGRAM Candidate` 在同一 `CONFIGURATION` 里并行跑”的方案**当前不可行**，会被 codegen 以 P9999 拒绝。
- IronPLC 的 `VAR_INPUT`、`VAR_OUTPUT`、`VAR_EXTERNAL`、`VAR_GLOBAL` 及 `FUNCTION_BLOCK` 均在语言参考中有文档；`project_io` 明确把 program `VAR_INPUT`、`VAR_IN_OUT`、`VAR_EXTERNAL`、无地址 global、`%I` 变量归为 inputs。

**可行的多源测试台形态（受约束方案）**：
- **契约化封装**：要求/约定候选逻辑以 **`FUNCTION_BLOCK`（或支持被调用的 POU）** 形式提交：`FUNCTION_BLOCK Candidate` 声明 `VAR_INPUT`（按钮、传感器等）和 `VAR_OUTPUT`（电机、阀等），无自身 `CONFIGURATION`。测试台是另一个源文件中的**唯一 `PROGRAM Harness`**，它在每个扫描周期用确定性的周期计数/时间表计算输入，然后调用 `Candidate(...)` 实例，并把候选输出映射到 harness 的 observables 或直接用变量轨迹读取。`Candidate` 源文件原样编译、不改一行，属于“多源文件编译 + 外部驱动调用者”。
- **对候选 `PROGRAM` 的兼容问题**：如果候选是独立 `PROGRAM`（带 `VAR_INPUT`/`VAR_OUTPUT`，甚至自带 `CONFIGURATION`），在单 PROGRAM 限制下不能直接塞进 harness 旁边再实例化一份。可选做法是：(a) 由场景契约要求候选按 `FUNCTION_BLOCK` 提交（推荐，最干净）；(b) 在受控转换器里把 `PROGRAM` 机械改写为 `FUNCTION_BLOCK`（仅当不含程序级特殊语义时；该改写不是“语义零风险”，必须被标记为 adapter 转换并保留原始/转换后双哈希，失败时判 `UNSUPPORTED` 或 `INCONCLUSIVE`）；(c) 不转换，改用路径 B 的 VM 变量 API 直接驱动候选 `PROGRAM` 的 `VAR_INPUT`。
- **激励器如何确定性产生激励**：在 `Harness` 内维护扫描计数器（`scan := scan + 1`）或利用系统时间/定时器逻辑，按场景时间表赋值（例如 scan 0 无变化、scan 10 置 `start := TRUE`、scan 50 复位）；所有赋值均为 IEC ST 的纯确定性语义，不依赖真实墙钟、随机数或调度抖动。输出观察面必须是 `run` 的 `variables` 列表或 `trace_outputs`（它们拿到的只是输出）；**如果要闭环反馈（例如"当输出为真后再改变输入"），可在 harness 内读取候选 FB 实例的 `VAR_OUTPUT` 决定下一步**，但场景的断言/响应延迟仍在外部 Trace 上判定；注意这会把“测试平台控制逻辑”与“候选输出反馈”耦合进 harness，降低场景纯黑盒性。
- **运行与观测**：`compile` 时 sources 传 `[candidate.st, testbench.st]`，dialect/options 固定；`run` 传 `container_id`、`duration_ms`（或用任务 `INTERVAL := T#…` 锁周期；若用 freewheeling 就必须给 `freewheeling_interval_ms`）、`variables: ["Harness....", ...]` 或 `trace_outputs: true`；返回的 `trace` 即按时间排序的证据，但**必须由 adapter 归一化到每扫描周期记录**（MCP 的 trace 是“time-ordered trace”，不是本项目定义的每周期 JSONL schema）。
- **函数块/结构体可见性限制**：官方 `run` 文档说 structure、array、function block instance、reference 的值在 trace 中为 `null`；因此 harness 应把每个被测输入/输出**提升为标量/字符串/枚举等可渲染变量**（例如 harness 里的顶层变量或 FB 实例的标量输出）再追踪，不能指望 `run` 直接渲染结构/FB 内部。`symbols`/`project_io` 可以帮助在编译前检查变量类型。
- **多文件 vs 单 PROGRAM 限制**是路径 A 的核心局限：多源文件允许把 POU 拆文件，但不允许多个 `PROGRAM` 实例；多任务/多程序、并发/抢占也不支持（runtime 文档明确单线程协作执行）。此外当前 IronPLC 的运行模式是单配置单 program 实例，不能做多 program 交叉验收。
- **确定性边界**：IronPLC 的模拟时间由 VM/CLI 控制，本身比真实墙钟稳定；但通过 MCP `run` 只能拿到最终时间轴 trace，若要“每个扫描周期严格等间隔记录”必须依赖 adapter 依据任务 interval 和 trace 事件重建，若 backend 无法给出稳定的 per-scan 观测则场景应返回 `UNSUPPORTED` 或 `INCONCLUSIVE`，不得把重建结果伪装成逐扫描原始证据。

**路径 A 的局限性小结**：

| 维度 | 结论 |
|---|---|
| 候选语义修改 | 推荐要求候选按 `FUNCTION_BLOCK` 提交，候选源码零修改；若为 `PROGRAM` 则需机械改写/包装，存在语义风险，应视为受控转换 |
| 逐周期外部注入 | 仅能在“编译期写入的 ST 激励器”内闭环；**不是**外部运行时按扫描注入；时间表固定、不能由场景 runner 中途逐扫描校准 |
| 反馈适应 | 只能在 ST harness 内读候选 FB 输出做响应；外部断言只能事后 trace 评估（无法中途停止/改变激励，除非 harness 本身实现） |
| 多 PROGRAM | **不支持**（issue #1613 仍 open；多 PROGRAM 报 P9999） |
| 可见类型 | trace 不能直接渲染 struct/array/FB instance/reference（返回 null）；需显式提升标量 |
| 观测格式 | MCP `run` 的 trace 是时间有序数组，非本项目逐扫描 JSONL；需要 adapter 归一化并验证 |
| 复用/许可证 | IronPLC MIT；无 GPL 污染；可直接调用 MCP 或 CLI |

#### 2.1.8 补充路径 B：通过 IronPLC 底层 VM（Rust）实现逐周期输入控制

已核实 [Observed]（`specs/design/vm-variable-access.md`，status: implemented，2026-12-04）：
- IronPLC 新增了 `ironplc-vm-variables` crate（`compiler/vm-variables`），提供值级 API：
  - `Variables::new(&Container) -> Result<Variables, AccessError>`；
  - `Variables::find(&self, name: &str) -> Result<Variable, AccessError>`；
  - `Variables::iter()`；
  - `Variable::name()`、`type_name()`、`value_type()`、`is_writable()`、`read_only_reason()`、`section()`（`VarSection` 枚举含 `Var, Temp, Input, Output, InOut, External, Global`）；
  - `Variable::read(&self, vm: &impl VariableView) -> Result<Value, AccessError>`；
  - `Variable::write(&self, vm: &mut VmRunning<'_>, value: &Value) -> Result<(), AccessError>`；
  - `enum Value { Bool, Int, Bits, Real, Duration, Date, TimeOfDay, DateAndTime, String, Enumerated }`（`#[non_exhaustive]`，其中 Duration 为有符号纳秒等）。
- 文档明确该 API 的第一个调用者就是 IEC 61131-3 conformance suite 的 harness：“Its harness sets IronPLC’s inputs before each scan and reads the outputs after.” 
- 作用域限制：不支持结构体、数组、功能块实例、引用；不适用于 functions/function blocks 的变量及按 program instance 限定的名字（因为当前单 program 实例 issue #1613）；`STRING/WSTRING`、日期时间类型、枚举可读写（在 API 实现后）；写操作不得改变编译程序视为固定的变量。
- 调度层：`ironplcvm` 的 runtime 以 `run_round` 驱动 scheduling round；`specs/design/vm-run-task.md`（status: **proposed**，2026-12-12）提出由宿主指定 uptime、单 task 单 scan 的 `run_task` API，并明确目标调用者包括 “OIP controller modules, FMI co-simulation (planned), the MCP `run` tool, the debugger, the playground, `ironplcvm run`, the VS Code runner and the IEC conformance suite”——**该文档状态为 proposed，不应假定已稳定上线**；但 `compiler/vm/src/vm/run_task.rs` 文件已存在，需实测其可用性。

**工程含义**：
- 如果 PLC-FAT-Gym 愿意引入一个 **Rust sidecar/bridge**（或由 native extension 封装），可以固定 IronPLC 某个 commit（MIT），使用 `ironplc-vm` + `ironplc-vm-variables`（+ `container`）加载候选程序生成的 `.iplc`，在每个扫描周期开始前通过 `Variable::write` 写入 `VAR_INPUT`/`%I`/可写全局，在执行后通过 `Variable::read` 读 `VAR_OUTPUT`/`%Q`/可观测全局，从而做到**真正的外部逐扫描周期输入注入**且不改候选源码。
- 对独立候选 `PROGRAM` 的 `VAR_INPUT`，这正是 conformance harness 已经采用的方式；但是否支持 `%I` 地址写入（文档说“A variable located in `%I` has to go to the input image: written to the variable itself, it would be overwritten at the next input snapshot. The handle hides ...” — 见 spec §1.4）需按该 API 的 `Variable::write` 实现细节确认；如果写 `%I` 变量地址要走 input image 特殊路径，适配器必须在联调中验证。
- 局限：需要 Rust 工具链与按 IronPLC 版本重新编译（版本 pin + 回归）；Value 类型范围受限（不支持结构/数组/FB 实例/引用）；单 program 实例（issue #1613）；当前 MCP stimuli 面未开放；IronPLC 的 API 日期新且可能变动（specs 2026-12）；跨平台构建与分发包体积需要额外工程处理。
- 结论：**V0.1 若只允许 Python + MCP 进程边界，则应把“多源 ST 激励测试台（FUNCTION_BLOCK 契约）”作为主路径，并诚实通过 capability 协商标注逐周期外部注入的缺失；若后续增加 Rust sidecar，可再评估 `ironplc-vm-variables` 作为完整逐周期注入后端，但这应作为单独能力与测试门槛，而不是虚报为 MCP `run` 已经支持。** V0.1 实际选择编译型 IEC 61131-3 激励测试台，`supports_interactive_step_ipc=false`（见 docs/backend-adapter.md）。

#### 2.1.9 可复用方式 / 许可证隔离

- MIT：可把 IronPLC 作为 V0.1 运行时的首选虚拟软件 PLC（真实软件 PLC、确定性 VM、Rust、离线、不依赖真实硬件）。
- 通过外部进程（`ironplcc`、`ironplcvm`、`ironplcmcp`）调用最稳定；若编译 Rust bridge，则注意 pin commit、Cargo.lock、MIT NOTICE/版权、跨平台构建。
- 不得把“编译通过”当“验收通过”；必须由本项目 `verification` 层重新判定。

---

### 2.2 OpenPLC（`thiagoralves/OpenPLC_v3`、`Autonomy-Logic/openplc-runtime` 与 `matiec`）

#### 2.2.1 基本事实 [Observed]

| 项目 | 仓库 | 许可证 | star / fork | 语言 | 时间 | 备注 |
|---|---|---|---|---|---|---|
| OpenPLC_v3 | <https://github.com/thiagoralves/OpenPLC_v3> | **GPL-3.0** | 1587 / 621 | C++ | created 2018-06-14 / pushed 2026-04-04 / **archived: true** | README 首行：“⚠️ This project has reached End of Life and is no longer maintained. It has been replaced by OpenPLC Runtime v4” |
| OpenPLC Runtime v4 | <https://github.com/Autonomy-Logic/openplc-runtime> | **GPL-3.0**（README：**dual-licensed GPLv3 + 商业许可**） | 497 / 118 | Python | created 2025-08-08 / pushed 2026-12-17 | 无头 PLC 运行时；REST API / WebSocket 调试 |
| matiec | <https://github.com/beremiz/matiec> | **GPL-3.0** | 121 stars（未记录 forks） | C++ | pushed 2026-11-22 | Beremiz IEC 61131-3 → C 编译器；OpenPLC_v3 通过 `webserver/utils/...` 内嵌/调用 `iec2c` |

> 注：OpenPLC_v3 仓库 API 的 `license.spdx_id = GPL-3.0`（单许可证），其 README 与各源文件版权头均为 GPL v3 “or later” 声明；本报告按 GPL-3.0 对待。

#### 2.2.2 OpenPLC v3 编译链路、周期调度与 I/O 注入机制 [Observed]

- 架构：OpenPLC v3 包含 Python Web 服务器（`webserver/webserver.py`）与 C/C++ 运行时 core；`webserver/scripts/compile_program.sh` 的流程为：
  - 执行 `./iec2c -f -l -p -r -R -a ./st_files/"$1"` 将 ST 编译为 C（`POUS.c`、`POUS.h`、`LOCATED_VARIABLES.h`、`VARIABLES.csv`、`Config0.c`、`Config0.h`、`Res0.c`）；
  - 拷贝 `oplc_snap7.*` 等到 core；`mv ... ./core/`；
  - 通过 gcc/g++ 生成对象文件与 `glue_generator` 生成 `glueVars`（变量/IO 胶水）并链接成运行时（源码脚本显示 `gcc`/`g++`、`-lpthread` 等）；支持 win/linux/docker/rpi 等平台。
- 运行时主循环（`webserver/core/main.cpp`，行号来自本地 clone）：
  - `while(run_openplc)` 内每轮调用 `glueVars()` 绑定变量指针；
  - `updateBuffersIn()` → 对 `bufferLock` 加互斥锁 → `updateBuffersIn_MB()`（从 Modbus 从站设备读取输入）→ `handleSpecialFunctions()` → `config_run__(__tick++)`（执行 PLC 程序逻辑）→ `updateBuffersOut_MB()`（写输出到 Modbus 从站设备）→ 解锁 → `updateBuffersOut()`（写输出映像）→ `updateTime()`；
  - `sleep_until(&timer_start, common_ticktime__)` 固定周期睡眠，统计 cycle time / sleep latency / average；源码有 `#define OPLC_CYCLE 50000000`（50 ms 量级）；实际周期由 `common_ticktime__` 决定，需联调验证；
- I/O 映像与注入：
  - `webserver/core/ladder.h` 声明全局指针数组 `bool_input[BUFFER_SIZE][8]`、`bool_output`、`byte_input/output`、`int_input/output`、`dint_input/output`、`lint_input/output`、`int_memory` 等以及 `pthread_mutex_t bufferLock`；
  - `webserver/core/modbus.cpp` 的 `mapUnusedIO()` 在 `bufferLock` 保护下，把未被程序占用的 I/O 槽位指向 Modbus 数组：`bool_input` → `mb_discrete_input`、`bool_output` → `mb_coils`、`int_input` → `mb_input_regs`、`int_output` → `mb_holding_regs`，`int_memory` 区间也映射到 `mb_holding_regs`；Modbus 服务线程由 `interactive_server.cpp` 启动（`startServer(modbus_port, MODBUS_PROTOCOL)`，默认端口 502）；源码中有 Modbus/TCP 功能码及调试类功能码（`MB_FC_DEBUG_SET 0x42` 等）；
  - 交互服务器 `interactive_server.cpp` 绑定 `127.0.0.1`（`inet_addr("127.0.0.1")`、`listen(..., 5)`），注释明确仅响应 localhost，供 Python webserver GUI 通信；
  - **在本地 clone 中检索 `webserver` 目录未发现 `shm_open`/`shmget`/`shared_memory`/`mmap(` 命中**；因此“共享内存”在该版本更准确地说是**同进程全局 I/O 缓冲指针 + `bufferLock` 互斥锁**，由 PLC 核心与 Modbus 线程/交互线程共享；不存在通过 POSIX 共享内存做外部 I/O 注入的公开接口（若需要外部注入，Modbus TCP 写线圈/寄存器或调试功能码是协议路径，Python Web 服务通过 localhost socket 是控制路径）。
- OpenPLC Runtime v4（GPL-3.0 / commercial）[Observed，README]：
  - 双进程架构：REST API Server（Python/Flask，HTTPS 8443，JWT）与 PLC Runtime Core（C/C++，实时执行引擎，SCHED_FIFO 优先级，确定性扫描周期），通过 Unix domain socket `/run/runtime/plc_runtime.socket` 命令/日志通信；
  - Editor 在本地编译（README 称 **STruC++ pipeline** 生成 C++ 源码并打 `program.zip`），Upload 后 Runtime 用 Make（`scripts/Makefile.strucpp`）编译，REST 控制 `/api/start-plc`、`/api/stop-plc`，WebSocket `/api/debug` 实时变量监视与强制（forcing）；这标志着 v4 已从 matiec 迁向 STruC++ 管线（SemaPLC README 也说明上游 main 已用 STruC++，SemaPLC 自己才 pin 了 matiec-era commit）；
  - 插件系统（Python/C++ 插件，含 modbus_slave 示例）；安全：JWT、TLS 自签证书、上传 ZIP 路径穿越检测/大小限制/扩展名白名单等；
  - 许可证：README 明确双许可 GPLv3 + 商业许可；**GPL-3.0 对 MIT 核心的隔离要求**：只能作为外部独立进程/容器通过进程边界/网络 API 调用，不静态/动态链接其源码或库、不把其源码复制进 MIT 仓库；如果分发包含 GPL 组件的 Docker 镜像，需按 GPL 条款携带许可证与对应源代码/提供方式（可参考 SemaPLC `THIRD_PARTY_NOTICES.md` 的 mere aggregation 分析，但最终以法务/GPL 文本为准）。

#### 2.2.3 与本项目的关系与局限

- 重叠点：开源 IEC 61131-3 ST（经 matiec/STruC++）→ C/C++ 编译 → 确定性周期运行、Modbus I/O、调试强制变量、可作为外部运行时。
- 差异/局限：
  - OpenPLC v3 已 EOL/archived；无内置本项目的 YAML 验收案例库、五态判定、逐周期 JSONL 证据、回归/测试质量评估；
  - I/O 注入主要靠 Modbus 寄存器/线圈映射（需要配置 modbus_slave 等）或调试功能码/WebSocket 强制，不是本项目“场景 YAML 声明的逐扫描周期输入时间表 + 输入保持语义 + 逐周期断言”；
  - v3 默认运行时不是“模拟时钟”（sleep 是真实墙钟等待），周期抖动受 OS 影响；v4 用 SCHED_FIFO 提高实时性，但仍是墙钟执行；要做可重复逐周期测试需要适配层做时间归一化或依赖真实扫描计数；
  - 许可证 GPL 决定只能进程级隔离；OpenPLC v4 还带 REST 网络面和更多攻击面，不适合直接暴露给 AI 生成代码的自动编译链，必须在容器/沙箱中运行。
- 复用方式建议：
  - **V0.2 适配器**：把 OpenPLC Runtime（v4 或指定 matiec-era 镜像）作为**外部独立进程/容器**，通过其 REST/WebSocket 或文件/CLI 管道调用；MIT 核心不 include/copy GPL 源码；在文档和发布包中提供许可证/来源声明；强制仅本地回环/容器内网络，禁止局域网扫描/现场总线连接。

---

### 2.3 SemaPLC — `midea-ai/SemaPLC`

#### 2.3.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/midea-ai/SemaPLC> |
| 许可证 | **MIT**（仓库 LICENSE；`THIRD_PARTY_NOTICES.md` 明确说明其自身代码 MIT，驱动 GPL/LGPL 工具链经单独 CLI 进程/Docker 镜像隔离） |
| star / fork | 138 / 32 |
| 语言 | TypeScript |
| created / pushed | 2026-06-26 / 2026-10-21 |
| 抓取时 main 最新提交 | `fea1b87`（2026-10-20，“Add standalone Agents4PLC and Spec2Control benchmarks”） |
| 论文/引用 | arXiv:2608.18565；SIGPLAN SPLASH ISSTA Companion 2026 论文（README 引用） |

#### 2.3.2 架构与技术组成 [Observed]

README（`README.md`）与 `sema-plc-tools/README.md`：

- **Sema PLC** = `sema-plc-web`（Agent-driven IDE，React + Vite 前端 + Node 后端；嵌入 `sema-core` Agent）+ `sema-plc-tools`（PLC 工具链，npm 包 `@sema/plc-tools`，16 个工具，MCP server 或 CLI）。
- 工作流：自然语言控制需求 → Agent 写 IEC 61131-3 ST → 编译（matiec）→ 部署到 live OpenPLC Runtime v4（Docker，`https://localhost:8443`）→ **behavior verification**（force `%I` inputs and trace variables over time）→ ladder diagram + live variables + process simulation。
- `sema-plc-tools` 的 16 工具分组（README）：
  - Compile/check：`plc_check`（rusty 语法/语义检查，接受 bare `FUNCTION_BLOCK`）、`plc_compile`（matiec；错误带 `sourceLine` + `advice`）；
  - Deploy/run：`plc_upload`、`plc_buildAndRun`、`plc_start`、`plc_stop`、`plc_status`；
  - Observe：`plc_getLogs`（结构化 `runtimeErrors`）、`plc_readVariables`（TIME/FB decode + runtime tick）、`plc_trace`（time-series sampling）、`plc_record`（scan-level recording，需要 recorder plugin）、`plc_waitFor`；
  - Interact/IO：`plc_forceVariables`（simulate `%IX`/`%IW` inputs）、`plc_detectIO`；
  - Verify/simulate：`plc_verifyBehavior`（declarative assertions）、`plc_buildSimulation`（Scene Spec）。
- CLI 示例：`node dist/cli.js trace --names led --durationMs 3000`、`force --set start_btn=true`、`waitFor red_led eq true`、`verify plan.json`、`serve`（MCP stdio）；有 555 个无需 Docker 的 unit tests，integration tests 需要容器。
- 依赖链：ST → matiec → C → GCC → `.so` → 执行（README 架构图）；运行时为 OpenPLC Runtime v4（Docker `:8443`，REST）。
- 许可证边界实践（`THIRD_PARTY_NOTICES.md`）：
  - matiec (**GPL-3.0**)、rusty (**LGPL-3.0**)、OpenPLC Runtime (**GPL-3.0**) 作为 separate command-line processes / Docker 镜像构建时获取，采用 “arm's-length process invocation / mere aggregation” 论证不传染 MIT 源码；
  - 若再分发构建好的 Docker 镜像，镜像内含上述二进制，分发者必须遵守其 GPL/LGPL 源码提供与许可证携带义务；matiec 对其生成输出有 runtime-library exception（README 注意到这点）；
  - SemaPLC own code MIT；benchmark 目录提供 Agents4PLC/Spec2Control 数据（README：“Evaluation and code-generation scripts are not included”）。

#### 2.3.3 与本项目的重叠与差异

**实质重叠**：
- 都使用“AI Agent + MCP tools + ST 编译/运行 + 行为验证”的闭环；SemaPLC 也强调 verification-gated completion（“not just that the code compiles”）；
- 都面对编译失败、语义缺陷、验证证据的结构化表达；都有强制输入与观察轨迹的能力；
- 都使用 OpenPLC（GPL 隔离），都强调本地/离线执行与许可证边界。

**关键差异（本项目定位）**：
1. **产品目标不同**：SemaPLC 是“自然语言 → PLC 程序的 agentic IDE”，重点在生成/验证/仿真与 IDE 用户体验；PLC-FAT-Gym 是“面向 AI Agent 的**独立 FAT 验收与实训评估基础设施**”——不负责写程序，而负责**用开放 YAML 工业验收案例库客观评测候选程序**，以及**评估验收测试集自身的缺陷检出质量**。
2. **判定器不同**：SemaPLC 的 verify plan/行为验证由 Agent 工具调用与 plan 文件组织；PLC-FAT-Gym 的核心 `AssertionEngine` 是**纯确定性逐周期断言引擎，严禁 LLM 作为判定器**，并把结果编码为五态。
3. **测试质量维度缺失**：SemaPLC 没有“人工审核缺陷样本分类（有效非等价/编译失败/等价/不可判定）+ 严格分母检出率”机制；没有可跨后端复用的 Test Quality Engine。
4. **运行时耦合**：SemaPLC 绑定 OpenPLC Runtime v4 Docker + matiec + rusty（GPL 工具链），核心 MCP 工具直接依赖 Docker；PLC-FAT-Gym 定义**统一 PLC Runtime Adapter Protocol**，V0.1 优先 IronPLC（MIT、轻量），OpenPLC 作为 V0.2 进程级后端，可替换、可能力协商。
5. **案例可移植性**：SemaPLC 的 plan 是工具特定/演示型；本项目要的是**版本化 YAML 案例 + JSON Schema + 逐周期 trace JSONL + SHA-256 指纹 + 回归引擎**的可复现基准。
6. **评估对象不同**：SemaPLC 以 agent 生成的 program 交付为主；PLC-FAT-Gym 同时接受外部候选程序、变异/缺陷样本，双向评测（程序 vs. 验收测试集）。
7. **许可证/隔离**：SemaPLC 采用 MIT 前端 + GPL 容器工具的隔离模式，本项目可借鉴其 `THIRD_PARTY_NOTICES.md` 的流程思路，但核心不能依赖 SemaPLC 的代码（若复用其文档/思路，仅知识借鉴；若复制代码需保留 MIT 声明，但本轮无此必要）。

---

### 2.4 Salman — `celikgo/salman`

#### 2.4.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/celikgo/salman> |
| 许可证 | **Apache-2.0**（GitHub API；`LICENSE` 为 Apache License 2.0，11358 bytes） |
| star / fork | 0 / 0 |
| 语言 | Rust |
| created / pushed | 2026-08-18 / 2026-08-25 |
| 补充 | README 首段明确 “Version 0.1.0. Pre-alpha.” |

#### 2.4.2 已有能力 [Observed，README + `docs/STATUS.md`]

- 定位：“A vendor-neutral, text-first, git-native workbench for IEC 61131-3 PLC engineering, industrial communication, and deterministic-network simulation.” 目标是 IEC 61131-3:2013 (Edition 3.0) ST；声明“claims no conformance and no compliance”，只发布逐特征 conformance 记录（`docs/CONFORMANCE.md`）。
- 核心能力（capability registry 生成的状态表 `docs/STATUS.md`，`[x]` = implemented and tested unless noted）：
  - 字节码编译器 + 内嵌确定性运行时（static instance layout、no runtime allocation）；bytecode interpreter faults rather than panics；scan watchdog；virtual clock（示例：20,000 scans / 20 s 模拟时间在毫秒级墙钟内完成）；cyclic/event/freewheeling tasks with priority & overrun detection；pre-emption NOT modelled（scan is atomic）；
  - 扫描语义与正确 process image；`AT %IX0.0` located variable；force list；RETAIN/PERSISTENT 模拟 warm/cold restart；10 个 IEC 标准功能块；
  - 声明式 YAML 单元测试：`salman test`，单源文件 per run（`salman test` still takes one source file，尚无 project file；`check`/`run` 接受多路径）；golden-trace 文本文件对比（`--update-golden`）；JUnit XML 报告与真实 exit code；虚拟时钟；
  - Modbus TCP client + simulator（真实 loopback socket，write 需 ARMED posture + 一次性 `UserConfirmation` by value）；Modbus TCP/RTU 编解码、pcap 读取、TCP 重组、PLCopen XML 读写；
  - Determinism：seeded xoshiro256++ 与 in-crate SHA-256 trace fingerprint；诊断三轴模型等；
  - `salman run --until T#5s --record Running,Count` 可写 trace（带 SHA-256 header）。
  - **无 UI、无协议除 Modbus 外、无网络模型、无 AI 层**（README “What this is NOT / roadmap not product”）。
- 明确不是：非安全 PLC/非安全工具（不 certified to IEC 61508/IEC 62061/ISO 13849）；非 certified runtime；不替代 vendor engineering tools；不是攻击性安全工具；不声称标准 conformance。

#### 2.4.3 与本项目的重叠与差异

**重叠**：
- “确定性虚拟时钟 + 逐扫描语义 + 声明式 YAML 测试 + golden trace + JUnit CI”的理念与本项目 Trace/Assertion 高度相近；
- 同样强调可在无 vendor license 的环境下离线/无头运行，跨 OS（Linux/macOS/Windows）和确定性可复现；
- 同样把安全/ISO 认证边界写入文档（README/LEGAL）。

**差异**：
- Salman 是单一自研嵌入式运行时（Rust，Apache-2.0）的“workbench”，不是围绕外部多运行时做统一适配的评测 gym；没有 Runtime Adapter Protocol / capability negotiation，也不支持 IronPLC/OpenPLC 等可插拔后端；
- 没有面向工业验收的“开放 YAML 工业 FAT 案例库”（其 YAML 是单元测试文件，绑定自身单文件源，不是跨 runtime 的输入/输出契约 + 时间线 + 断言案例格式）；
- 没有 Test Quality Engine、人工审核缺陷样本分类、Detected_Valid_Defects 严格分母指标；
- 没有 MCP Server / Python SDK / CLI 三接入层（无 MCP/无 AI 层，自身说 roadmap）；
- 许可证 Apache-2.0 与 MIT 兼容（需保留 NOTICE/许可声明），但当前 0.1.0 pre-alpha、0 stars、小团队/单人维护风险；不应把其作为唯一核心运行时依赖；可作为“设计参照/可选 V0.2+ 独立 runtime 适配候选（需完成其 API/CLI 调研）”而非 V0.1 基础。
- 其状态表极细致（capability registry + named tests），值得借鉴为“有测试证据才算实现”的工程纪律。

---

### 2.5 Open Industry Project — `Open-Industry-Project/Open-Industry-Project`

#### 2.5.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/Open-Industry-Project/Open-Industry-Project> |
| 官网 | <https://www.openindustryproject.org> |
| 许可证 | **MIT**（README badge + License 段；THIRD_PARTY_NOTICES 另行列出第三方资产） |
| star / fork | 308 / 100 |
| 语言 | TypeScript |
| created / pushed | 2026-10-19 / 2026-12-15 |
| 状态 | **早期开发**：README 声明 projects/scenes `.oip`、part SDK、PLC engine 都可能 breaking change |

#### 2.5.2 功能与定位 [Observed，README]

- “Free and open-source warehouse/manufacturing simulator that runs in the browser.” 目标为开放平台，用标准工业设备与 PLC 语言测试想法/教学；自带 PLC，无需硬件。
- 能力：
  - 3D 场景与部件：输送机、传感器、分流器、机器人、AGV 等，可吸附；浏览器/桌面运行（桌面 app 可连接外部 PLC 做 virtual commissioning）；
  - 内置 PLC：IEC 61131-3 **Structured Text 与 Ladder Diagram 的 subset**；程序导入/导出 ST、PLCopen XML（含 ladder）；
  - 外部 PLC 连接（桌面 app）：Modbus TCP、OPC UA、EtherNet/IP (Logix)、S7 PUT/GET（S7-1200/1500）、SLMP (MELSEC)、ADS (TwinCAT)；OPC UA server、MQTT publisher；
  - 自定义部件 part SDK / own models (.glb, STEP, USD)；`Project tests for a line's control logic`；VR；实时协作；桌面 app 为 AI agent 提供 MCP tools。
- 部署与局限：Node 24+ 本地 dev；`npm test`；浏览器或桌面；早期开发、breaking changes 频繁；PLC engine 行为仍在与其他 IEC 61131-3 实现对照校验中（README）。
- 逐项审查细节（如 `Project tests` 的具体 schema、MCP tools 的 tool 列表）本轮未逐一抓取源码，标注为未核实，需后续如选用再深挖。

#### 2.5.3 与本项目的重叠与差异

**重叠**：
- MIT；数字化/虚拟调试；内置 IEC 61131-3 ST/LD；PLC 项目测试；连接外部 PLC（virtual commissioning）；AI agent 的 MCP tools（桌面）。
- 有部分“虚拟 commissioning”概念与本项目一致。

**差异**：
- OIP 是**重量级 3D 浏览器/桌面制造仿真与编辑器**，目标是场景建模、物理/物料流、教学与协作；不是轻量级无头（headless）YAML-FAT 验收框架；
- 没有独立的验收测试基准/yaml 案例库；没有确定性逐扫描周期 JSONL 证据链、五态判定、回归引擎、测试质量/缺陷样本评估；“Project tests” 是场景内建功能且不明细；
- 重度依赖浏览器/桌面 UI/物理引擎/3D 资产，CI 无头自动化与可重复性成本高；不适合作为仅 CLI/MCP 的轻量 FAT 评估内核；
- 早期开发阶段，API/场景格式会 breaking change；PLC 引擎 self-declared incomplete subset & still checked against other implementations；
- 可复用方式：仅借鉴“MIT + virtual commissioning + 内置 PLC”定位与潜在外部 PLC 连接模式；如未来要做 3D 数字孪生展示可研究其 MIT 代码（保留 notices），但不进入本项目核心依赖。

---

### 2.6 Botrail — `botrail/botrail` / 虚拟调试指南

#### 2.6.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 指南 | <https://botrail.github.io/botrail/guides/virtual-commissioning/>（页面标题 “Virtual commissioning (the cell as a PLC's plant) - botrail”） |
| GitHub | <https://github.com/botrail/botrail>，46 stars；API `license.spdx_id = NOASSERTION` |
| PyPI | `pip install "botrail[vc]"`；PyPI 当前版本 **0.15.0**，requires Python ≥3.9；summary: “Build robot cells as code, verify them deterministically, ship them as USD — ROS-free, with a web-based 3D studio” |
| 许可证 | 自 0.6.0 起 **source-available**，非 OSI 开源。公共双许可：PolyForm Small Business 1.0.0（<100 员工且 < USD 1,000,000 2019 营收）+ PolyForm Noncommercial 1.0.0；不满足则需 UnRobotics Inc. 商业书面许可（`docs/license.md`） |

#### 2.6.2 虚拟调试 / FAT 相关能力 [Observed，指南页面]

- 定位：`the cell as the plant of a controller outside it`：软 PLC / 台架 PLC / botrail executor 写 coil、读 sensor，cell 运动；输出与 bake 相同的 `SequenceTimeline`，支撑 studio、USD、clearance report、`tl.diff`。
- 机械臂/产线作为 PLC plant：
  - I/O 交换：`xc = bt.vc.exchange(scene, "PLC1")`，points、variables、types、addresses、initial values；导出 PLCopen XML 与 ST（`scene.export_st("pick_PLC1.st", "PLC1")`，含 CONFIGURATION/RESOURCE）；
  - `bt.vc.Session`：loopback（参考运行，与 bake 位级一致）/ replay（录制输入重放）/ 线上控制器；links 支持 `bt.vc.modbus_server(xc, "0.0.0.0:5020", allow_remote=False)`（botrail 做 Modbus TCP 从站/虚拟远程 I/O，PLC 轮询）与 `bt.vc.opcua_client`（botrail 作 OPC UA 客户端，对接 PLCSIM Advanced/TwinCAT/CODESYS/OpenPLC 插件），需安装 `botrail[vc]`（pymodbus、asyncua）；
  - `s.force(...)`、`s.inject(fault, at=...)`、`s.write(...)`、`pause/resume/step(n)/speed/break_on/record` 等交互；
  - **FAT**：`bt.vc.TestCase("TC-01 ...", expect=[...], faults=[...], forces={...}, press=[...], at=...)` 和 `bt.vc.run_fat(scene, cases, ["pick"])` 产出同一 `FatReport`（离线 loopback 或在线 controller on wire）；支持 `expectations`：`rises/falls/never/held/step_reached/stalls/no_motion/clearance/cycle_within/check(fn,...)`；`given=[...]` 未成立的用例记 `n/a` 而非 failed；报告 `.md/.csv/.json`；`fat.timelines[name]` 保留证据；`interlock_tests`/`safety_tests` 可从设计表自动生成用例；“A row names its moment (at), what goes in there, how long it runs on, and expectations”。
- 该指南的软件栈与机器人单元、3D 物理/USD、Studio 绑定，且依赖 Python/Rust 包（PyPI 发行），许可证为 source-available/商业双轨。

#### 2.6.3 与本项目的重叠与差异

**高度重叠的概念点**：
- 把设备单元当作 PLC 的 plant；离线 loopback/replay 与在线 controller on wire 两种运行；
- FAT 表格式用例（输入注入/故障注入 + 断言 + 报告）；证据（timeline）随报告保留；`n/a` 与 fail 的区分；
- “same FatReport whether offline or online”；严格区分“控制器实际驱动轨迹”与“设计 bake”。这些对本项目 `Scenario`/`AssertionEngine`/`TestCase` 模型有很强设计参考价值。

**关键差异**：
- **领域不同**：botrail 是机器人工作站运动规划/仿真（机器人、输送线、夹具、3D USD、几何 clearance），FAT 主要针对机器人 cell 的序列/互锁/周期；PLC-FAT-Gym 是通用 IEC 61131-3 ST 控制程序验收 + 测试质量评估，无 3D 物理/机器人几何依赖；
- **开源/许可不同**：botrail 不是 OSI 开源（source-available + 商业限制），本项目 MIT 不能复用其代码/文本；只能作为外部行为参考并重写；
- **评估维度**：botrail 没有 Test Quality Engine（缺陷检出率/等价变异/编译失败分类），没有开放 YAML 案例库/JSON Schema/跨 runtime adapter 协议；不评估“验收测试集本身的有效性”；
- 依赖重型：Python+Rust、PyPI、pymodbus/asyncua、USD/Studio；PLC-FAT-Gym 核心轻量化、无头、可纯 CLI/CI 跑。

**结论**：Botrail 的 virtual-commissioning/FAT API 是最接近本项目“FAT 用例模型 + 离线/在线对照 + 报告证据”的产品，但许可与领域使其不可复用；其概念合理性侧面验证了本项目 FAT 设计方向。

---

### 2.7 IEC 61131-3 Conformance Traces — `s-celles/iec61131-conformance`

#### 2.7.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库/站点 | <https://github.com/s-celles/iec61131-conformance> / <https://s-celles.github.io/iec61131-conformance/> |
| 许可证 | **CC0-1.0**（GitHub API；站点 citation 也写 “Licence CC0-1.0”） |
| star / fork | 3 stars（未记录 forks） |
| pushed | 2026-12-08 |
| 站点数据版本 | commit `9d75d9b`（2026-12-08）；Version 0.1.0（2026-11-01） |
| 规模 | 117 tests；99 with a conformant trace；8 runtimes pinned in CI；70 upstream issues cited |

#### 2.7.2 方法论与结果 [Observed，站点首页]

- 定位：“An open, runtime-agnostic conformance test suite for IEC 61131-3 Structured Text runtimes.”
- 形式：**plain `.st` programs paired with plain-text expected input/output traces, one record per scan cycle**；通过 simulated-clock harnesses 对 8 个运行时运行；另有一个 Lean 4 模型（按同一标准解读写出）证明功能块 trace 可从模型推出；
- 8 个 pinned runtimes 与通过率（站点 “Conformant tests passed”）：IronPLC `f94e8e7` 88/99；matiec `dd35fae` 87/99；OpenPLC's matiec `b5d4135` 76/99；STruC++ `225c93e` 90/99；RuSTy `1c4371b` 78/99；4diac 3.3.0 49/99；rk `84b343d` 81/99；truST `a41c95a` 99/99；
- **Provenance 警告（必须如实转述）**：期望 traces/推导/所引条款由 AI assistant 根据其对 IEC 61131-3 的知识写出；作者不查阅标准原文，故未对照标准检查、可能有误；2026-11-18 对 edition 2 citations 和 5 条多数 runtime 失败的 traces 曾对照 IEC 61131-3:2003 文本审核（`notes/trace-audit-2026-11-18.md`）；**edition 3 citations 未检查**；
- **利益冲突声明**：Sébastien Celles 是 IronPLC、matiec 贡献者，RuSTy、STruC++、4diac、rk 的 issue reporter；Johannes Pettersson 是 truST 作者/维护者；Garret Fick 是 IronPLC 作者/维护者；声明使用 AI assistant。
- 状态定义：`implementation-defined` 记录标准留白处某一个运行时的选择；`SAME/DIFFERS` 仅表示另一运行时是否选了同样值；`ERROR` 是 harness 或构建的限制。结果针对 pinned commits；失败是“待对照标准的 claim”，不是 verdict。
- 许可证 CC0 1.0（public domain 贡献）；测试数据可用于参考/对齐（保留来源说明、注意 provenance）。

#### 2.7.3 对本项目 Trace 格式的启发

1. **逐扫描周期 I/O 记录**是验证 IEC 61131-3 运行时语义的正确粒度；本项目的 `trace.jsonl` 应明确规定 0-based `scan`、虚拟时间 `t_ms`、`inputs`（本周期冻结快照）、`outputs`（周期结束采样），以及稳定的 JSON 序列化规则，便于跨运行 diff。
2. **测试程序与期望 trace 解耦**：`.st` 程序 + 独立 expected trace 文件；期望 trace 必须有人工审核/可追溯来源。本站的 AI 生成免责声明是一个警示：**本项目的 YAML 案例库和缺陷样本标注必须人类审核、带 provenance/审签字段**，不能把 AI 生成的期望值直接当 oracle。
3. **simulated-clock harness 跨运行时**：它证明“同一 ST 源文件 + 相同输入轨迹 → 期望输出轨迹”可以作为跨 runtime 差分测试载体；本项目的 `RegressionEngine`/`TraceDiff` 可直接借鉴逐周期对比与状态定义（SAME/DIFFERS/implementation-defined）。
4. **严格区分 harness/构建限制 ERROR 与程序语义差异**——对应本项目的 `ERROR` vs `FAIL` vs `UNSUPPORTED`/`INCONCLUSIVE` 五态。
5. CC0 许可证允许再使用测试素材（需保留 attribution 且注意其 AI-provenance 风险；本项目若要采用其中测试向量，需再次人工审核/交叉验证）。

---

### 2.8 IEC 61131-3 ST/SCL Mutation Generator — `mkabir13/IEC61131-3_ST_SCL_Mutation_Generator`

#### 2.8.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/mkabir13/IEC61131-3_ST_SCL_Mutation_Generator> |
| 许可证 | **未声明**：GitHub API `license = null`；仓库根列表无 LICENSE；`raw .../LICENSE` 404；README 自述 “Add a `LICENSE` before publishing.” |
| star / fork | 0 / 0 |
| created / pushed | 2026-10-16 / 2026-10-16 |
| GitHub 识别语言 | `Smalltalk`（疑似误识别；代码主要是 Python/Shell + ST，非关键事实） |
| 自述 | “Research prototype — CDAC, Lamar University” |

#### 2.8.2 方法 [Observed，README]

- 输入：粘贴/上传 ST 程序（保存原文件于 `Tests/`）；生成变异**不以编译成功为前提**（not gated on compilation）；
- 14 类变异算子（category checkboxes）：relational、logical、arithmetic、boolean constant、numeric constant、variable replacement、assignment negation、conditional negation、timer bypass/preset、edge-detector polarity、counter threshold/direction、SR↔RS latch priority；
- 实现方式：**regex/offset based on masked source**，注释/字符串不参与变异，**无 AST、无 LLM**；README 明确“operators are heuristics; some mutants will not compile and are recorded as such”；
- 管线：变异生成 → `mergeSTcode.py` → `statement.sh` → **MATIEC `iec2c` → `gcc --coverage` → 运行 → `gcov`**；有 Flask dashboard、日志 `log/{experiments,mutations,compilation,errors}/`、导出 CSV/JSON；
- Thrust helpers：`DistinguishSearch`（寻找能让 mutant 与原程序区分开的输入序列）、C-DET 诊断、summary；
- 自述局限：Located `%I/%Q` variable dumps 在 harness 中不可靠，观测用 `MUT_OBS:` printf 标记；`runtime_patch/` 修补 tick time、`__CURRENT_TIME`、缺失 math 函数；SCL 导出仅是 cosmetically `(* *)`→`//`，未对照 Siemens 工具验证；
- 有 14 operators + MATIEC/GCC/GCOV；示例脚本显示它引用了 `beremiz/matiec`；`MATIEC_BIN=/path/iec2c`、`MATIEC_LIB=/path/lib`。

#### 2.8.3 与本项目“人工审核缺陷样本 + 严格分母”的工程关系

- **自动随机语法变异容易产生三类噪声**（README 已承认）：
  1. **编译失败**（syntax/type errors）：不能测试验收套件的“功能缺陷检出”能力；只能作为编译鲁棒性样本；
  2. **等价变异**（语义与参考程序等价，如 `x + 0`、重排无副作用语句、重复条件、边界恒真）：任何正确验收套件都无法检出，若计入分母会虚低检出率；
  3. **不可判定/观测不足**：harness 本身观测不可靠（如 located var dump 不可靠）导致无法判断是否检出。
- 因此本项目的 Test Quality Engine **必须先做语料分类与分母剥离**：
  - `Valid Non-Equivalent Defect`（有效非等价缺陷）才进入 `Detection Rate` 分母；
  - `Compile Error`、`Equivalent Mutant`、`Inconclusive` 各自单独列出统计，**严禁混入分母**；
  - 缺陷样本需**人工审核**（reviewer sign-off + 缺陷类型/非等价 witness/参考程序/来源），而不是自动变异生成即入库；自动变异最多作为候选池/辅助产生，经审核分类后才进入 corpus。
- 该工具可作为**候选缺陷生成灵感/算子目录**（14 类算子映射到工业控制缺陷类型：比较符、计时器预设、边沿极性、SR/RS 优先级、计数器阈值等），但：
  - 无许可证 → 不复制代码/文本；
  - regex/offset on masked source 是启发式、没有 AST → 容易生成编译失败和等价体，正好说明本项目的“人工审核 + 严格分母”不是形式主义，而是度量有效性的必要条件；
  - 与本项目工程定位的差别：它是“变异生成 + 覆盖率工具（MATIEC/GCOV）”，本项目是“FAT 验收基准 + 测试质量评估引擎”，验收测试集质量 ≠ 代码覆盖率。

---

### 2.9 Model Context Protocol Python SDK — `modelcontextprotocol/python-sdk`

#### 2.9.1 基本事实 [Observed]

| 字段 | 值 |
|---|---|
| 仓库 | <https://github.com/modelcontextprotocol/python-sdk> |
| 文档 | <https://py.sdk.modelcontextprotocol.io/> |
| 许可证 | **MIT**（README “This project is licensed under the MIT License”；GitHub API `license.spdx_id = MIT`） |
| star / fork | 25185 / 4253 |
| 语言 | Python |
| created / pushed | 2024-09-24 / 2026-12-15 |
| Python 要求 | README: Python 3.11+；上游安装示例 `pip install "mcp[cli]"` / `uv add "mcp[cli]"`（本项目使用运行期依赖 `mcp>=2.0,<3`，见 pyproject.toml 与 uv.lock） |

#### 2.9.2 v2 关键变化与 stdio / Schema / 测试机制 [Observed，README + docs]

- **改名（v2）**：`FastMCP` → **`MCPServer`**；旧 import `mcp.server.fastmcp` 已移除，新路径 `from mcp.server import MCPServer`（`docs/whats-new.md`: “`FastMCP` is now `MCPServer`”）。`mcp.server.mcpserver.*` 目录承接原 `mcp.server.fastmcp.*`；`ctx.fastmcp` → `ctx.mcp_server`；`FastMCPError` → `MCPServerError`。低层 `mcp.server.lowlevel.Server` 在 v2 被重建而非重命名（constructor `on_list_tools`/`on_call_tool` handlers、`ListToolsResult`、`request_context` ContextVar 移除、错误处理改协议 sanitized error）。
- **传输**：`mcp.run()` 默认 **stdio**（host 以 subprocess 启动文件，stdin/stdout 通信；SDK 在 serving 时把 stdout 输出 diverted to stderr 避免污染 wire；日志应使用 logging 到 stderr）；`mcp.run(transport="streamable-http", port=...)` 可建 Starlette/uvicorn；`sse` 是旧 transport（2025-03-26 被 Streamable HTTP 取代），新项目不建议；`mcp dev` 启 Inspector、`mcp run`、`mcp install`（Claude Desktop）。
- **工具 Schema**：`@mcp.tool()` 装饰普通 Python 函数；工具名来自函数名，description 来自 docstring；**输入 JSON Schema 由类型注解 + Pydantic 生成**（`tools/list` 时发给客户端；标题 keys 被去掉除非显式 `Field(title=...)`；无 `$schema` 键，MCP 视为 JSON Schema 2020-12）；`Annotated[..., Field(description=..., ge=..., le=...)]` 添加描述/约束；`Literal[...]` 生成 enum；Pydantic model 参数成为嵌套 schema（`$defs`）；default 使参数 optional；返回声明类型产生 `structured_content` 与 `content`；坏参数在进入函数前被 SDK 拒绝并返回可读 tool error；`async def` 用于 IO，同步 def 在线程中跑；`ToolAnnotations(read_only_hint, destructive_hint, idempotent_hint, open_world_hint)` 是 behavioral hints（非安全边界）。
- **客户端/协议级集成测试**：
  - `Client(mcp)` 直接在**内存中**连接 server 对象，无需 subprocess/port（类似 FastAPI TestClient）；`async with Client(mcp, raise_exceptions=True) as client: result = await client.call_tool("add", {"a": 1, "b": 2}); assert result.structured_content == {"result": 3}`；`raise_exceptions=True` 让非 tool-body 的协议/内部错误在测试中显示真实消息而不是 sanitized “Internal server error”；tool 内异常返回 `is_error=True` 的 tool result，不是协议异常；in-memory client 默认 era-neutral，可 `mode="legacy"` 测旧协议语义；官方文档示例全部由 SDK 自身测试套件通过该 in-memory client 测试；
  - `Client` 也支持 `StdioServerParameters` 启动 stdio 子进程、URL（Streamable HTTP）、自定义 transport context manager（如 `sse_client(...)`）。测试真实子进程 stdio 时可用该路径做 protocol-level integration；
  - 官方测试依赖 pytest、anyio、inline-snapshot（可选）。
- 本项目建议：MCP 仅作为接入层协议；核心 `Engine` 不 import `mcp`；`mcp_server` 只是薄适配器，调用 Python SDK/核心 API。许可证 MIT 兼容；注意 v2 重命名（团队若查旧资料看到 `FastMCP`，需要写 `MCPServer`；固定 mcp 版本并写依赖锁）。

---

## 3. 完整对比矩阵

> 表内“许可证隔离”列说明若本项目要复用其成果时的许可边界；“局限”列只列已核实的事实或明确标注的未知。

| 项目 | 链接 | 许可证 | 已实现功能（核实到的） | 与本项目重叠点 | 可复用方式 / 许可证隔离约束 | 技术局限（及与本项目差异） |
|---|---|---|---|---|---|---|
| **IronPLC** | <https://github.com/ironplc/ironplc>；MCP 文档 <https://www.ironplc.com/reference/mcp/tools.html> | **MIT** | `ironplcc` 编译器、`ironplcvm` VM、`ironplcmcp` MCP server（stdio）、`ironplc-vm-variables` 值级变量 API、VS Code 扩展、playground；支持 ST/PLCopen XML/TwinCAT 源文件；IEC 61131-3 Ed2 默认 + Ed3 特性经 dialect 开关；MCP 工具 list_options/parse/check/symbols/project_manifest/project_io/compile/run/container_drop；`run` 返回变量 trace/summary；CLI `ironplcvm run --scans N --dump-vars` | 真实开源软件 PLC 运行时、确定性扫描调度、编译诊断、变量轨迹；是 V0.1 首选后端；与 SemaPLC 的编译/运行/行为验证部分重叠 | **MIT 兼容**：可作为依赖/外部二进制/固定 commit crate；保留 LICENSE/NOTICE。Rust bridge 使用 MIT crates 可 pin commit + Cargo.lock | 公开 MCP/CLI `run` **无逐扫描外部输入刺激参数**；单容器只能一个 `PROGRAM`（issue #1613 open；多 PROGRAM 报 P9999）；`run` trace 是时间有序数组非本项目 JSONL；struct/array/FB instance/reference trace 值为 `null`；变量 API 不支持 struct/array/FB/reference、单 program 实例；`run_task` 设计文档 status=proposed；无内置工业验收场景/测试质量引擎 |
| **OpenPLC v3** | <https://github.com/thiagoralves/OpenPLC_v3> | **GPL-3.0**（archived/EOL） | Python webserver + C/C++ core；`compile_program.sh` 调 `iec2c`（matiec）生成 C 并 gcc 链接；`main.cpp` 固定周期 `sleep_until` 主循环；全局 I/O 缓冲指针 + `bufferLock`；Modbus 线程 `mapUnusedIO` 映射线圈/寄存器；interactive server 仅 127.0.0.1；Modbus 调试功能码 0x42 等 | 开源软 PLC、ST→C 编译、确定性周期循环、Modbus I/O 注入、可作为 V0.2 外部后端 | **GPL-3.0 隔离**：仅外部独立进程/容器通过进程边界/协议调用，不静态/动态链接、不复制源码进 MIT 核心；分发镜像/二进制需遵守 GPL 许可与源码提供义务 | 已 EOL/archived；默认墙钟周期 sleep（非模拟时钟，周期抖动受 OS）；无本项目 YAML 场景/trace 五态/回归/测试质量；I/O 注入需 Modbus 配置/调试功能码而非场景时间表；源码检索未发现 POSIX 共享内存 |
| **OpenPLC Runtime v4** | <https://github.com/Autonomy-Logic/openplc-runtime> | **GPL-3.0 或商业许可（双许可）** | Headless PLC runtime（Python/Flask REST API HTTPS 8443 + C/C++ core，SCHED_FIFO 确定性扫描周期）；JWT/TLS；上传 ZIP 校验；WebSocket debug（变量读/强制）；插件系统；当前 Editor 用 STruC++ 管线；Modbus slave 等插件 | 现代活跃的软件 PLC 运行时；V0.2 可选外部后端；实时运行与变量强制/调试 | 同 GPL 隔离；如再分发含 GPL 组件的 Docker 镜像，镜像分发者需遵守 GPL 源码/许可证义务；MIT 核心不复制/链接其代码 | 需要定制/AI 生成候选程序的完整编译链与隔离；REST/WS 网络面扩大攻击面（必须隔离在沙箱/容器/回环）；无本项目场景/评测层；非模拟时间；对 AI 生成程序不具有内建安全模型 |
| **matiec** | <https://github.com/beremiz/matiec> | **GPL-3.0** | Beremiz IEC 61131-3 → C 编译器 `iec2c`/`iec2iec`；SemaPLC 与 OpenPLC v3 均使用（不同 pin）；生成 C 代码带 runtime-library exception（按 SemaPLC NOTICE） | ST→C 编译器；SemaPLC/OpenPLC 编译链路核心 | GPL 隔离：作为外部 CLI 独立进程，不链接/复制入 MIT；生成物按 runtime-library exception 处理（需以 GPL 文本/上游说明为准） | 只负责编译，不提供运行时/测试/验收/安全隔离；GPL 传染性限制直接嵌入；不同版本支持/行为有差异（conformance suite 显示各 matiec/OpenPLC-matiec 通过率不同） |
| **SemaPLC** | <https://github.com/midea-ai/SemaPLC> | **MIT**（自身）；驱动 GPL/LGPL 工具链（matiec GPL-3.0、rusty LGPL-3.0、OpenPLC GPL-3.0）为独立进程/Docker | NLP→ST agentic IDE（React/Vite + Node、嵌入 sema-core）；`sema-plc-tools` 16 tools（plc_check/compile/buildAndRun/trace/force/waitFor/verifyBehavior/buildSimulation 等）可 MCP/CLI；OpenPLC Runtime v4 Docker；行为验证 force %I & trace；ladder 视图、process simulation；555 unit tests；arXiv 2608.18565 | 最接近的“AI 生成 + 编译 + 行为验证”竞品；同样处理许可证隔离、工具化 MCP、behavior verification；其 `THIRD_PARTY_NOTICES` 是许可证隔离范例 | MIT 兼容（如复用代码需保留 MIT/NOTICE）；但其 GPL 工具链需继续按进程边界隔离；不要依赖其整套 IDE/Docker 作为本项目核心 | 重心是生成型 IDE 而非独立 FAT 评测/案例库；无 Test Quality Engine（无有效/等价/编译失败/不可判定分类与检出率）；绑定 OpenPLC Docker 与 matiec/rusty；无统一后端 adapter/能力协商；无本项目 YAML 基准/逐周期 JSONL 证据/回归五态；其 benchmark 不含评估脚本 |
| **Salman** | <https://github.com/celikgo/salman> | **Apache-2.0** | Rust 自研确定性运行时（bytecode VM、scan watchdog、virtual clock、cyclic/event/freewheeling tasks、priority、overrun、RETAIN/PERSISTENT、10 IEC 标准 FB、scan semantics/force list）；`salman check/run/test`；声明式 YAML tests + golden trace + JUnit XML；Modbus TCP client/simulator、RTU、pcap、TCP 重组、PLCopen XML；SHA-256 trace fingerprint；v0.1.0 pre-alpha | 确定性虚拟时钟、逐扫描语义、声明式 YAML 测试、golden trace、CI/JUnit、安全边界、license-clean 无 vendor runtime 的理念几乎完全重叠 | Apache-2.0 与 MIT 兼容（保留 LICENSE/NOTICE 若复用代码/文档）；但当前 0.1.0 pre-alpha、0 stars、无 crates.io 发布（README 称 tag 前 `cargo install salman-cli` 找不到） | 单一自研 runtime/workbench，不是多 runtime 适配 gym；无开放 YAML 工业 FAT 案例库/JSON Schema 跨 runtime 契约；无 Test Quality Engine/缺陷 corpus/检出率；无 MCP/SDK 接入层/AI layer；测试仍单源文件、无 project file；pre-alpha 维护风险；无 conformance claim |
| **Open Industry Project** | <https://github.com/Open-Industry-Project/Open-Industry-Project> | **MIT** | 浏览器/桌面 3D 仓储/制造仿真；部件（传送带/机器人/AGV 等）；内置 PLC（ST + LD 子集）；ST/PLCopen XML 导入导出；桌面连接外部 PLC（Modbus TCP/OPC UA/EtherNet-IP/S7/SLMP/ADS）；OPC UA server、MQTT；part SDK；Project tests；VR；桌面 MCP tools | MIT 虚拟调试/数字孪生 + 内置 PLC + 项目测试 + 外部 PLC 连接；潜在教学/可视化互补 | MIT 兼容（保留 notices；第三方资产另列）；可作为未来 3D 可视化/孪生扩展或外部参考，不建议作为核心 | 重量级 3D 浏览器/桌面仿真/编辑器；早期开发 breaking changes；内置 PLC 是 subset 且行为仍在校验；无本项目 headless YAML FAT/逐周期 JSONL/五态/回归/测试质量评估；Project tests/MCP tools 细节未核实（本轮） |
| **Botrail** | <https://github.com/botrail/botrail>；指南 <https://botrail.github.io/botrail/guides/virtual-commissioning/> | **source-available**（自 0.6.0：PolyForm Small Business 1.0.0 / PolyForm Noncommercial 1.0.0 双选；否则需 UnRobotics 商业许可）；**非 OSI 开源** | 机器人工作站运动规划/数字孪生（Python+Rust）；`pip install "botrail[vc]"` 0.15.0：`bt.vc.exchange`、PLCopen XML/ST 导出、`Session` loopback/replay/在线、Modbus TCP server/OPC UA client 链接、force/inject/break_on/record、`TestCase`/`run_fat`/expectations/interlock_tests/safety_tests、FatReport md/csv/json、timeline 证据；3D studio/USD | 虚拟调试/FAT 用例模型（moment/injection/expectation、offline vs online、n/a 处理、证据 timeline）概念高度重叠 | **不可作为开源代码复用**（许可限制）；只能学习概念并从零实现；若需商业/非商业引用须遵守 PolyForm 条款或商业许可 | 机器人 cell 领域 + 3D/USD/Studio 重型，不是通用 PLC ST 验收；无 YAML 开放案例库/JSON Schema/跨 runtime adapter/五态/Test Quality；依赖 pymodbus/asyncua/3D 栈；许可非开源 |
| **IEC 61131-3 Conformance Traces** | <https://github.com/s-celles/iec61131-conformance>；站点 <https://s-celles.github.io/iec61131-conformance/> | **CC0-1.0** | 117 tests（99 有 conformant trace）；plain `.st` + 每扫描周期纯文本 expected I/O trace；8 runtimes pinned CI（IronPLC 88/99、matiec 87/99、OpenPLC's matiec 76/99、STruC++ 90/99、RuSTy 78/99、4diac 49/99、rk 81/99、truST 99/99）；simulated-clock harness；Lean 4 功能块模型；状态/Provenance/CoI 声明 | 逐周期 trace 差分测试方法论、跨 runtime 对齐、状态分类（ERROR/SAME/DIFFERS/implementation-defined）、simulated-clock harness；对本项目 Trace 格式与五态划分有直接启发 | CC0-1.0：可参考/复用测试素材（CC0 无版权限制；建议保留来源与 provenance 说明）；**注意 AI 生成 expected trace 的 provenance/准确性风险**，采用前需人工审核 | 只是 conformance test suite（语言语义级）；非工业 FAT 验收场景/案例库；无 Test Quality Engine/缺陷检出率；期望 trace 未完全对照标准原文（edition 2 部分审过，edition 3 未检查）；仅 99 个 conformant traces；无 MCP/SDK/后端协议/安全隔离框架 |
| **IEC61131-3 ST/SCL Mutation Generator** | <https://github.com/mkabir13/IEC61131-3_ST_SCL_Mutation_Generator> | **无许可证**（无 LICENSE 文件；README 自述待添加） | 确定性、无 LLM 的 ST/SCL regex/offset 变异生成器；14 类算子；注释/字符串屏蔽；MATIEC→GCC(–coverage)→运行→GCOV 管线；Flask dashboard；DistinguishSearch；C-DET；CSV/JSON 日志；研究原型（CDAC, Lamar） | 变异测试/缺陷样本生成的概念；定时器/计数器/边沿/优先级等工业缺陷算子类别可作参考 | **不可复制代码/文本**（无许可）；只能作为概念/算子术语参考并独立实现；其方法教训用于说明严格分母必要性 | 启发式 regex/offset、无 AST、无 LLM；生成体部分不编译（作者自述）；located `%I/%Q` dump 不可靠、靠 printf markers；运行时 patch 多个 harness 缺陷；SCL 仅 cosmetic；MAIEC 依赖 GPL；无许可证；无本项目人工审核缺陷 corpus/等价与不可判定分类/测试质量指标 |
| **MCP Python SDK** | <https://github.com/modelcontextprotocol/python-sdk> | **MIT** | 官方 Python MCP SDK；v2 `MCPServer`（原 FastMCP，v2 改名）；`@mcp.tool()` 类型注解→JSON Schema；stdio 默认 transport；Streamable HTTP/SSE；`Client` 支持 in-memory、stdio subprocess (`StdioServerParameters`)、HTTP；`Client(mcp, raise_exceptions=True)` 测试；`mcp dev/run/install`；Python 3.11+；文档/示例全部被 SDK 测试套件覆盖 | 本项目 MCP Server 接入层的实现基础（工具 schema、stdio、协议级集成测试） | MIT 兼容：运行期依赖 `mcp>=2.0,<3` 并按 `uv.lock` 锁定（2.3.0）；注意 v2 API 改名与 2026-07-28 协议版本差异；核心不与 MCP 耦合（保持协议无关） | 仅是协议 SDK，不含 PLC 语义/验收场景/断言/测试质量；工具 annotations 只是 hints 非安全边界；FastMCP 旧资料与 v2 不同；版本/协议仍在快速演进 |

---

## 4. 坦诚的差异化分析

### 4.1 哪些能力不是 PLC-FAT-Gym 的原创

| 能力 | 已有先例（证据） | 本项目的态度 |
|---|---|---|
| AI 生成 IEC 61131-3 ST 程序 | SemaPLC（`midea-ai/SemaPLC`，NLP→ST IDE）、IronPLC MCP + agent、OIP 桌面 MCP tools | **不是本项目核心卖点**；不与其竞争“让 AI 写 PLC”本身；本项目甚至可以接受其产出的候选程序作为被测输入 |
| MCP 工具封装编译/运行/检查 | IronPLC `ironplcmcp`；SemaPLC `sema-plc-tools` 16 tools；OIP desktop app MCP | 不是原创；本项目把 MCP 当协议层之一，薄封装，核心与协议解耦 |
| 基础 ST 编译/运行/VM | IronPLC、OpenPLC + matiec、Salman、OIP 内置 PLC、STruC++ | 不是原创；本项目不重复造编译器/VM，优先复用（MIT 的 IronPLC 为 V0.1 后端） |
| 确定性虚拟时钟 + 逐扫描语义 + 声明式 YAML 测试 | **Salman**（virtual clock、scan semantics、YAML tests、golden trace、JUnit XML）；IEC conformance traces（per-scan trace） | 不是本项目首创；本项目在“验收案例格式 + 跨后端 + 证据链 + 评测指标”上做工程整合与标准化，而非声称发明虚拟时钟/单元测试 |
| 变异测试 / 缺陷变异算子概念 | 自动变异生成器（14 operators；research prototype）、传统 mutation testing 文献 | 概念不是原创；本项目不主张 mutation testing 算法本身；且我们的缺陷样本**以人工审核的工业缺陷样本为主**（不是自动化随机变异）；自动变异只可作为候选池参考 |
| 虚拟调试（Virtual Commissioning）/ FAT 表格用例 | Botrail `bt.vc.TestCase`/`run_fat`（机器人 cell）；OIP 3D 虚拟调试；传统工业 FAT | 概念不是原创；本项目把 FAT 验收从重型 3D/专有栈带入**开放、轻量、无头、AI-agent-ready 的 YAML 案例库与测试质量评估** |
| MCP 协议实现 | 官方 `modelcontextprotocol/python-sdk` | 不是原创；仅使用其 SDK |

### 4.2 本项目真正要填补的工程空白（聚焦点）

1. **开放、版本化、可复现的 YAML 工业 FAT 案例基准（Scenario Benchmark）**
   - 面向 IEC 61131-3 ST 候选程序的输入/输出接口契约 + 虚拟扫描周期时间表 + 确定性断言 + 资源限制的开放案例库；跨 agent/跨模型/跨运行时复用同一验收标准。
   - 与 SemaPLC（IDE 内置 verify plan）不同：案例是与候选生成器无关的第三方基准，可像测试套件/基准集一样被外部引用、版本管理与扩展。
2. **确定性逐周期证据链（Per-scan Evidence Chain）**
   - 每次运行产出 0-based `scan`、虚拟时间 `t_ms`、冻结的输入快照、周期结束采样的输出、诊断、SHA-256 指纹；可 replay、diff、归档、复现。
   - 与 IronPLC MCP `run` 的 time-ordered trace、Salman 的 golden trace 不同：本项目统一归一化 schema + 与判定/报告/回归/证据哈希绑定；不只是“跑完有输出”。
3. **五态判定规范（PASS/FAIL/ERROR/UNSUPPORTED/INCONCLUSIVE）与“编译 PASS ≠ 功能 PASS”原则**
   - 显式防止把 compile 成功、backend 能力缺失、harness 故障、基础设施超时都混进 FAIL/PASS；支持能力协商；任何不支持必须显式 `UNSUPPORTED`。
4. **统一的 PLC Runtime Adapter Protocol + capability negotiation**
   - 定义 `capabilities/validate/compile/reset/execute/read_trace/close`；V0.1 IronPLC，V0.2 OpenPLC（进程级 GPL 隔离），V0.3 PLCSIM Advanced，V0.4 CODESYS 的扩展槽；不用绑定死某一个工具链或 MCP。
   - SemaPLC 绑定 OpenPLC Docker；Salman 只有自研 runtime；IronPLC MCP 不提供跨后端抽象。本项目做“运行时无关”的验收层。
5. **双向评测：验收测试集质量评估（Test Quality / Defect Detection Rate）**
   - 人工审核缺陷样本的分类体系：Valid Non-Equivalent Defect / Compile Error / Equivalent Mutant / Inconclusive；
   - 严格分母：`Detection Rate = Detected_Valid_Defects / Total_Valid_Non_Equivalent_Defects`，其余三类单独统计，**严禁混入分母**；
   - 现有竞品（IronPLC、SemaPLC、Salman、Botrail、OIP、conformance traces、mutation generator）均无此评估引擎；自动变异器的编译失败/等价变异噪声正好说明为何要人工审核 + 分母剥离；
   - 由此实现“评测候选 PLC 程序”与“评测验收测试集本身”的**双向质量闭环**。
6. **面向 AI Agent 的工程化隔离与安全边界**
   - 不可信 AI 生成 ST 的沙箱执行、路径穿越防护、模拟时长/扫描数/墙钟超时/轨迹大小限制、纯虚拟环境红线、不提供真实生产 PLC/现场总线/真实执行器接口；
   - 在 SemaPLC 的 GPL 隔离实践、Salman 的安全/非安全工具声明基础上，形成本项目自己的可验证、可文档化、可测试的边界（`docs/safety-boundaries.md`）。

### 4.3 一句话定位对照

- **SemaPLC**：让 AI 把自然语言变成可运行的 PLC 程序（生成 + 验证闭环的 IDE）。
- **IronPLC**：MIT 开源 IEC 61131-3 工具链 + VM + MCP（偏“编译器/运行时基础设施”）。
- **Salman**：Rust 自研确定性 ST workbench + YAML 单元测试（偏“单一运行时开发体验”）。
- **Botrail / OIP**：虚拟 commissioning / 数字孪生/3D 仿真（偏“设备与物理场景”）。
- **Conformance traces / Mutation Generator**：IEC 语言语义差分测试 / 变异生成学术原型。
- **PLC-FAT-Gym**：**面向 AI Agent 的开放工业控制程序验收与实训基础设施**——独立开放 YAML FAT 案例基准 + 确定性逐周期证据链 + 五态/跨后端适配；并首创（在调研范围内）**验收测试集质量（缺陷检出率）评估引擎**，构建双向评测。

---

## 5. 许可证与复用决策矩阵（工程结论）

| 对象 | 许可证 | 可否进入 MIT 核心依赖 | 复用策略 |
|---|---|---|---|
| IronPLC | MIT | **可** | V0.1 首选运行时；外部二进制 `ironplcc`/`ironplcvm`/`ironplcmcp` 或 pin commit 的 Rust bridge；保留 MIT 版权/许可文本 |
| OpenPLC Runtime v4 / v3 / matiec | GPL-3.0（v4 另有商业） | **不可**（不得链接/复制源码进 MIT 核心） | 仅 V0.2+ 外部独立进程/容器适配；走进程边界/REST/CLI；分发镜像/二进制时履行 GPL 源码/许可义务；`THIRD_PARTY_NOTICES` 记录 |
| SemaPLC | MIT（自身代码） | 可，但本轮**无需复用其代码** | 仅参考其 `THIRD_PARTY_NOTICES.md` 的隔离论证与其工具/benchmark 定位；不依赖其 IDE/Docker 栈 |
| Salman | Apache-2.0 | 可（保留 LICENSE/NOTICE） | 仅设计参考；不纳入 V0.1 核心依赖（pre-alpha/0 stars）；未来可作为候选 runtime 调研 |
| Open Industry Project | MIT | 可（保留 notices；第三方资产另计） | 不作为核心依赖；未来可作为 3D 展示/孪生互补；其早期 breaking API 风险 |
| Botrail | source-available（PolyForm SB/NC + commercial） | **不可** | 不复制代码/文档正文；仅吸收“TestCase/run_fat/offline-vs-online/证据 timeline/n-a 语义”等公开概念后从零实现 |
| IEC conformance traces | CC0-1.0 | 可（无版权障碍） | 可作为 Trace 格式/测试用例参考；使用其期望 trace 前必须人工复核 AI provenance 与 edition 3 未检查风险 |
| Mutation Generator | 无许可证 | **不可** | 仅参考 14 类算子类型与“变异噪声”教训；不得复制代码/README 文本入仓库 |
| MCP Python SDK | MIT | **可** | 接入层依赖 `mcp>=2.0,<3` 并按 `uv.lock` 锁定；使用 `MCPServer`（原 FastMCP）与 stdio；核心保持协议无关 |

---

## 6. 可复核证据索引（链接与关键原文）

1. IronPLC 仓库元数据/许可证：<https://github.com/ironplc/ironplc>；`compiler/Cargo.toml`（workspace license `MIT`、`unsafe_code = "deny"`）；`compiler/mcp/Cargo.toml`（bin `ironplcmcp`）；`compiler/vm-cli/Cargo.toml`（bins `ironplcvm`/`ironplcvmd`）；`compiler/ironplc-cli/Cargo.toml`（bin `ironplcc`）；`compiler/vm-variables/Cargo.toml`。
2. IronPLC MCP 工具参考：<https://www.ironplc.com/reference/mcp/tools.html>；MCP 概览/stdio：<https://www.ironplc.com/reference/mcp/overview.html>；`ironplcmcp` CLI 参考：<https://www.ironplc.com/reference/mcp/ironplcmcp.html>。
3. IronPLC run 工具文档 RST：`docs/reference/mcp/tools.rst`（raw main）；Edition 支持：<https://www.ironplc.com/reference/language/edition-support.html>；`CONFIGURATION` 文档：<https://www.ironplc.com/reference/language/pous/configuration.html>。
4. IronPLC `ironplcvm` 文档：<https://www.ironplc.com/reference/runtime/ironplcvm.html>；runtime overview：<https://www.ironplc.com/reference/runtime/overview.html>；设计文档 `specs/design/vm-cli.md`、`specs/design/vm-variable-access.md`（status implemented, 2026-12-04）、`specs/design/vm-run-task.md`（status proposed, 2026-12-12）、`specs/design/runtime-execution-model.md`。
5. IronPLC issue #1613（单 PROGRAM 限制，open）：<https://github.com/ironplc/ironplc/issues/1613>；正文：“compiler and VM run exactly one PROGRAM per container... rejected at code generation with P9999 (not implemented)”。
6. OpenPLC_v3：<https://github.com/thiagoralves/OpenPLC_v3>；README 顶部 EOL 警告；源码 `webserver/scripts/compile_program.sh`（`./iec2c -f -l -p -r -R -a ...`）、`webserver/core/main.cpp`（`while(run_openplc)` 主循环、`bufferLock`、`sleep_until`、`OPLC_CYCLE`）、`webserver/core/ladder.h`（I/O buffer pointers）、`webserver/core/modbus.cpp`（`mapUnusedIO`、`MB_FC_DEBUG_SET 0x42`）、`webserver/core/interactive_server.cpp`（`inet_addr("127.0.0.1")`、`listen`；启动 Modbus 线程）；本地 clone commit `b5d41356dab4aeadca0dd7ca64ba542f870b595d`。
7. OpenPLC Runtime v4：<https://github.com/Autonomy-Logic/openplc-runtime>；README（双进程架构、HTTPS 8443 REST、SCHED_FIFO、WebSocket debug、JWT/TLS、dual licensing GPLv3/commercial、STruC++ pipeline）；`LICENSE` GPLv3。
8. matiec：<https://github.com/beremiz/matiec>（GPL-3.0，stars 121，pushed 2026-11-22）；SemaPLC `THIRD_PARTY_NOTICES.md` 记载 `(iec2c, iec2iec) GPL-3.0 -> C compiler; called via docker exec` 与 matiec runtime-library exception；OpenPLC_v3 调用 `iec2c` 见编译脚本。
9. SemaPLC：<https://github.com/midea-ai/SemaPLC>；README 全文（架构、`sema-plc-tools` 16 tools、verify behavior、license 段、arXiv 引用）；`sema-plc-tools/README.md`（CLI/tool 表、555 unit tests）；`THIRD_PARTY_NOTICES.md`（GPL/LGPL components、mere aggregation、Docker redistribution obligations）；最新 commit `fea1b87`（2026-10-20）。
10. Salman：<https://github.com/celikgo/salman>；README（Pre-alpha 警告、Quick start、What this is NOT、安全边界、Edition 3 目标、示例扫描/虚拟时间数据）；`docs/STATUS.md`（capability registry；Determinism/Diagnostics/Interchange/Language/Protocols/Runtime/Safety/Testing）；`LICENSE` Apache-2.0。
11. Open Industry Project：<https://github.com/Open-Industry-Project/Open-Industry-Project>；README（Features、早期开发警告、Project tests、MCP tools、MIT license）。
12. Botrail：<https://botrail.github.io/botrail/guides/virtual-commissioning/>（虚拟调试指南：exchange/Session/links/FAT TestCase/run_fat/expectations）；<https://github.com/botrail/botrail>；`docs/license.md`（PolyForm 双许可声明与商业许可）；`https://pypi.org/pypi/botrail/json`（0.15.0，Python ≥3.9）。
13. IEC 61131-3 Conformance Traces：<https://s-celles.github.io/iec61131-conformance/>（117 tests / 99 conformant / 8 runtimes 通过数、provenance 与 CoI 声明、数据 commit 9d75d9b）；<https://github.com/s-celles/iec61131-conformance>（CC0-1.0）。
14. Mutation Generator：<https://github.com/mkabir13/IEC61131-3_ST_SCL_Mutation_Generator>；README（14 operators、MATIEC→GCC→GCOV、Scope and limitations、Add a LICENSE）；GitHub API license=null；raw LICENSE 404。
15. MCP Python SDK：<https://github.com/modelcontextprotocol/python-sdk>（README：MCPServer、`@mcp.tool()`、in-memory Client、MIT）；<https://py.sdk.modelcontextprotocol.io/get-started/>；<https://py.sdk.modelcontextprotocol.io/servers/tools/>；<https://py.sdk.modelcontextprotocol.io/run/>；<https://py.sdk.modelcontextprotocol.io/get-started/testing/>；`docs/whats-new.md`（v2 `FastMCP` → `MCPServer`、Client、low-level Server 重建）；docs `servers/index.md` 等（raw main）。

---

## 7. 对架构与后续版本的输入结论

1. **V0.1 后端选 IronPLC（MIT）**；先通过 `ironplcmcp`/`ironplcvm` 外部进程集成，明确 capability 协商：`run` 无逐扫描外部刺激参数；若需要真实逐周期外部输入，按 `docs/architecture.md` 的 Adapter Protocol 记 `UNSUPPORTED` 或实现 Rust 变量级 sidecar（`ironplc-vm-variables`）并单独标注。
2. **开放 YAML 案例库与五态/证据链/测试质量引擎是差异化核心**；不要重复造编译器/MCP/基础运行时。
3. **许可证纪律**：MIT 核心只依赖 MIT/Apache/CC0 兼容材料；GPL 工具（OpenPLC、matiec）只允许 V0.2+ 通过外部独立进程/容器适配；Botrail（source-available）与 Mutation Generator（无许可证）代码禁止复制入仓库。
4. **测试质量指标的严谨性**：人工审核缺陷样本 + 四类分类 + 分母剥离是区别于自动变异工具的核心工程价值；案例/缺陷语料必须有审签与 provenance 字段（参考 conformance traces 的 provenance 教训）。
5. **架构文档与安全边界**：见同目录 `docs/architecture.md` 与 `docs/safety-boundaries.md`；本调研的许可证/技术约束已写入这两份文档作为设计前提。
