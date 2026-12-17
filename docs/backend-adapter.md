# IronPLC 后端适配层实测文档（Backend Adapter）

> 维护：PLC-FAT-Gym 维护者；后端适配层实测记录
> 实测工具链：**IronPLC v0.241.0**（官方 GitHub Release `v0.241.0`，Windows x86_64）
> 实测日期：2026-12-16
> 对应代码：`src/plc_fat_gym/backends/`、`tests/integration/test_ironplc_backend.py`

本文所有“Observed / 实测”结论均来自本机对 `.tools/ironplc/bin/` 下真实二进制的实际运行（`ironplcc.exe`、`ironplcvm.exe`、`ironplcmcp.exe`、`ironplcvmd.exe`）；没有 Python 假解释器、没有 Mock 结果。未实测的项均明确标注 `NOT VERIFIED`。

---

## 1. 真实 IronPLC 部署（`.tools/ironplc/`）

### 1.1 来源与校验

- Release：`https://github.com/ironplc/ironplc/releases/tag/v0.241.0`
- 下载资产：`ironplcc-x86_64-windows.exe`（8,393,370 字节）、`ironplcc-x86_64-windows.exe.sha256`、`ironplc-vscode-extension.vsix`（仅 VS Code 扩展，不含原生二进制，已核对为 ZIP 内容仅 JS/语法资源）。
- 校验注意：Release 的 `.sha256` 文件实际内容是 **SHA-512**（128 位十六进制），与 `Get-FileHash -Algorithm SHA512` 一致：
  `018a77942aa4975e07164b18b44f50505ebdc8bb6eebeb0f78ef9339b69eaadb46b993e10367ea32284908d275e8eb48a9aeffb5263551957191d154df0190dd`。
- `ironplcc-x86_64-windows.exe` 是 **NSIS 3.12 安装器**（`RequestExecutionLevel user`，无需管理员，默认装到 `%LOCALAPPDATA%\Programs\IronPLC Compiler`）。
  - **坑**：不要不带参数运行该 `.exe` —— 它会启动 GUI 安装向导并一直挂起（无头环境会超时残留进程）。
  - 正确做法（已实测，exit code 0，无需 UAC）：

```powershell
# 项目根目录下
New-Item -ItemType Directory -Force -Path .tools/ironplc/downloads, .tools/ironplc/bin | Out-Null
curl.exe -sL -o .tools/ironplc/downloads/ironplcc-x86_64-windows.exe `
  "https://github.com/ironplc/ironplc/releases/download/v0.241.0/ironplcc-x86_64-windows.exe"
# 校验发布资产：v0.241.0 的 .sha256 文件实际给出 SHA-512（128 位十六进制）
$expected = "018A77942AA4975E07164B18B44F50505EBDC8BB6EEBEB0F78EF9339B69EAADB46B993E10367EA32284908D275E8EB48A9AEFFB5263551957191D154DF0190DD"
$actual = (Get-FileHash .tools/ironplc/downloads/ironplcc-x86_64-windows.exe -Algorithm SHA512).Hash
if ($actual -ne $expected) { throw "IronPLC Windows asset SHA-512 mismatch: $actual" }
# 静默安装到项目内隔离目录（NSIS 要求 /D= 放在最后且不要加引号）
$installDir = Join-Path (Get-Location) ".tools\ironplc"
Start-Process -FilePath (Resolve-Path .tools/ironplc/downloads/ironplcc-x86_64-windows.exe) `
  -ArgumentList "/S /D=$installDir" -Wait
```

发布资产与校验说明：`ironplcc-x86_64-windows.exe` 为 8,393,370 字节；同目录的
`ironplcc-x86_64-windows.exe.sha256` 内容为上述 SHA-512 摘要（本机
`Get-FileHash -Algorithm SHA512` 实测一致，2026-12-16）。Linux musl tar 包使用发布
资产 SHA-256（`7339d862d137def67c401647236cd4417557ee8c19f0891f5ce7faaab33c6449`），
Docker 与 CI 均按此校验；Windows CI 与 README 安装步骤同样校验 SHA-512。若上游替换
了发布资产或摘要文件，必须重新下载、复算并更新所有固定摘要。

### 1.2 安装产物（实测）

```
.tools/ironplc/
├─ bin/
│  ├─ ironplcc.exe    11,821,056 bytes   编译器（check / compile / echo / tokenize / lsp / dialects / version）
│  ├─ ironplcvm.exe    1,073,152 bytes   字节码虚拟机 CLI（run / benchmark / version）
│  ├─ ironplcmcp.exe  12,954,624 bytes   MCP stdio JSON-RPC 服务器（check / compile / run / symbols / project_io ...）
│  ├─ ironplcvmd.exe     539,136 bytes   DAP 调试服务器（无 setVariable / pause / evaluate）
│  └─ resources/libs/                   兼容库 Tc2_BuiltIns / Tc2_Math / Tc2_System / Tc2_Utilities
├─ examples/getting_started.st
├─ bom.cdx.json / LICENSE / Uninstall.exe
└─ downloads/                           原始下载件（含 vsix 与 sha256）
```

实测版本输出：

