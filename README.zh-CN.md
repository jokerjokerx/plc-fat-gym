# PLC-FAT-Gym

**面向 AI 生成 PLC 程序的开源、可复现虚拟调试与验收测试框架。**

[English](README.md) · [系统架构](docs/architecture.md) · [场景格式](docs/scenario-format.md) · [MCP 工具](docs/mcp-tools.md) · [安全边界](docs/safety-boundaries.md)

> **这个测试能看出什么？** 两份传送带程序都能编译。同样的虚拟输入下，缺陷版只通过 **5/7**：第 5 号扫描时，传送带本应停止，输出却仍为开启。参考版通过 **7/7**。[直接看实测](docs/virtual-conveyor-report.md) · [复现步骤](#快速上手) · [演示脚本](examples/minimal_fat_demo.py)

[![CI](https://github.com/jokerjokerx/plc-fat-gym/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jokerjokerx/plc-fat-gym/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB.svg?logo=python&logoColor=white)
![IronPLC v0.241.0](https://img.shields.io/badge/IronPLC-v0.241.0-6f42c1.svg)
![Scenario schema v1.0](https://img.shields.io/badge/scenario%20schema-v1.0-blue.svg)
[![GitHub 版本下载](https://img.shields.io/github/v/release/jokerjokerx/plc-fat-gym)](https://github.com/jokerjokerx/plc-fat-gym/releases)

> **纯虚拟环境；不是功能安全认证工具。**
> PLC-FAT-Gym 仅在隔离的虚拟软件 PLC 后端中执行候选 IEC 61131-3 Structured Text 程序。本工具不具备 IEC 61508、IEC 62061、ISO 13849 或任何其他工业功能安全标准的认证、评估或合格评定，不可替代硬件在环（HIL）测试、认证安全 PLC 或真实现场 FAT/SAT。详见[安全与认证边界](#安全与认证边界)。

PLC-FAT-Gym 是面向 AI Agent、控制程序评测方与工业自动化实训的独立、无头（headless）验收测试台。它**不负责生成 PLC 代码**，也不试图替代 PLC IDE；它使用真实软件 PLC 工具链，依据开放的 YAML 工业验收案例库，为候选 IEC 61131-3 Structured Text（ST）程序给出确定性、可复现的验收结论、逐扫描周期证据，以及严格分母的测试质量指标。

名称中的 “FAT” 指**虚拟工厂验收测试（virtual Factory Acceptance Testing）**：基于模拟 I/O 与虚拟时间执行，不接触、不发现、不下载、不写入任何真实 PLC、现场总线、执行器或物理硬件。

## 一览

| 维度 | V0.1.0 当前真实实现 |
|---|---|
| 真实 PLC 后端 | **IronPLC v0.241.0**（`ironplcc`、`ironplcvm`、`ironplcmcp`、`ironplcvmd`）；语法校验、编译与执行均由真实工具链与 VM 完成 |
| 激励模型 | 编译型 IEC 61131-3 确定性逐周期激励测试台；外部交互式单步 IPC **未实现**，能力矩阵如实标记为不支持 |
| 开放案例库 | **5** 个工业案例、**40** 个独立验收用例、**26** 个人工审核缺陷样本 |
| 缺陷语料 | **23** 个有效非等价逻辑缺陷、**2** 个编译错误样本、**1** 个等价变异样本；检出率采用严格分母 |
| 确定性验收 | 五态判定（`PASS`、`FAIL`、`ERROR`、`UNSUPPORTED`、`INCONCLUSIVE`）与五态场景结论（`ACCEPTED`、`REJECTED`、`ERROR`、`UNSUPPORTED`、`INCONCLUSIVE`）；判定过程不允许 LLM 参与 |
| 证据链 | 逐扫描周期 JSONL 轨迹、SHA-256 指纹、`result.json`、独立 HTML 报告、轨迹重放/差异对比、运行间回归对比 |
| 接入层 | 解耦的 Python API（`AcceptanceEngine`）、Typer CLI（`plc-fat-gym`）、官方 MCP Python SDK stdio 服务端（**13** 个工具） |
| 依赖边界 | 零付费大模型 API 依赖、零真实工业硬件依赖、纯虚拟环境隔离执行 |
| 许可证 | 项目采用 MIT；IronPLC、MCP Python SDK 及运行时依赖均为 OSI 兼容许可；仓库不包含 GPL 或非 OSI 许可源码 |

## 与生态项目的关系

PLC-FAT-Gym 建立在一批优秀的开源工业自动化工作之上，并对此保持敬意。下面的对比只说明定位差异，不构成对其他项目的贬低。带日期的证据快照与链接见 [docs/research.md](docs/research.md)。

| 项目 | 核心方向 | 与 PLC-FAT-Gym 的关系 |
|---|---|---|
| **IronPLC** | MIT 许可的 IEC 61131-3 编译器、字节码 VM 与 MCP 工具链 | V0.1 的真实执行后端。PLC-FAT-Gym 在其上增加验收场景层、确定性激励测试台、证据链与测试质量评估，不重复实现编译器和 VM。 |
| **SemaPLC** | 将自然语言转为 PLC 程序并验证的 Agentic IDE | 互补而非代码生成竞争。PLC-FAT-Gym 可接收任意生成器产出的候选 ST，提供独立的版本化 FAT 基准与测试质量指标。 |
| **OpenPLC** | 开源软件 PLC 运行时（GPL-3.0；Runtime v4 另有商业许可） | 仅规划为 V0.2+ 外部进程/容器隔离后端，未随 V0.1 交付、链接或内置到 MIT 核心。 |
| **Salman** | Rust 确定性 ST workbench，含虚拟时钟、YAML 测试与 golden trace | 同样重视确定性与声明式 YAML 测试，但它是单一自包含运行时工作台。PLC-FAT-Gym 侧重开放 FAT 案例格式、后端适配边界、证据链与缺陷检出率指标。 |
| **Open Industry Project** | 浏览器/桌面 3D 仓储与制造仿真器，内置 PLC 子集 | 虚拟调试与可视化生态的互补项目。PLC-FAT-Gym 保持轻量、无头，专注确定性 PLC 程序验收。 |
| **Botrail** | 机器人单元虚拟调试与 FAT 风格用例（source-available，非 OSI 许可） | 其虚拟调试/FAT 模型具有概念参考价值。本项目不复用其代码或文本，聚焦 MIT 许可、无头、通用的 IEC 61131-3 ST 验收基准。 |
| **IEC 61131-3 Conformance Traces** | 运行时无关的 IEC 61131-3 语言语义一致性套件与逐周期期望轨迹（CC0-1.0） | 启发了本项目的逐周期轨迹规范与 provenance 审慎原则。它测试语言/运行时语义；PLC-FAT-Gym 测试工业控制需求，并进一步评估验收测试集自身的缺陷检出能力。 |
| **IEC 61131-3 ST/SCL Mutation Generator** | 启发式 ST/SCL 变异生成研究原型 | 其变异算子目录具有概念参考价值。本项目不复用其无许可证代码；V0.1 计分语料采用人工审核缺陷样本，并把编译失败、等价变异与不可判定样本剥离出检出率分母。 |

## 四层解耦架构

PLC-FAT-Gym 分为四层解耦架构：核心只依赖 Python API 与 `BackendAdapter` 契约，`import mcp` 仅允许出现在 `mcp_server` 包内。

```mermaid
flowchart TB
    subgraph ACCESS["1 · 接入层 Access Layer"]
        SDK["Python API<br/>AcceptanceEngine"]
        CLI["Typer CLI<br/>plc-fat-gym"]
        MCPS["MCP stdio server<br/>13 tools"]
    end

    subgraph CORE["2 · 验收与验证核心层"]
        SCN["场景加载器<br/>Pydantic + JSON Schema"]
        ENG["AcceptanceEngine<br/>Session · IOMapper · VirtualClock"]
        VER["验证引擎<br/>断言 · 回归 · 测试质量"]
        EVD["证据与报告<br/>JSONL 轨迹 · JSON/HTML"]
    end

    subgraph ADAPTER["3 · 后端适配层"]
        PROTO["BackendAdapter<br/>capabilities · validate · compile<br/>reset · execute · read_trace · close"]
    end

    subgraph RUNTIME["4 · 虚拟软件 PLC 运行时层"]
        IRON["V0.1 · IronPLC v0.241.0<br/>ironplcc + ironplcmcp / VM"]
        FUTURE["V0.2+ Roadmap · OpenPLC<br/>PLCSIM Advanced · CODESYS"]
    end

    SDK --> ENG
    CLI --> ENG
    MCPS --> ENG
    SCN --> ENG
    ENG --> VER
    ENG --> EVD
    VER --> EVD
    ENG --> PROTO
    PROTO --> IRON
    PROTO -. "planned adapters" .-> FUTURE
```

### 核心特性

- **真实软件 PLC 执行，能力边界诚实。** IronPLC 对候选程序做真实校验，编译为 `.iplc` 字节码容器，并在确定性模拟时间 VM 中执行。由于 `ironplcmcp run` 未提供外部逐周期输入注入参数，适配层会在候选程序外自动生成并编译 IEC 61131-3 确定性激励测试台。外部交互式单步 IPC 明确报告为不支持（`supports_interactive_step_ipc = false`）。
- **开放、版本化 YAML 工业案例。** 每个案例目录包含 `scenario.yaml`、`tests.yaml`、可选 `reference.st` 与 `defective_examples/manifest.yaml`。未知字段与重复键都会被拒绝；Pydantic v2 模型与导出的 JSON Schema（`scenario schema v1.0`）构成双层校验。
- **五态确定性验收。** 断言只基于冻结输入与扫描周期末输出，由纯确定性逻辑求值，不调用 LLM。编译通过只代表可以进入运行，绝不等于功能验收通过。
- **可复现证据链。** 每次运行输出逐用例与合并 JSONL 轨迹、规范化 SHA-256 指纹、`result.json` 以及可选独立 HTML 报告；支持轨迹重放、差异对比、运行间回归对比。
- **观测优先的测试质量评估。** `TestQualityEngine` 运行参考实现与全部人工审核缺陷样本，先按实际观测结局分类，再参考声明类别，并以 `Detection Rate = Detected / Valid_Non_Equivalent` 计算检出率；编译失败、等价变异、不可判定样本单独列出，不混入分母。

### 五态验收语义

| 层级 | 取值 | 说明 |
|---|---|---|
| 单用例 `Verdict` | `PASS`、`FAIL`、`ERROR`、`UNSUPPORTED`、`INCONCLUSIVE` | `FAIL` 表示完整轨迹上已求值且至少一条断言失败；`ERROR` 覆盖编译/运行/轨迹/环境错误；`UNSUPPORTED` 表示后端能力不满足；`INCONCLUSIVE` 表示缺少可裁决的期望行为。 |
| 场景 `AcceptanceOutcome` | `ACCEPTED`、`REJECTED`、`ERROR`、`UNSUPPORTED`、`INCONCLUSIVE` | 聚合顺序：编译失败 → `REJECTED`（`compile_failed`）；空套件 → `INCONCLUSIVE`；存在 `UNSUPPORTED`；存在 `FAIL` → `REJECTED`；存在 `ERROR`；存在 `INCONCLUSIVE`；全部 `PASS` → `ACCEPTED`。 |

### 测试质量口径

内置语料共有 **26** 个经人工审核的缺陷样本：**23** 个有效非等价逻辑缺陷、**2** 个编译错误样本、**1** 个等价变异样本。

```text
Detection Rate = Detected_Valid_Non_Equivalent / Valid_Non_Equivalent
               = Detected / 23          # V0.1.0 语料分母，绝不是 / 26
```

`compile_error`、`equivalent_mutant`、`inconclusive` 三类单独展示，既不进入分子，也不进入分母。若不存在有效非等价样本，检出率输出 `null` 而非 `0.0`。

观测优先于声明清单：编译失败一律记为 `compile_error`（不论声明类别）；`REJECTED` 一律记为已检出的 `valid_non_equivalent`（即使声明为 `equivalent_mutant` 或 `compile_error`）；`ACCEPTED` 且声明为 `equivalent_mutant` 的样本维持 `equivalent_mutant`（全部通过用例即等价证据）；其他 `ACCEPTED` 样本记为漏检的 `valid_non_equivalent`。逐样本条目包含 `observed_case_ids` 与 `declaration_matches_observation`。

[复现虚拟计数器对照实验](docs/virtual-counter-evidence.md)：同一批 5 个已知合成缺陷，2 个常规用例检出 **2/5**，5 个边界用例与全套 9 例均检出 **5/5**。文中列出实际虚拟测试量，不是未知缺陷检出率、实机测试或运行耗时。

## 已实现的工业案例库

5 个案例均声明 `simulation_only: true`，默认使用 `iec61131-3-ed2` 方言并在 IronPLC v0.241.0 上实测运行。

扫描周期支持范围按场景声明在 `environment.supported_scan_intervals`：`traffic_light_003`、`multi_conveyor_005`、`conveyor_sorting_001` 固定为 `[10]` ms，`motor_start_stop_001` 与 `auto_counter_004` 接受任意合法周期（1–10000 ms）。请求不在列表内的周期会在执行前被拒绝（CLI 退出码 2）。

| 场景 ID | 名称 / Title | 类别 | 难度 | 用例数 | 缺陷样本数 |
|---|---|---|---|---:|---:|
| `motor_start_stop_001` | 电机启停与自锁急停控制 | `basic_control` | beginner | 8 | 5 |
| `auto_counter_004` | 传感器脉冲自动计数与满批控制 | `counting` | beginner | 9 | 5 |
| `traffic_light_003` | 十字路口交通灯状态机控制 | `state_machine` | intermediate | 8 | 5 |
| `multi_conveyor_005` | 多级传送带逆序启动与顺序延时停机控制 | `sequential_control` | intermediate | 8 | 5 |
| `conveyor_sorting_001` | 自动化分拣传送带综合控制 | `sorting` | advanced | 7 | 6 |
| **合计** | | | | **40** | **26** |

## 快速上手

### 环境要求

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)**：用于依赖同步与命令执行
- **IronPLC v0.241.0** 二进制（必需 `ironplcc` 与 `ironplcmcp`；官方 Release 同时包含 `ironplcvm` 与 `ironplcvmd`）。适配层按 `PLC_FAT_GYM_IRONPLC_DIR` → `.tools/ironplc` → `PATH` 的顺序发现工具链。

**先检查安装：** `uv run plc-fat-gym doctor` 会校验场景文件，并检查同一套可信本地安装中两项必需工具是否存在、是否有执行权限。加 `--json` 可用于 CI；退出码 0 表示这些检查符合已验证的 **0.241.0** 配置，不表示程序已通过验收。退出码 1 会给下一步建议，并区分缺少工具、版本探针失败或超时、版本不匹配以及场景目录为空或无效。可用 `PLC_FAT_GYM_IRONPLC_DIR` 指向可信安装目录；指定场景目录时，将 `--scenarios-dir DIR` 放在 `doctor` 前。自检只调用 `ironplcc version`（3 秒超时），不启动 MCP/VM、不编译程序、不安装软件、不连接设备。

#### 安装 IronPLC v0.241.0

**Linux x86_64（musl Release tar 包）：**

```bash
mkdir -p .tools/ironplc &&
  curl -fsSL -o /tmp/ironplcc-x86_64-linux-musl.tar.gz \
    https://github.com/ironplc/ironplc/releases/download/v0.241.0/ironplcc-x86_64-linux-musl.tar.gz &&
  echo "7339d862d137def67c401647236cd4417557ee8c19f0891f5ce7faaab33c6449  /tmp/ironplcc-x86_64-linux-musl.tar.gz" | sha256sum -c - &&
  tar -xzf /tmp/ironplcc-x86_64-linux-musl.tar.gz -C .tools/ironplc &&
  chmod +x .tools/ironplc/ironplcc .tools/ironplc/ironplcvm .tools/ironplc/ironplcmcp .tools/ironplc/ironplcvmd &&
  export PLC_FAT_GYM_IRONPLC_DIR="$PWD/.tools/ironplc"
```

请整段粘贴执行；只有下载和校验都成功才会解压。

**macOS：** 从同一 `v0.241.0` Release 下载与架构匹配的 `ironplcc-x86_64-macos.tar.gz` 或 `ironplcc-aarch64-macos.tar.gz`，解压到 `.tools/ironplc`，赋予可执行权限，并设置 `export PLC_FAT_GYM_IRONPLC_DIR="$PWD/.tools/ironplc"`。

**Windows x86_64（PowerShell）：**

```powershell
New-Item -ItemType Directory -Force -Path .tools/ironplc/downloads | Out-Null
curl.exe -fsSL -o .tools/ironplc/downloads/ironplcc-x86_64-windows.exe `
  "https://github.com/ironplc/ironplc/releases/download/v0.241.0/ironplcc-x86_64-windows.exe"
$expectedSha512 = "018A77942AA4975E07164B18B44F50505EBDC8BB6EEBEB0F78EF9339B69EAADB46B993E10367EA32284908D275E8EB48A9AEFFB5263551957191D154DF0190DD"
$actual = (Get-FileHash .tools/ironplc/downloads/ironplcc-x86_64-windows.exe -Algorithm SHA512).Hash
if ($actual -ne $expectedSha512) { throw "IronPLC Windows asset SHA-512 mismatch: $actual" }
$installDir = Join-Path (Get-Location) ".tools\ironplc"
Start-Process -FilePath (Resolve-Path .tools/ironplc/downloads/ironplcc-x86_64-windows.exe) `
  -ArgumentList "/S /D=$installDir" -Wait
$env:PLC_FAT_GYM_IRONPLC_DIR = $installDir
```

Windows 资产是 NSIS 安装器，静默安装无需管理员权限；不要不带 `/S` 直接运行，否则会弹出 GUI 安装向导。该资产对应的 Release `.sha256` 文件实际给出 SHA-512 摘要（128 位十六进制）；以上脚本固定该摘要并在不匹配时中止。

### 从构建好的 wheel 安装

从源码仓库根目录开始，以下命令可直接用于 **Linux/macOS 终端或 Windows PowerShell**。选一个尚未使用的同级目录（示例为 `../plc-fat-wheel`），不需激活环境、管理员权限或改 PATH。如果已经有 wheel，把它放到源码仓库以外的新目录，在该目录打开终端，从 `uv venv` 这一行开始。可从 [GitHub Releases](https://github.com/jokerjokerx/plc-fat-gym/releases) 下载 wheel。下方文件名对应 0.1.1，请按实际 wheel 文件名替换。

```text
uv build --wheel --out-dir ../plc-fat-wheel
cd ../plc-fat-wheel
uv venv --python 3.12 .venv
uv pip install --python .venv ./plc_fat_gym-0.1.1-py3-none-any.whl
uv run --no-project --python .venv plc-fat-gym scenarios
```

最后一条命令应列出 5 个虚拟场景，无需安装 IronPLC。首次安装通常需要下载 Python 依赖，离线安装须事先备好依赖。把 `scenarios` 换成 `doctor` 可检查工具链。如果之前将 IronPLC 装在源码目录的 `.tools` 中，请在同一终端将 `PLC_FAT_GYM_IRONPLC_DIR` 指向其**绝对安装目录**。执行下方源码示例前，请先回到仓库根目录。

wheel 将 5 个场景、3 个 JSON Schema 与文档打包到 `plc_fat_gym/_data/`，因此在源码 checkout 之外安装后仍可列出 5 个场景 / 40 个用例 / 26 个缺陷样本。IronPLC 仍是外部工具链，按上文顺序发现。运行期 MCP Python SDK 依赖为 `mcp>=2.0,<3`（独立安装 wheel 可解析到更新的兼容版本；源码仓库的 `uv.lock` 锁定 2.3.0）；服务端使用 v2 的 `MCPServer` API。

### 运行虚拟逐扫描轨迹演示

```bash
uv sync --python 3.12
uv run python examples/minimal_fat_demo.py
```

真实后端实测输出（节选）：

```text
Scenario: conveyor_sorting_001 - 自动化分拣传送带综合控制
Suite   : 7 acceptance test cases
Backend : real ironplc 0.241.0 (iec61131-3-ed2)

=== Step 1: defective candidate (missing_sensor_fault_handler) ===
Compile: OK
  [PASS] tc01_normal_start
  [PASS] tc02_normal_stop
  [PASS] tc03_material_sorting
  [PASS] tc04_material_counting
  [FAIL] tc05_sensor_fault_alarm  <- scan 5: Conveyor expected False, got True
  [FAIL] tc06_fault_recovery  <- scan 5: Conveyor expected False, got True
  [PASS] tc07_repeated_start
5/7 PASS
Result: REJECTED
First failure: tc05_sensor_fault_alarm @ scan 5: Conveyor expected False, got True

=== Step 2: fixed reference implementation ===
Compile: OK
  [PASS] tc01_normal_start
  [PASS] tc02_normal_stop
  [PASS] tc03_material_sorting
  [PASS] tc04_material_counting
  [PASS] tc05_sensor_fault_alarm
  [PASS] tc06_fault_recovery
  [PASS] tc07_repeated_start
7/7 PASS
Result: ACCEPTED

```

默认运行不写归档。两行 `Compile: OK` 很重要：如果示例无法编译，脚本会停止，不会把编译失败当成预期的虚拟断言失败。

要把两次虚拟运行交给不装 IronPLC 的同学审阅，可先在自己的环境生成课堂归档：

```bash
uv run python examples/minimal_fat_demo.py --archive-dir demo-evidence
```

请选一个新目录，脚本不会覆盖已有路径。只有重新读回两份结果、核对与实际运行一致且轨迹通过校验后，才会输出基线和候选的运行 ID。如果演示提前停止，新目录可能只包含部分结果，不能当成一对已核对的归档。完整复制目录，保留两个运行子目录。审阅者用这两个 ID 运行[离线对比命令](#离线对比两次历史运行)，无需 IronPLC 或场景文件。完整归档可能包含本地产物路径；公开分享请用仅输出计数的摘要。这是虚构的虚拟课堂示例，不是实物传送带测试。

### Python API

```python
from pathlib import Path
from plc_fat_gym import AcceptanceEngine

source = Path("scenarios/conveyor_sorting_001/reference.st").read_text(encoding="utf-8")

with AcceptanceEngine() as engine:
    report = engine.run_scenario("conveyor_sorting_001", source, program_id="reference")
    print(report.outcome, f"{report.passed_cases}/{report.total_cases}")

    quality = engine.evaluate_test_quality("conveyor_sorting_001")
    print(quality.detected_count, quality.valid_non_equivalent_count, quality.detection_rate)
```

### CLI 常用命令

```bash
uv run plc-fat-gym --help
uv run plc-fat-gym scenarios
uv run plc-fat-gym show conveyor_sorting_001
uv run plc-fat-gym backends

uv run plc-fat-gym validate scenarios/conveyor_sorting_001/reference.st --scenario conveyor_sorting_001
uv run plc-fat-gym compile scenarios/conveyor_sorting_001/reference.st --scenario conveyor_sorting_001

# 缺陷候选：5/7 PASS，Result: REJECTED，返回非零退出码
uv run plc-fat-gym run conveyor_sorting_001 \
  scenarios/conveyor_sorting_001/defective_examples/missing_sensor_fault_handler.st

# 参考实现：7/7 PASS，Result: ACCEPTED，可同时导出 HTML 报告
uv run plc-fat-gym run conveyor_sorting_001 \
  scenarios/conveyor_sorting_001/reference.st --html

uv run plc-fat-gym quality conveyor_sorting_001
uv run plc-fat-gym compare <run_id_a> <run_id_b>
uv run plc-fat-gym report <run_id> --format both
uv run plc-fat-gym mcp-serve
```

持久化运行结果位于 `artifacts/<run_id>/`，包含 `result.json`、合并的 `trace.jsonl` 与逐用例 `traces/<test_case_id>.jsonl`。`run` 打印结构化验收报告；`quality` 打印严格分母的测试质量报告，并写入不可变快照 `artifacts/quality/<scenario_id>/runs/<quality_run_id>/quality_report.json`（带 `--html` 时另有 `quality_report.html`），同时在 `artifacts/quality/<scenario_id>/` 下保留兼容的 `quality_report.{json,html}` 视图。`quality` 在质量门禁通过时退出码为 0，失败为 1，输入/证据错误为 2。

`compare` 会显示两侧记录的用例范围和共同结果数。相同整套或相同子集可以在**用例范围**上可比，但不表示输入、后端版本或证据来源相同。没有共同结果时标为「不可比」，不是「没有回归」；范围交叠时，判定变化只针对共同用例结果。旧数据的选择仍为未知。读取 `compare --json` 时结合 `comparison_scope` 和 `passed_delta`（后者仍是原始通过数之差）；退出 0 只表示比较结果已生成，并不表示验收通过。

### 跑程序前，先看用例到底检查了什么

`uv run plc-fat-gym show conveyor_sorting_001 --coverage` 按输出列出它出现在 `expect:` 中的次数和用例。内置传送带场景的 `FaultAlarm` 在 7 个用例中被明确检查 114 次，且期望值包含真、假两种状态。检查自己的场景时可加 `--json`，找出从未断言的输出、只检查过一种状态的 BOOL，以及只设置输入而没有断言的用例。

这是**静态清单**：初始值、输入变化、经过一个扫描周期均不算断言；同一用例中重复写出的期望会分别计数，但用例 ID 不会重复。只检查某个 BOOL 状态也可能是有意设计。这不代表代码覆盖率或功能已通过验收，不需要安装虚拟运行时；验证行为、衡量测试能否发现缺陷仍要用 `run` 和 `quality`。

### 在 CI 测试面板中看验收结果

运行时加 `--junit`，例如 `uv run plc-fat-gym run conveyor_sorting_001 scenarios/conveyor_sorting_001/reference.st --junit`。每次 CI 任务使用**新的产物目录**，让 JUnit 报告收集步骤读取 `artifacts/*/junit.xml`，并配置为验收未通过时也收集。点开失败用例即可看到扫描号、信号、期望值与实际值；XML 是摘要，原始 JSON 与轨迹仍需作为证据保留。 原始 JSON 可能包含本机产物的绝对路径；对外分享前请另存副本并检查、脱敏，不要改原始证据。

**看判定时也要看范围。** 通过 MCP/API 只选一个用例时，`ACCEPTED` 只表示被选的用例通过，同一程序跑完整个场景仍可能失败。新报告记录运行当时的场景用例总数、已选 ID 和整套/子集范围。例如 “Selected subset only: 1/7; case results: 1” 仅代表 7 项里选 1 项并生成了 1 份用例结果。编译失败也可能一份用例结果都没有。旧报告没有记录范围时标为**范围未知**，不会按今天的场景文件倒推。

`run` 仍然只在验收通过时返回 0。不支持或无法判定的用例标为跳过，并保留原因；如果整次验收未通过但没有失败或出错的用例（如编译失败、用例还没开始），XML 会增加一条 `acceptance_gate` 错误，避免显示全绿。已有运行可用 `uv run plc-fat-gym report <run_id> --format junit`，校验原始证据后直接补导出，无需重跑。该命令返回 0 只表示**导出成功**，不表示程序通过验收。补导出失败不会删除旧 XML，因此只在补导出成功时收集历史运行的 XML。

如果要在**只读归档**中查看已有运行，按安装方式选一条命令：

```bash
# 在源码检出目录运行
uv run plc-fat-gym --artifacts-dir "ARCHIVE" report RUN_ID --format summary-json
# 在上面的 wheel 安装目录运行，不需要激活 .venv
uv run --no-project --python .venv plc-fat-gym --artifacts-dir "ARCHIVE" report RUN_ID --format summary-json
```

`ARCHIVE` 指包含原 `RUN_ID` 子目录的文件夹。该命令校验已保存的轨迹，仅输出一份 JSON 到标准输出，不写文件，也无需 IronPLC 或原始场景。摘要不含原路径、诊断或轨迹数值。退出码 0 只表示摘要生成成功，须单独查看 `recorded_outcome` 和 `case_scope`（旧记录可为 `unknown`）；读取或校验失败时退出 2，不输出摘要。`trace_cases_verified` 是校验通过的用例轨迹数量，不代表证据独立可信或有签名。

**严格审阅时复制完整的原 `RUN_ID/` 目录。** 可以移动归档根目录，但请保留每个运行子目录的原名；如果子目录名与 `result.json` 中的运行 ID 不一致，读取、比较和导出都会失败。 保留 `result.json`，以及原来保存的聚合 `trace.jsonl` 和 `traces/` 下的逐用例轨迹。如果只剩聚合轨迹，带用例 ID 的 `AcceptanceEngine.get_trace()` 仍可回放可读的行，但不表示该归档通过严格摘要或导出校验。

### 离线对比两次历史运行

把两个原始运行目录放到同一个归档根目录下，不必重跑就能比较基线 A 和候选 B：

```bash
uv run --offline plc-fat-gym --artifacts-dir "ARCHIVE" compare BASELINE_ID CANDIDATE_ID --summary-json
```

如果用 wheel 安装，把开头的 `uv run --offline plc-fat-gym` 换成 `uv run --offline --no-project --python .venv plc-fat-gym`。不需要 IronPLC 或原始场景文件。命令会按各自的记录校验逐用例和聚合轨迹，给出两侧的记录判定、用例范围、轨迹核对数，以及共同用例里的回归和修复数（没有可配对的结果时为 `null`）。`passed_delta` 仍是原始通过数之差。例如 A 通过两例，B 只运行并通过其中共同的一例，原始差值是 −1，但回归数是 0。

`recorded_setup_differences` 列出记录中不同的后端名称/版本、扫描间隔或种子；列表为空不代表环境完全相同。`same_recorded_program_fingerprint` 是两份记录内的程序指纹是否相同，不说明程序是否正确。摘要不包含源码、本地路径、诊断、运行 ID、用例名称或原始轨迹值，也不写文件。退出 0 只表示成功生成比较，不表示验收通过或归档可信。记录中的场景和程序指纹都必须是 64 位十六进制数。证据缺失、不一致、指纹无效，或场景 ID、内容、Schema 不同，退出 2 且不输出 JSON。需要具体轨迹差异时用普通的 `compare --json`，它不等同于严格核对；两个 JSON 选项不能同时使用。

### Docker（隔离离线运行）

```bash
docker compose build
docker compose run --rm plc-fat-gym scenarios
```

运行镜像安装官方 Linux IronPLC v0.241.0，以非 root 用户启动且不暴露任何网络服务。Compose 配置使用 `network_mode: none`、只读根文件系统、`no-new-privileges:true`、清空 capabilities，仅挂载可写的 `artifacts` 卷。

## MCP 服务端

PLC-FAT-Gym 提供基于官方 MCP Python SDK（v2，`mcp>=2.0,<3`；锁定 2.3.0）的 stdio 服务端，共 **13** 个工具：

| 分组 | 工具 |
|---|---|
| 发现与元数据 | `list_scenarios`、`get_scenario`、`get_io_schema`、`list_backends` |
| 程序校验与编译 | `validate_program`、`compile_program` |
| 执行与证据 | `run_scenario`、`run_suite`、`get_test_results`、`get_trace`、`compare_runs`、`export_report` |
| 测试质量 | `evaluate_test_quality` |

MCP 工具只接受受管场景 ID、候选源码与运行 ID，不接受 `host`、`ip`、`port`、`url` 或 `endpoint` 参数，也绝不连接外部 PLC。完整参数、返回字段与错误处理见 [docs/mcp-tools.md](docs/mcp-tools.md)。

MCP 客户端配置示例（请把绝对路径替换为本机 checkout 路径；Windows 可使用正斜杠）：

```json
{
  "mcpServers": {
    "plc-fat-gym": {
      "command": "uv",
      "args": [
        "--directory",
        "/absolute/path/to/plc-fat-gym",
        "run",
        "plc-fat-gym",
        "mcp-serve"
      ],
      "env": {
        "PLC_FAT_GYM_IRONPLC_DIR": "/absolute/path/to/plc-fat-gym/.tools/ironplc"
      }
    }
  }
}
```

## 已实现能力与 Roadmap / 诚实限制

### V0.1.0 已实现

- 真实 IronPLC v0.241.0 后端：校验、编译 `.iplc`、模拟时间执行、逐周期轨迹归一化与真实能力报告。
- 场景格式 `schema_version: "1.0"`、重复键拒绝、Pydantic + JSON Schema 双重校验；5 个完整工业案例、40 个独立用例、26 个人工审核缺陷样本。
- `AcceptanceEngine`、`AssertionEngine`、`RegressionEngine`、`TestQualityEngine`；确定性虚拟时钟、输入保持语义、扫描末采样、严格类型比较、浮点容差与隔离临时沙箱。
- JSONL 轨迹记录/重放/差异对比与 SHA-256 指纹；JSON 证据报告与自动转义的独立 HTML 报告。
- Python API、Typer CLI（`version`、`scenarios`、`show`、`doctor`、`backends`、`validate`、`compile`、`run`、`quality`、`compare`、`report`、`mcp-serve`）与 13 工具 MCP stdio 服务端。
- CI 工作流（Ubuntu 与 Windows，Python 3.12 与 3.13）：安装真实 IronPLC（Linux 校验 SHA-256，Windows 校验 SHA-512）、校验场景与 JSON Schema、核心层边界静态检查、覆盖率门禁测试、wheel 包内数据冒烟检查与虚拟逐扫描轨迹演示。CI 配置仅在注明范围内本地验证；Docker/CI 的实际执行需在托管环境完成。

### 尚未实现 / Roadmap

| 项目 | V0.1.0 状态 | 计划 |
|---|---|---|
| 外部交互式逐周期单步 IPC | **未实现**；`supports_interactive_step_ipc = false` | 不伪造支持；仅在验证 IronPLC 变量访问路径后重新评估 |
| OpenPLC 后端 | 未交付 | V0.2+ 路线：仅外部进程/容器隔离、回环/隔离通信，遵守 GPL 边界 |
| PLCSIM Advanced 后端 | 未交付 | V0.3 路线预留/stub |
| CODESYS 后端 | 未交付 | V0.4 路线预留/stub |
| 自动随机变异生成 | 未进入计分语料 | 仅可作候选探索；计分缺陷保持人工审核分类 |
| 真实 PLC / 现场总线 / 硬件 I/O | **永不计划** | 纯虚拟红线禁止 |
| 功能安全认证 | **未认证且永不宣称** | 不在范围内；安全系统须使用认证工具与有资质工程师 |

### V0.1 后端已知限制

- **无原生外部逐周期激励 API：** IronPLC v0.241.0 的 `ironplcmcp run` 拒绝 `stimuli`。PLC-FAT-Gym 通过编译型 IEC 61131-3 激励测试台注入按扫描号预排的输入；输入只能在编译好的扫描边界改变，不支持运行中外部闭环反馈。
- **IronPLC 运行时上限：** 每次 `execute` 最多 1,000 条轨迹样本、64 个跟踪变量、60,000 ms 模拟时间、5,000 ms 服务器墙钟。PLC-FAT-Gym 的硬上限为 1,000 扫描、60,000 ms 模拟时长、5 s 墙钟超时（与 IronPLC MCP 上限对齐）、8 MiB 轨迹预算与 256 KiB 候选源码。超限一律显式失败，轨迹绝不静默截断。
- **单容器单 PROGRAM：** IronPLC 当前每个容器只运行一个 `PROGRAM` 实例。含 `TON`、`CTU` 等标准功能块的状态程序请写成 `PROGRAM Main`；内部实例化 FB 的 `FUNCTION_BLOCK` 候选可能触发 IronPLC codegen `P9999`。复合时间字面量（如 `T#1s500ms`）被解析器拒绝，应写成 `T#1500ms`。
- **轨迹类型覆盖：** IronPLC 轨迹无法直接渲染结构体、数组、FB 实例或引用；场景 I/O 应围绕基本类型设计。

## 安全与认证边界

> **PLC-FAT-Gym 是面向 AI Agent 的虚拟调试研究与实训验收基础设施。本工具仅在隔离的虚拟软件 PLC 环境中运行候选 IEC 61131-3 Structured Text 程序并按场景执行验收断言。本工具不具备 IEC 61508、IEC 62061、ISO 13849 或任何其他工业功能安全标准的认证、评估或合格评定；不得用于设计、验证、批准或放行任何安全相关控制系统/安全功能；不可替代真实工业现场的硬件在环测试（HIL）、安全 PLC 认证及现场工厂验收/现场验收测试（FAT/SAT）。任何真实产线的部署、调试或安全决策必须由具备资质的工程师与相应认证流程完成。**

关键边界（规范性全文见 [docs/safety-boundaries.md](docs/safety-boundaries.md)）：

- **纯粹虚拟：** 不连接生产 PLC、现场总线、真实执行器、串口/USB 设备或硬件下载路径；不存在 `--host`、`--plc-ip`、`--url` 或网段扫描/设备发现能力。
- **AI 代码视为不可信输入：** 候选 ST 程序按不可信输入处理。每次运行使用独立临时会话、安全文件名/标识符校验、源码大小与时长上限、输出/轨迹上限和结构化诊断；HTML 报告对不可信文本做严格转义。
- **不构成安全放行：** `ACCEPTED` 只表示某候选程序在固定的虚拟后端版本、方言、场景版本与时间线下通过确定性断言，不代表真实设备、其他编译器/方言、HIL、SIL/PL 等级或现场安全结论。

## 文档索引

| 文档 | 内容 |
|---|---|
| [docs/research.md](docs/research.md) | 带日期的生态调研、竞品/文献对比、许可证兼容分析与证据索引 |
| [docs/architecture.md](docs/architecture.md) | V0.1.0 已落地架构：模块图、分层契约、资源上限与打包 |
| [docs/backend-adapter.md](docs/backend-adapter.md) | IronPLC v0.241.0 真实后端实测、能力探测、激励测试台设计与适配 API |
| [docs/scenario-format.md](docs/scenario-format.md) | 场景格式 `schema_version: "1.0"`、YAML 目录、断言/用例语义与缺陷分类口径 |
| [docs/mcp-tools.md](docs/mcp-tools.md) | 13 个 MCP 工具的输入/输出、错误处理、资源限制与客户端配置 |
| [docs/safety-boundaries.md](docs/safety-boundaries.md) | 纯虚拟红线、不可信 AI 代码隔离与功能安全免责声明 |

## 贡献、安全与许可

欢迎贡献新的工业案例、人工审核缺陷样本、后端适配器与文档。提交 PR 前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，并遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)；安全问题请按 [SECURITY.md](SECURITY.md) 私下上报。

版本变更见 [CHANGELOG.md](CHANGELOG.md)。本项目采用 [MIT License](LICENSE)，第三方依赖核对说明附在该文件末尾。