```
> .tools\ironplc\bin\ironplcc.exe version
ironplcc version 0.241.0
> .tools\ironplc\bin\ironplcvm.exe version
ironplcvm version 0.241.0
> .tools\ironplc\bin\ironplcc.exe --help
Usage: ironplcc.exe [OPTIONS] <COMMAND>   (check / compile / echo / tokenize / lsp / dialects / version)

> .tools\ironplc\bin\ironplcvm.exe --help
Usage: ironplcvm.exe [OPTIONS] <COMMAND>  (run / benchmark / version)
run 选项: --dump-vars [<DUMP_VARS>]  --scans <SCANS>
```

### 1.3 后发现顺序（代码 `discover_ironplc`）

1. 显式参数 `IronPLCBackend(ironplc_dir=...)` / 环境变量 `PLC_FAT_GYM_IRONPLC_DIR`（可指向安装根或 `bin/`）
2. 项目根 `.tools/ironplc/` 与 `.tools/ironplc/bin/`
3. 系统 `PATH` 中的 `ironplcc`
4. `%LOCALAPPDATA%\Programs\IronPLC Compiler\bin`、`%LOCALAPPDATA%\Programs\IronPLC\bin`
5. `%ProgramFiles%` 下的 `IronPLC Compiler` / `IronPLC`

`backend_version` 为对真实 `ironplcc version` 子进程探测出的版本号（本机 `"0.241.0"`）；找不到可执行文件时为 `"unavailable"` 且 `available=False`。
方言可用参数 `IronPLCBackend(dialect=...)` 或环境变量 `PLC_FAT_GYM_DIALECT` 指定，默认 `iec61131-3-ed2`。

---

## 2. 7 项核心能力实测结论

| # | 能力 | 结论 | 实测证据（Observed） |
|---|---|---|---|
| 1 | 编译真实 IEC 61131-3 ST | ✅ `supports_validation` / `supports_compilation` | `ironplcmcp` `check` 走完语法+语义分析；`compile` 产出真实 `.iplc` 字节码容器（`container_id` + `include_bytes=true` 拿到 base64）。实测通过：`PROGRAM` + `CONFIGURATION`/`RESOURCE`/`TASK(INTERVAL:=T#100ms,PRIORITY:=1)`、`FUNCTION_BLOCK`、`FUNCTION`、`VAR_INPUT`/`VAR_OUTPUT`/`VAR`/`VAR_IN_OUT`/`VAR_TEMP`、25 种基本类型（见 §5.1）、10 个标准功能块（见 §5.2）、5 种方言（`iec61131-3-ed2` 默认 / `iec61131-3-ed3` / `rusty` / `codesys` / `twincat`）。非法语法返回 `P0002`、类型错误返回 `P4035`，行号列号与原文件一致。 |
| 2 | 运行真实软件 PLC 虚拟机 | ✅ 真实 VM | 执行通过 `ironplcmcp run`（内部即真实的 IronPLC VM：`Vm::load().start().run_round()`）；`ironplcvm run --scans k --dump-vars` 也实测可用，但它用**真实墙钟**并按调度轮次计数，且只能导出**最终**变量值。逐周期轨迹改走 MCP `run`。 |
| 3 | 明确的扫描周期 + 虚拟时间推进 | ✅ `supports_explicit_scan_interval` / `supports_simulated_time` | MCP `run` 的 `duration_ms` 与 `freewheeling_interval_ms` 在**模拟时间**中运行（不 sleep、不读真实时钟）：`duration_ms=200, interval=10` → 恰好 20 行，`time_ms = 0,10,...,190`，墙钟耗时 **0.008 s**。`TON(IN:=Running, PT:=T#50ms)` 在 `IN` 于 scan 2 变 TRUE 后，`ET` 每扫描 +10 ms（T#0ms→T#10ms→…→T#40ms→T#50ms），**Q 恰好在 scan 7（第 5 个 10 ms 扫描）置 TRUE**；`Stop` 在 scan 30 清零 `Running` 后同扫描 `ET=0,Q=FALSE`。 |
| 4 | 指定扫描周期的确定性逐周期输入激励 | ✅ `supports_deterministic_stimulus`，`stimulus_mode="compiled_iec_harness"` | 原生 CLI/MCP `run` **没有**外部逐周期注入参数：MCP `run` 的 `stimuli` 字段被服务器明确拒绝（"`stimuli` are not yet implemented"），`ironplcvmd` 明确拒绝 `setVariable`/`pause`/`evaluate`/`restart`。因此采用**编译型 IEC 61131-3 确定性激励测试台**（§3），完全运行在真实 IronPLC 编译器 + VM 内。电机自锁、TON、R_TRIG+CTU 用例逐周期输出全部符合预期。 |
| 5 | 程序状态跨扫描周期连续 | ✅ `supports_continuous_state` | 自锁 `Run` 跨 20 扫描保持；`TON.ET` 跨扫描累积（每 10 ms 扫描 +10 ms，饱和 50 ms 保持）；`CTU.CV` 跨扫描累加 0→1→2→3→4→5，`RESET` 后清零；`R_TRIG.Q` 只在上升沿扫描为 TRUE。 |
| 6 | 逐周期读取并类型还原 I/O | ✅ `supports_per_scan_trace` | MCP `run` 每次扫描后快照，返回 `trace[{time_ms, task, variables{...}}]`。适配层按 `IOVarSpec.var_type` 精确还原：`BOOL`→Python `bool`；`INT/DINT/CV` 等→`int`；`REAL/LREAL`→`float`（含 `NaN/Infinity` 字符串处理）；`TIME` 的 IEC 字面量（如 `"T#50ms"`）→**整数毫秒** `50`；`BYTE/WORD/DWORD`→`int`（16# 十六进制字面量解析）；`STRING`→`str`。 |
| 7 | 相同初始状态与输入序列 100% 确定性 | ✅ | 模拟时间 + 每次 `execute()` 都从新编译容器重新开始：`execute → reset → execute` 全 40 行 `ScanTraceRow.model_dump()` 逐字段完全相同；另起全新 `IronPLCBackend()` 进程（全新 MCP 会话/VM）复现的 trace 也逐字段完全相同。 |

### 2.1 诚实标记的边界（`capabilities()` 中的 `unsupported_features`）

- `supports_interactive_step_ipc = False`：IronPLC 不支持运行中外部进程实时单步内存注入/闭环 IPC。（`ironplcmcp run` 拒绝 `stimuli`；`ironplcvmd` 拒绝 `setVariable/pause/evaluate/restart`；原生 `ironplcvm run` 只能连续运行或 `--scans` 后导出最终变量。）
- `ironplcmcp run` 资源上限（默认值，`limits` 只能收紧不能放宽）：
  - 最多 **1000 条 trace 样本 / 次 `execute()`**（每个扫描一行 → 即 `total_scans ≤ 1000`）
  - 最多 **64 个被跟踪变量 / 次**（适配层把 internals 上限压到 16 个并在预算不够时自动放弃）
  - 最多 **60000 ms 模拟时长**（`total_scans * scan_interval_ms ≤ 60000`）
  - 最多 **5000 ms 墙钟**（单次 run）
  超过时 `execute()` 返回 `status="UNSUPPORTED"` + `IRONPLC_LIMIT_SCANS` / `IRONPLC_LIMIT_DURATION` / `IRONPLC_LIMIT_VARIABLES` 诊断（不会悄悄截断）。
- **FUNCTION_BLOCK 候选内部的 FB 实例调用**（例如在 `FUNCTION_BLOCK` 里声明 `TON`/`CTU`/`R_TRIG`）在 IronPLC 0.241.0 codegen 直接报 `P9999`（`compile_stmt.rs#L478` "not implemented"）。带状态定时器/计数器的候选请一律写成 **`PROGRAM Main`**；`FUNCTION_BLOCK` 候选只支持纯逻辑 FB（无内部 FB 实例）。
- **跨程序层级变量访问**（如 `main_inst.Start := TRUE;`）不支持，报 `P4007 variable not defined`。
- **复合 TIME 字面量** `T#1s500ms` 被 IronPLC 解析器拒绝（`P0002`）；请用单单位写法 `T#1500ms`（或 `T#1s`）。
- 严格 ed2 方言默认不启用：C 风格注释 `//` `/* */`、顶层 `VAR_GLOBAL`、`REF_TO`/`POINTER TO`、`EXTENDS/IMPLEMENTS`/`METHOD`、`LTIME/LDATE/LTOD/LDT` 长时类型、`AND_THEN/OR_ELSE` 等（需要 `--dialect iec61131-3-ed3` 或 `rusty`/`codesys`/`twincat` 或对应 `allow-*` 开关；适配层 `IronPLCBackend(dialect=...)` 可切换）。
- 原生 `ironplcvm run --scans N` 使用墙钟并按轮次休眠，无法用于快速确定性逐周期 trace（本适配层不使用它做执行）。

---

## 3. 确定性激励注入实现原理（Compiled IEC 61131-3 Deterministic Stimulus Harness）

### 3.1 为什么不用原生接口

- `ironplcmcp` 的 `compile` + `run` 是 **批量调用**（`run` 一次请求内跑完整个 `duration_ms` 并返回完整 trace），无法在两次扫描之间由外部进程改写 VM 内存。
- MCP `run` 的 `stimuli` 字段在 v0.241.0 明确返回校验错误（Phase 11 未实现）。
- `ironplcvmd` 的 DAP 只读调试、明确拒绝 `setVariable`。
- 因此按任务书指定的 “Compiled IEC 61131-3 Deterministic Stimulus Harness” 路线：**把候选 PROGRAM 与自动生成的周期激励驱动一起送进真实 IronPLC 编译器与 VM**。

### 3.2 对候选 `PROGRAM Main` 的变换（核心控制逻辑零改动）

`execute()` 在内存里生成组合源码（候选源文件本身原样保存在 `CompiledProgram.source_code`，不改磁盘原文件）：

1. **屏蔽 CONFIGURATION**：把候选源码里所有顶层 `CONFIGURATION ... END_CONFIGURATION` 区间替换为等长空白（保留换行与偏移），使编译器为 PROGRAM 合成一个 **freewheeling task**。这样 `scan_interval_ms` 由每次 `execute()` 通过 MCP `run.freewheeling_interval_ms` 动态决定，而不是被候选 `TASK(INTERVAL:=...)` 钉死。
2. **插入扫描计数器与激励**：在被选中的 PROGRAM 声明区之后、**第一条可执行语句之前**插入：
   ```iecst
   VAR
       __fatgym_scan : DINT := 0;
   END_VAR
   (* PLC-FAT-Gym auto-generated deterministic stimulus harness: begin *)
   <inputs initial 赋值，如 Start := FALSE;>
   <按扫描号升序的激励：
   IF __fatgym_scan = 2 THEN
       Start := TRUE;
   END_IF;>
   ```
3. **插入扫描末递增**：在 `END_PROGRAM` 之前插入：
   ```iecst
   __fatgym_scan := __fatgym_scan + 1;
   ```
4. 组合源码交给真实 `ironplcmcp` `compile` 得到 `container_id`，再 `run`（`duration_ms = total_scans * scan_interval_ms`，`freewheeling_interval_ms = scan_interval_ms`，`variables = 轨迹变量列表`）。

**语义保证（与要求一致）**：

- 扫描 `k` 开始时先执行 `IF __fatgym_scan = k` 赋值 → **输入在该扫描的候选逻辑执行前生效**；
- 没有新事件时输入变量**保持上一次的值**（变量就在 PROGRAM 里，天然持久）；
- 候选逻辑（未改动的原始语句序列）随后运行；
- 末尾 `__fatgym_scan += 1`，MCP `run` 在 **每个调度轮结束时** 快照全部跟踪变量 → **输出在扫描结束时采样**。
- 追踪的输入变量用候选 PROGRAM 自身的 `VAR_INPUT`（或 `VAR`），输出用 `VAR_OUTPUT`/`VAR`；canonical 名为 `<ProgramName>.<var>`（如 `Main.Motor`）。
- 候选源码里若有 `PROGRAM Main` 之外的 `FUNCTION_BLOCK`/`FUNCTION`/`TYPE` 辅助声明，全部原样保留并一起编译。

### 3.3 候选 `FUNCTION_BLOCK` 候选（纯逻辑 FB）

当源码没有 `PROGRAM`、只有 `FUNCTION_BLOCK`（选中规则：名为 `Main` 优先，否则唯一 FB）时，自动追加一个包装 `PROGRAM __FatGymHarness`：

```iecst
PROGRAM __FatGymHarness
VAR
    __fatgym_scan : DINT := 0;
    __in_<Key> : <FB 声明类型>;   (* 若 FB 声明有初值则沿用为默认 *)
    __out_<Key> : <FB 声明类型>;
    fb : <FBName>;
END_VAR
    (* initial / stimulus IF 对 __in_<Key> 赋值 *)
    fb.<intputDecl> := __in_<Key>;
    fb();
    __out_<Key> := fb.<outputDecl>;
    __fatgym_scan := __fatgym_scan + 1;
END_PROGRAM
```

已实测：纯逻辑 FB（自锁逻辑）通过包装执行正确。带内部 FB 实例（TON 等）的 FB 会触发 IronPLC codegen `P9999`（限制见 §2.1），此时 `compile()` 返回 `ok=False` 且诊断行号映射回原始 FB 行。

### 3.4 激励事件模型（`StimulusEvent`）

- `scan`：**0 起始**扫描索引（`0 .. total_scans-1`）；负值 → `COMPILE_ERROR` + `FAT_STIM_SCAN`。
- `set_values: dict[str, Any]`：键必须在 `ExecutionRequest.inputs` 的 schema 内，否则 `FAT_STIM_UNKNOWN`。
- 事件按 `scan` 升序应用；同一 `scan` 内按列表与 dict 顺序应用（后写覆盖先写）。
- `IOVarSpec.initial`（针对 inputs）**只在 scan 0 的逻辑执行前赋值一次**（`IF __fatgym_scan = 0 THEN ... END_IF;`），后续扫描绝不会被重新写回初始值；`scan=0` 的 `StimulusEvent` 在其后执行，因此可覆盖 `initial`。之后输入保持上一次的值，直到出现新的 `StimulusEvent`。
- 值会持久保存，直到被后续事件修改（候选逻辑若自己改写输入变量，也会被保留）。
- `scan ≥ total_scans` 的事件永远不会触发（编译进去但循环不会到），无副作用。

### 3.5 诊断行号映射

组合源码相对原源码有插入行，适配层用 `_SourceMap`（区段偏移映射）把 IronPLC 诊断的 `start` 字符偏移映射回**原始源码**再算 `line/column`。实测：

- 原始语法错误 `x := ;`（原文件第 5 行）→ `Diagnostic(code="P0002", line=5, column=10, severity="error")`
- 类型错误 `x := b;`（原文件第 6 行）→ `Diagnostic(code="P4035", line=6, column=10)`
- FB+TON 的 `P9999` → 映射回 FB 内 `t(IN := A, PT := T#20ms);` 的原始行号 12
- 如果错误出在注入的 harness 行（正常不会发生）→ `line=None`。

> 编译器对少数语义错误有时返回 `start=0,end=0,file=""`（无位置信息），此时适配层返回 `line=None` 而不伪造行号。

---

## 4. 统一适配层 API

### 4.1 导入

```python
from plc_fat_gym.backends import (
    get_backend, list_backends,
    BackendAdapter, BackendCapabilities, BackendExecutionResult, CompiledProgram,
    Diagnostic, ExecutionRequest, IODirection, IOVarSpec, ScanTraceRow,
    StimulusEvent, StimulusMode, ValidationResult,
)
```

- `get_backend(name="ironplc") -> BackendAdapter`：返回全新适配器实例（未知名字抛 `ValueError`）。
- `list_backends() -> list[BackendCapabilities]`：探测并返回所有已注册后端的真实能力描述。
- `with get_backend() as backend:` 自动 `close()`（结束 MCP 子进程、清理隔离临时目录）。

### 4.2 `BackendAdapter` 7 个核心方法语义

| 方法 | 行为（IronPLC 实现） |
|---|---|
| `capabilities() -> BackendCapabilities` | 返回 §2 的实测能力表（含真实 `backend_version`、`binary_paths`、`stimulus_mode`、`unsupported_features`、`notes`）。 |
| `validate(source_code, inputs=None, outputs=None) -> ValidationResult` | 先对原始候选源码调用真实 `ironplcmcp check`（语法+全语义分析，原始行号）；若通过且提供了 IO schema，再对组合后的激励测试台源码做第二次真实 `check`（并做 schema 声明/方向/类型一致性预检：`FAT_IO_UNDECLARED` / `FAT_IO_DIRECTION` / `FAT_IO_TYPE_MISMATCH` / `FAT_IO_TYPE_UNSUPPORTED` / `FAT_IO_LITERAL`）。返回全部 `diagnostics`。 |
| `compile(source_code, program_id="candidate", inputs=None, outputs=None) -> CompiledProgram` | 用真实 `ironplcmcp compile` 编译组合测试台源码（`include_bytes=true`）。`ok=True` 时含 `artifact_path`（真实 `.iplc` 字节码容器文件，写入隔离临时目录）、`container_id`、`source_sha256`、`program_name`、`metadata`（`composed_source`、`scan_var`、IO canonical 映射、tasks/programs 信息等）。`ok=False` 时 `diagnostics` 映射回原源码行号。 |
| `reset() -> None` | 清空 `read_trace()` 的上次轨迹并释放 MCP 会话里已缓存的编译容器。下一次 `execute()` 总是全新 VM 状态（语义等价于冷启动 PLC）。 |
| `execute(compiled, request) -> BackendExecutionResult` | ①重建带 `request.stimulus` 的激励组合源码 → ②真实 `compile` → ③真实 `run`（模拟时间、`freewheeling_interval_ms=request.scan_interval_ms`、`duration_ms=total_scans*scan_interval_ms`、`trace.mode=every_cycle`）→ ④按类型还原为 `list[ScanTraceRow]` → ⑤`container_drop` 释放容器。 |
| `read_trace(start_scan=0, end_scan=None) -> list[ScanTraceRow]` | 返回**最近一次 execute** 的副本；**半开区间 `[start_scan, end_scan)`**，`end_scan=None` 表示到结尾；`end<=start` 返回 `[]`。 |
| `close() -> None` | 幂等：杀掉 MCP 子进程、清理所有临时目录（工作目录与 `.iplc` 产物）。 |

### 4.3 数据模型（`base.py`）

- `IOVarSpec(name: str, var_type: str, initial: bool|int|float|str|None=None)`
  - `var_type` 支持 §5.1 基本类型；要求与候选声明类型**一致**（忽略大小写/空白；`STRING[16]` 归一为 `STRING`）。
  - `initial` 用于 inputs：在 scan 0 逻辑执行前写入该值（不提供则保留候选源码声明初值 / 类型默认值）。
- `StimulusEvent(scan: int, set_values: dict[str, Any])`
- `ExecutionRequest(scan_interval_ms: int = 10, total_scans: int, inputs: dict[str, IOVarSpec], outputs: dict[str, IOVarSpec], stimulus: list[StimulusEvent] = [], seed: int = 42, timeout_seconds: float = 15.0)`
  - 当前后端不用 `seed`（VM 与编译器完全确定性）；`timeout_seconds` 用于收紧 MCP run 的 `max_wall_clock_ms`（`min(5000, timeout_seconds*1000)`）与客户端等待超时。
  - `total_scans=0` → 直接 `status="OK", completed_scans=0, trace=[]`。
- `ScanTraceRow(scan, timestamp_ms, inputs: dict, outputs: dict, internals: dict = {})`
  - `scan` 0..N-1；`timestamp_ms = scan * scan_interval_ms`（模拟时间）。
  - `inputs`：该扫描生效的输入值（按 schema key 索引，类型已还原）。
  - `outputs`：该扫描**结束**时输出变量值（类型已还原）。
  - `internals`：候选 PROGRAM 里 **普通 `VAR` 块的基本类型变量**（不含已列在 inputs/outputs 中的变量、不含 harness 的 scan 变量），最多 16 个，声明顺序；`FUNCTION_BLOCK` 包装候选无 internals。
- `BackendExecutionResult(status, termination_reason, backend_name, backend_version, scan_interval_ms, completed_scans, trace, diagnostics)`
  - `status ∈ {"OK","COMPILE_ERROR","RUNTIME_ERROR","TIMEOUT","UNSUPPORTED"}`。
  - 规则：MCP run `ok=true` 且 `terminated_reason=="completed"` → `OK`；`wall_clock` → `TIMEOUT`；`error`（VM trap）/`fuel`/`sample_cap`/`duration` → `RUNTIME_ERROR`（诊断带服务器原始信息）；客户端等待超时 → `TIMEOUT`；编译失败/激励/schema 错误 → `COMPILE_ERROR`；超过资源上限或工具链缺失 → `UNSUPPORTED`。
  - `completed_scans`：来自 `summary.completed_cycles` 的合计（正常完成时等于 `len(trace)` 且等于 `total_scans`）。
  - `termination_reason`：正常为 `"completed"`；其余为服务器原始终止原因（`"error"`、`"wall_clock"`、…）或适配层原因（`"compile_failed"`、`"compile_error"`、`"harness_error"`、`"scan_limit_exceeded"`、`"timeout"` 等）。
- `ValidationResult(ok, backend_name, backend_version, diagnostics)`；`CompiledProgram(...)` 字段见 `base.py`；`Diagnostic(severity, message, code, line, column)`。

### 4.4 完整调用示例

```python
from plc_fat_gym.backends import get_backend, IOVarSpec, StimulusEvent, ExecutionRequest

ST = """
PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop : BOOL;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
    END_VAR
    VAR
        Run : BOOL;
    END_VAR

    IF Start THEN Run := TRUE; END_IF;
    IF Stop  THEN Run := FALSE; END_IF;
    Motor := Run;
END_PROGRAM
"""

inputs  = {"Start": IOVarSpec(name="Start", var_type="BOOL"),
           "Stop":  IOVarSpec(name="Stop",  var_type="BOOL")}
outputs = {"Motor": IOVarSpec(name="Motor", var_type="BOOL")}

with get_backend("ironplc") as backend:            # 真实 IronPLC 0.241.0
    v = backend.validate(ST, inputs, outputs)       # ok=True
    c = backend.compile(ST, "motor", inputs, outputs)  # ok=True, artifact_path=...iplc
    req = ExecutionRequest(
        scan_interval_ms=10, total_scans=20, inputs=inputs, outputs=outputs,
        stimulus=[
            StimulusEvent(scan=2,  set_values={"Start": True}),
            StimulusEvent(scan=4,  set_values={"Start": False}),
            StimulusEvent(scan=10, set_values={"Stop": True}),
            StimulusEvent(scan=12, set_values={"Stop": False}),
        ],
    )
    res = backend.execute(c, req)
    assert res.status == "OK" and res.completed_scans == 20
    rows = backend.read_trace(start_scan=2, end_scan=8)   # half-open: scans 2..7
    print([(r.scan, r.outputs["Motor"]) for r in rows])
```

---

## 5. IronPLC 兼容 ST 编程规范速查表（案例/缺陷样本编写必读）

### 5.1 支持的基本类型（实测 `ironplcc check/compile`，默认 `iec61131-3-ed2`）

`BOOL`, `SINT`, `INT`, `DINT`, `LINT`, `USINT`, `UINT`, `UDINT`, `ULINT`, `REAL`, `LREAL`, `BYTE`, `WORD`, `DWORD`, `LWORD`, `TIME`, `DATE`, `TIME_OF_DAY`, `DATE_AND_TIME`, `STRING`, `WSTRING`。
长时类型 `LTIME`, `LDATE`, `LTIME_OF_DAY`, `LDATE_AND_TIME` 仅在 `--dialect iec61131-3-ed3`（或 `--allow-long-time-types`）下可用。

- TIME 字面量必须是**单单位**：`T#50ms`、`T#1500ms`、`T#2s`、`T#1m` 可以；`T#1s500ms` 报 `P0002`。
- `STRING` 字面量用单引号 `'text'`；`WSTRING` 用双引号 `"text"`。
- 位串可写 `16#ABCD`、`2#1010`、`8#17`。
- 初值与实参按严格类型匹配（`x : INT; x := b;`（b: BOOL）报 `P4035`；不同整数宽度之间的隐式提升/截断行为请直接用 `INT_TO_*` 显式转换验证，不要赌隐式规则）。

### 5.2 标准功能块（实测可 `check` + `compile`；TON/CTU/R_TRIG 还实测运行）

| FB | 输入（命名参数） | 输出（实例成员） | 备注 |
|---|---|---|---|
| `TON` | `IN : BOOL`, `PT : TIME` | `Q : BOOL`, `ET : TIME` | 实测：`PT=T#50ms`、10 ms 扫描、`IN` 在 scan 2 变 TRUE → `ET` 0,10,20,…,50；`Q` 在 scan 7（第 5 个扫描）置 TRUE 并保持；`IN=FALSE` 当扫描 `ET=0,Q=FALSE` |
| `TOF` | `IN : BOOL`, `PT : TIME` | `Q : BOOL`, `ET : TIME` | 编译通过；运行未单独实测 |
| `TP` | `IN : BOOL`, `PT : TIME` | `Q : BOOL`, `ET : TIME` | 编译通过；运行未单独实测 |
| `CTU` | `CU : BOOL`, `R : BOOL`, `PV : INT`（`PV` 缺省 0） | `CV : INT`, `Q : BOOL` | 实测：只有上升沿扫描 `CV+1`；`CV ≥ PV` 时 `Q=TRUE`；`R=TRUE` 当扫描清零 |
| `CTD` | `CD : BOOL`, `LD : BOOL`, `PV : INT` | `CV : INT`, `Q : BOOL` | 编译通过；输出名未见异常（若报 “Unknown field” 用 `ironplcc echo --types` 核对） |
| `CTUD` | `CU, CD, R, LD : BOOL`, `PV : INT` | `QU : BOOL`, `QD : BOOL`, `CV : INT` | ⚠ 没有 `Q` 字段（实测 `c_ud.Q` 报 `Unknown field 'Q'`）；编译用 `QU/QD/CV` 通过 |
| `R_TRIG` | `CLK : BOOL` | `Q : BOOL` | 实测：`Rising` 仅在 CLK 上升沿扫描为 TRUE（间隔单扫描脉冲可靠计数） |
| `F_TRIG` | `CLK : BOOL` | `Q : BOOL` | 编译通过；运行未单独实测（注意默认 ed2 策略首次调用 CLK=FALSE 的行为） |
| `RS` | `S : BOOL`, `R1 : BOOL` | `Q1 : BOOL` | 编译通过；输入名 `S/R1` 正确（写错字段名 codegen 报 P9999 “Unknown field”） |
| `SR` | `S1 : BOOL`, `R : BOOL` | `Q1 : BOOL` | 编译通过；输入名 `S1/R` |

标准 FB 调用语法（**必须**用命名参数 + 实例调用，输出用 `实例.输出` 读取）：

```iecst
tOn(IN := Running, PT := T#50ms);
RunLamp := tOn.Q;
Elapsed := tOn.ET;

r(CLK := CLK);
c(CU := r.Q, R := RESET, PV := PV);
CV := c.CV;
```

**重要**：`VAR` 里声明的 FB 实例（`tOn : TON;`）必须在 **PROGRAM** 的声明区里声明与调用；放进用户 `FUNCTION_BLOCK` 里会触发 codegen `P9999`（§2.1）。不要对 FB 实例做字段赋值（`tOn.IN := ...` 在 codegen 报 “not a structure” 类错误）——用命名参数调用语句；纯逻辑用户 FB 实例在 PROGRAM 里可以用 `fb.X := ...` 或 `fb(X := ...)` 方式（均已实测编译通过）。

### 5.3 候选程序模板（推荐直接复制）

```iecst
PROGRAM Main
    VAR_INPUT
        Start : BOOL;
        Stop  : BOOL;
        Setpoint : REAL;
        Delay : TIME;
    END_VAR
    VAR_OUTPUT
        Motor : BOOL;
        Count : DINT;
        Elapsed : TIME;
    END_VAR
    VAR
        (* 内部状态：基本类型变量会作为 internals 出现在 trace 里（最多 16 个） *)
        Running : BOOL;
        tOn : TON;
        rEdge : R_TRIG;
        cCount : CTU;
    END_VAR

    (* 只用 (* ... *) 注释；不要用 // 或 /* */（ed2 严格方言） *)
    IF Start THEN Running := TRUE; END_IF;
    IF Stop  THEN Running := FALSE; END_IF;

    tOn(IN := Running, PT := Delay);
    Elapsed := tOn.ET;
    Motor := Running AND tOn.Q;

    rEdge(CLK := Start);
    cCount(CU := rEdge.Q, R := Stop, PV := 3);
    Count := cCount.CV;
END_PROGRAM
```

- POU 选择规则：存在名为 `Main`（忽略大小写）的 `PROGRAM` 用它；否则若只有唯一 `PROGRAM` 用它；多个且无 `Main` → `FAT_STRUCT_MULTIPLE_POU`。没有 `PROGRAM` 才退回唯一的 `FUNCTION_BLOCK`。
- `VAR_INPUT` / `VAR_OUTPUT` 之外的 IO 也允许写在普通 `VAR` 里（只要名字在 `ExecutionRequest.inputs/outputs` schema 中出现，方向规则：inputs 可在 `VAR_INPUT`/`VAR`/`VAR_IN_OUT`；outputs 可在 `VAR_OUTPUT`/`VAR`/`VAR_IN_OUT`）。
- 变量名大小写不敏感；schema key 可以写成 `Start` 而候选写 `start`（适配层按声明原始拼写生成赋值和 canonical 跟踪名）。
- 候选源码可以带自己的 `CONFIGURATION/RESOURCE/TASK`（比如 `TASK main_task(INTERVAL := T#100ms, PRIORITY := 1);`）——`validate()` 会按原样检查它，但 `compile()/execute()` 会**屏蔽 CONFIGURATION**，实际扫描周期由 `ExecutionRequest.scan_interval_ms` 决定（通过 `freewheeling_interval_ms`）。因此案例的扫描周期与激励时序都应以 `ExecutionRequest.scan_interval_ms` 为准。
- 候选源码不要包含网络/文件/外部系统访问逻辑（IronPLC VM 沙箱只跑 ST 逻辑；适配层将 MCP 子进程的工作目录与 TEMP/TMP 指向隔离临时目录并在 `close()` 清理）。

### 5.4 缺陷样本编写提示

- 语法缺陷：缺 `;`、缺 `END_IF`、坏字面量等 → `P0002`（带真实行号）。避免在单行内塞太多声明（`VAR x : INT; END_VAR` 这类极简单行风格在部分语义错误上编译器有时不给 span，导致 `line=None`）。**编写缺陷样本时保持多行标准排版**，以便诊断行号可断言。
- 类型缺陷：`INT := BOOL`、`REAL := INT`、`BOOL := INT` 等 → `P4035` / `P200x`（以真实编译器输出为准）。
- 逻辑缺陷：把自锁/定时/计数/互锁/模式选择写错，仍可通过编译；用 `execute()` 的逐周期 trace 判定。
- 缺陷样本同样必须能通过 IronPLC 解析与语义分析（否则只能测 validate/compile 阶段）；带 FB 实例的样本必须写成 `PROGRAM`。

### 5.5 常见坑清单（全部实测踩过）

1. **NSIS 安装器不是 CLI**：不带 `/S` 会启动 GUI 挂起；`/S /D=<dir>` 才是无头静默安装（`/D=` 最后、不加引号）。
2. `.sha256` 文件里实际是 SHA-512。
3. `ironplcmcp` 是 MCP stdio 服务器：不是普通 CLI；`--help` / `--version` 会报 `Failed to start MCP server: connection closed: initialize request`。必须用 MCP JSON-RPC：`initialize` → `notifications/initialized` → `tools/call`（protocolVersion `"2025-03-26"`，rmcp 3.1.4）。
4. `ironplcmcp` `run` 的 `duration_ms` 在**模拟时间**中推进：`interval=10ms, duration_ms=50` → 5 个扫描（`time_ms` 0,10,20,30,40；`completed_cycles:5`）。
5. `duration_ms` 不是最终扫描的 time_ms：扫描发生在 `uptime < duration_ms`；拿 `N` 个扫描要 `duration_ms = N * interval`。
6. 自由运行 task（候选无 CONFIGURATION 时编译器合成的 task 就是 freewheeling）：MCP `run` 必须带 `freewheeling_interval_ms`（本适配层总是传 `request.scan_interval_ms`）。
7. 用户 FB 实例声明/调用不能嵌套在另一个用户 `FUNCTION_BLOCK` 内（P9999；`compile_stmt.rs#L478/492`）。
8. 标准 FB 输入必须用**命名参数调用语句**（`t(IN := ..., PT := ...)`）且输出用实例成员读取；在 FB 内部用成员赋值 `t.IN := ...` 或错字段名会 P9999。
9. `CTUD` 的布尔输出是 `QU/QD` 而非 `Q`；`RS` 是 `S/R1/Q1`；`SR` 是 `S1/R`。
10. 复合时间 `T#1s500ms` 解析失败；单单位 `T#1500ms` 可。
11. `VAR_INPUT` 里给变量赋值（自测试台注入）是允许的；候选逻辑里也可正常读写。
12. 扫描 0 的 initial/激励在逻辑前生效；输出 trace 是逻辑执行后的值。
13. `read_trace` 是**半开区间** `[start, end)`。
14. 每次 `execute()` 都会重新真实编译激励测试台（约数毫秒到几十毫秒），因此不要把它当成“只编译一次的缓存执行”；但 `CompiledProgram`（validate/compile 的结果）与 artifact 可复用。`reset()` 后再次 `execute()` 会得到与之前逐字段一致的 trace（模拟时间、无随机、每次冷启动 VM）。
15. 超过 1000 扫描 / 64 变量 / 60000 ms 模拟 / 5000 ms 墙钟会被 `UNSUPPORTED` 拒绝；`total_scans=0` 合法返回空 trace。
16. **本机没有 `gcc` / `cargo` / `docker`** — 所有 IronPLC 都使用官方预编译 Windows 二进制，不要尝试从源码构建。

---

## 6. 参考代码位置与文件清单

| 文件 | 作用 |
|---|---|
| `src/plc_fat_gym/backends/capabilities.py` | `StimulusMode` 枚举、`BackendCapabilities` Pydantic 模型 |
| `src/plc_fat_gym/backends/base.py` | I/O、诊断、编译结果、激励事件、执行请求、trace 行、执行结果模型；`BackendAdapter` 抽象基类（7 方法 + 上下文管理器） |
| `src/plc_fat_gym/backends/ironplc.py` | 二进制发现与版本探测、ST 轻量词法/结构解析、类型/字面量/trace 值转换、诊断行号映射、编译型激励 harness 生成器、stdio MCP JSON-RPC 客户端、`IronPLCBackend` 实现 |
| `src/plc_fat_gym/backends/__init__.py` | 后端注册表 `get_backend()` / `list_backends()` 与公共模型 re-export |
| `tests/integration/test_ironplc_backend.py` | 15 个真实 IronPLC 集成测试（capabilities、validate/compile、语法/类型错误行号、电机自锁 20 扫描、TON 跨扫描、R_TRIG+CTU 边沿计数、确定性复现、范围读取、边界/限制、FB 包装、initial 仅 scan 0 生效且激励持久性的 PROGRAM/FB 回归） |

**测试实测输出摘要**（`uv run pytest -v`）：15 passed（首跑 3.34s；修复 initial 仅 scan 0 回归后 `uv run pytest tests/integration/test_ironplc_backend.py -v` 为 15 passed in 1.50s；2026-12-16，`.venv` Python 3.12.13，pytest 9.2.0）。所有断言均基于真实 IronPLC MCP 服务器 / 编译器 / VM 的输出。
