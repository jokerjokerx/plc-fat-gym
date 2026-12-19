# PLC-FAT-Gym 安全与隔离边界规范

> **文档编号**: DOC-SAFETY-001
> **状态**: V0.1.0 发布基线（与实现、测试同步校验）
> **版本**: 0.1.0
> **维护**: PLC-FAT-Gym 维护者
> **关联文档**: [architecture.md](architecture.md)（as-built 架构）、[research.md](research.md)（许可证与竞品事实）
> **约束级别**: 本文档中的“红线”条款为架构级不变量；实现、测试、CLI、MCP、发布文档均不得违反。

---

## 0. 核心立场（TL;DR）

1. **PLC-FAT-Gym 只连接隔离的虚拟软件 PLC 后端，永远不连接真实生产 PLC、工业现场总线、真实执行器或真实硬件。**
2. **AI 生成的候选 ST 程序是不可信输入。** 必须在独立临时会话、受控子进程与硬资源上限内编译/执行；越界、超时、超量输出必须被拒绝、终止或截断，并以受控错误/状态记录。
3. **本工具是面向 AI Agent 的虚拟调试研究与实训验收基础设施，不是功能安全工具。** 不具备 IEC 61508、IEC 62061、ISO 13849 等工业功能安全认证，不可替代真实 HIL 测试、安全 PLC 认证及现场 FAT/SAT。

---

## 1. 纯虚拟环境红线（Pure-Virtual Red Lines）

### 1.1 允许的后端范围

只允许对接**隔离的虚拟软件 PLC 运行时**，且必须通过受控 `BackendAdapter` 契约（[architecture.md](architecture.md) §4）访问：

| 后端类型 | 当前状态与约束 |
|---|---|
| 本地隔离的虚拟软件 PLC — **IronPLC v0.241.0** | V0.1 唯一注册并交付的后端（`_AVAILABLE_BACKENDS = ("ironplc",)`）；本地子进程 + `ironplcmcp` stdio；无监听端口；工具链 pin 版本并校验发布资产哈希 |
| 未来外部进程/容器的开源软 PLC（如 OpenPLC） | 仅路线图；V0.1 未交付、未链接、未内置。接入前必须重新评审，只允许容器内/回环通信、GPL 隔离，不得启用真实 I/O 驱动或接触物理接口 |
| 未来虚拟编译/仿真后端（PLCSIM Advanced、CODESYS 等） | 仅路线图；V0.1 无对应 adapter、无 stub id、无法被 `get_backend` 解析。接入前必须重新评审安全边界 |

### 1.2 明确禁止的能力（红线，任何版本不得实现）

| 禁止项 | 具体禁止行为 | 说明 |
|---|---|---|
| 真实生产 PLC 连接 | 连接真实 PLC 的 IP/主机名/串口、上传/下载真实 PLC 程序、读取/修改真实 PLC 的内存或运行状态、SSH/远程会话到真实控制器 | 不提供 `--plc-ip`、`--host`、`--url`、`--port` 类连接真实目标的 CLI/SDK/MCP 参数；不自动发现网段设备 |
| 现场总线/工业协议扫描 | Modbus TCP/RTU 局域网扫描或写站、Profinet、EtherCAT、OPC-UA 生产连接/发现、EtherNet/IP、S7 PUT/GET、SLMP、ADS 等任何现场/工业网络探测或控制 | 即使 IronPLC/OpenPLC 本身支持 Modbus 等，本项目也不将其暴露为外部扫描或现场写入能力；未来 OpenPLC 适配仅允许回环/容器内部受控实验通信且不得桥接到物理接口 |
| 硬件程序下载 | 向真实 PLC、远程 I/O、嵌入式控制板、软 PLC 宿主机上的真实 I/O 设备烧录/下载程序或固件 | 本项目只调用虚拟运行时执行 `.iplc`/容器内程序；不能提供硬件传输层 |
| 真实执行器写入 | 写入真实继电器、阀门、电机、机器人、安全 PLC 输出、物理 I/O 模块；强制真实物理输出 | 场景输入/输出仅存在于虚拟运行时的内存/模拟 I/O 映像中；不接真实硬件 I/O 驱动 |
| 真实设备安全功能验证 | 用本工具输出作为安全 PLC/安全功能（急停、光幕、安全门、STO 等）的认证或放行证据 | 见 §3 认证边界 |
| 外部工业网络攻击面 | 端口扫描、凭据猜解、暴力破解、漏洞利用、DoS、固件提取、横向移动 | 不属于本项目任务；不实现、不提供参数、不打包工具 |

> **术语澄清（对齐项目定位）**：本项目中的 `FAT`/`SAT` 仅指**纯虚拟仿真环境内的 Factory/Site Acceptance Test 方法与验收案例库**；不表示真实工厂现场验收、不连接真实产线、不替代持有资质的第三方现场验收。

### 1.3 架构级强制措施

1. **Adapter 白名单**：V0.1 的 `backends/__init__.py` 只允许 `_AVAILABLE_BACKENDS = ("ironplc",)`，`get_backend` 对未知 id 显式报错；CLI/SDK/MCP 的运行时参数只能解析到显式注册的 adapter id，禁止通过 `runtime=module.path` 等动态导入任意模块或任意网络地址。未来后端 id 必须先在代码与本文档中登记并评审。
2. **无网络目标参数**：Scenario YAML v1.0 schema（`extra="forbid"`）不含 `host`、`ip`、`port`、`url`、`endpoint` 等字段；CLI 与 MCP 工具不接受真实目标地址参数；MCP 工具集只接受受管本地 scenario id、候选源码与 run/program 标识。`environment.supported_scan_intervals` 只约束扫描周期选择，不是目标地址参数。
3. **进程/网络边界**：V0.1 仅通过本地子进程 `ironplcmcp` 的 stdio JSON-RPC 与 IronPLC 交互，不监听网络端口、不向宿主机外发送数据。未来任何外部后端只允许本机回环（`127.0.0.1`/`localhost`）或容器内部受控通道；不得绑定 `0.0.0.0`，不得在适配器外发起任意出站连接。
4. **禁止真实 I/O 驱动**：任何适配不得启用会连接物理设备的硬件 I/O 驱动、现场总线主/从站；只允许纯模拟 I/O（内存映像/虚拟寄存器）。不得透传宿主机 `/dev`、串口、USB 或工业网卡到后端容器。
5. **依赖与测试护栏**：
   - 受保护核心层（core、backends、verification、scenarios、trace、reports）不得导入 MCP SDK，也不得引入 Modbus/OPC-UA/网络扫描/SSH/固件下载等依赖或目标参数；CI 静态护栏强制检查（`.github/workflows/ci.yml`）；
   - pytest 套件包含路径穿越、会话清理、源码大小、limits、UNSUPPORTED、CLI 目标参数负向、MCP 工具 schema、HTML 转义等测试；
   - CI **尚未**运行操作系统级的非回环网络监控、容器逃逸测试或 cgroup 验证；这些是已记录的残余风险（见 §4），不得在发布说明中宣称已验证；
   - CLI `--help`/`version`、MCP tool description、HTML 报告 footer、README 与包元数据必须包含边界声明（见 §3.3）。
6. **依赖最小化**：运行期依赖见 `pyproject.toml` 与 `uv.lock`；`mcp>=2.0,<3` 仅用于 `mcp_server` 接入层，核心层保持协议无关。

---

## 2. 不可信 AI 生成代码执行隔离

### 2.1 威胁模型与已落地控制

候选 IEC 61131-3 ST 程序由 AI Agent 或外部人员生成，**不可信**。不得信任其内容、注释、字符串、文件名、输出体积、执行时长或资源使用。下表区分**当前已落地控制**与残余缺口：

| 威胁 | 当前控制（V0.1） | 残余缺口/说明 |
|---|---|---|
| 路径穿越/任意文件读取 | 场景/用例/样本 ID 与文件名白名单；候选只通过受控源副本进入会话；场景包加载时对 `scenario.yaml`、`tests.yaml`、`reference.st`、清单/缺陷样本做目录包含校验并拒绝符号链接越界；见 `scenarios/schema.py`、`scenarios/validator.py`、`scenarios/loader.py`、`core/session.py`；负向测试覆盖 `../`、绝对路径、盘符、保留设备名与符号链接越界 | Python 进程内校验，不是内核级沙箱；文件解析与使用之间仍有 TOCTOU 竞态残余 |
| 沙箱逃逸/宿主访问 | 每次运行独立临时目录与运行标识；候选以复制方式落盘于会话内；子进程工作目录在会话内；结束后清理；IronPLC 子进程环境由适配层按白名单构造（不继承全量宿主环境、不注入测试凭据），`TEMP`/`TMP`/`TMPDIR` 指向会话目录 | 子进程仍以同一用户运行，可访问该用户可读的宿主文件；这是本地单用户工具的已知限制；不使用 OS 容器/虚拟机隔离 IronPLC 进程 |
| 无限循环/长时间运行 | `ExecutionLimits` 硬上限 1,000 扫描、60,000 ms 仿真时长、5.0 s 墙钟超时；引擎与 MCP 客户端在超时后终止调用并清理进程组；超时记为 `TIMEOUT`→`ERROR`；超出扫描/时长上限的能力协商返回 `UNSUPPORTED` | 候选代码仍在 IronPLC 进程内执行；极端内存耗尽可能先于墙钟超时导致子进程被杀，需由部署层资源限制兜底 |
| 运行时 trap/异常 | 后端把编译/运行诊断转为结构化 `Diagnostic` 与 `BackendExecutionResult`；框架不因候选错误崩溃；结果映射为 `ERROR`/`UNSUPPORTED`/`REJECTED` | 依赖 IronPLC 自身健壮性；上游缺陷按第三方问题跟踪 |
| 资源耗尽/内存炸弹 | 源码 ≤256 KiB；trace ≤1,000 行、8 MiB；变量 ≤64；仿真时长/扫描/墙钟硬上限；工具返回对 trace 行数与错误文本有界 | V0.1 不设置 cgroup/RLIMIT 级内存上限；大数组/字符串在编译/执行中的内存占用由 IronPLC 进程与部署环境约束 |
| 输出/日志 Flood | `TraceRecorder` 按字节累计并在超限时抛 `TraceLimitExceeded`；MCP 客户端 stdout 单行上限 8 MiB、内部队列上限 8 条，超限或超时会终止并重启 MCP 子进程；MCP 工具返回限制 trace 行数并截断错误文本；HTML/JSON 报告有界；不把截断的 trace 当作完整证据通过 | MCP stderr 只保留最近 40 行尾部用于诊断，单行不设独立上限；依赖进程资源限制兜底 |
| 非法编译产物/轨迹注入 | trace 由引擎按结构化字段生成并 schema 校验；JSON 输出结构化；HTML 对所有不可信字符串转义且自包含；报告无外部资源/脚本 | 控制台与诊断可能回显受控长度的候选文本，使用方须视为不可信数据（见 SECURITY.md） |
| 并发/会话串扰 | 每次运行独立会话、每用例 `backend.reset()`、每次运行 `close()` 释放 MCP 子进程与临时目录；不共享跨运行可变全局状态 | 未宣称并发多租户安全；MCP stdio 为单操作者本地进程 |
| 供应链/依赖风险 | `uv.lock` 锁定依赖；IronPLC v0.241.0 固定版本；Docker/CI 校验发布资产（Linux SHA-256、Windows SHA-512）；CI 静态护栏禁止新增网络/PLC 依赖 | GitHub Actions 仍按 tag 引用（未按 commit SHA pin），可重复性风险记录于 SECURITY.md |

### 2.2 沙箱与资源上限（实现值）

以下数值与 `src/plc_fat_gym/core/session.py` 的 `ExecutionLimits`、`src/plc_fat_gym/backends/ironplc.py` 的能力上限一致：

| 控制项 | 实现/要求 |
|---|---|
| 独立临时目录 | 每次运行由 `tempfile.mkdtemp(prefix="plc-fat-gym-", ...)` 创建独立会话目录，并在 finally 清理；运行态临时文件不写入仓库工作区。持久化证据只写入显式 artifacts 目录（默认 `./artifacts`） |
| 路径规范化与穿越防护 | 逻辑文件名限安全单层名；解析后必须位于会话根内（`Path.resolve()` + 包含校验）；越界抛 `SandboxViolationError` 并记为受控错误；拒绝绝对路径、盘符、控制字符、保留设备名 |
| 最大仿真时长 | 场景 `environment.scan_interval_ms`（1–10000）与 `environment.duration_ms`（1–60000）；`ExecutionLimits.hard_max_duration_ms = 60000`；候选用例不得超出场景/引擎上限 |
| 最大扫描周期数 | 场景 `environment.max_scans ≤ 1000`（缺省 `min(1000, max(1, duration_ms // scan_interval_ms))`）；`ExecutionLimits.hard_max_scans = 1000`；IronPLC MCP 上限 1,000 trace samples；超出扫描/时长上限的用例返回 `UNSUPPORTED` |
| 扫描周期选择 | 优先级：显式 API/CLI 参数 > 用例 `scan_interval_ms` > 场景 `environment.scan_interval_ms`；若场景声明 `supported_scan_intervals` 非空，显式周期必须属于该列表，否则明确报错并以非零状态退出，绝不静默重解释为 `REJECTED` |
| 墙钟超时强杀 | `ExecutionLimits.wall_clock_timeout_s = 5.0`（可配置，>0 且 ≤5.0 s）；`ExecutionRequest.timeout_seconds` 默认 5.0；超时终止后端调用/子进程并记 `TIMEOUT`；IronPLC 服务端另有 5,000 ms 墙钟上限 |
| 输出轨迹大小上限 | `ExecutionLimits.max_trace_bytes = 8 MiB`；`TraceRecorder` 逐行累计，超限抛 `TraceLimitExceeded` 并按错误/限流结果处理；不得截断后当完整证据 |
| 适配器/工具输出 | MCP 客户端限制 stdout 单行 8 MiB 与响应队列 8 条；MCP 工具限制单次返回的 trace 行数（默认/上限见 `mcp_server/tools.py`）并截断错误文本；诊断列表与单条消息有长度边界（最长错误文本 600 字符）；stderr 仅保留最近 40 行尾部 |
| 文件访问隔离 | 候选以只读源副本进入会话；子进程 cwd 在会话内；不挂载宿主目录；不接入真实 I/O；会话结束由 `close()` 释放 |
| 清理与孤儿进程 | 成功/失败/取消后都在 finally 调用后端 `close()` 与临时目录清理；IronPLC 子进程由 MCP 客户端关闭；清理测试见 `tests/unit/test_core_and_verification.py` |
| 访问审计 | 运行产物 `artifacts/<run_id>/result.json` 记录 run_id、场景/候选 SHA-256 指纹、逐用例结果与终止原因/诊断；原始 JSON 可能包含受管产物的本机绝对路径，供取证定位，证据内容可被 MCP 工具读取；对外分享前另存副本并检查、脱敏，不修改原始证据 |

### 2.3 编译/执行环境（后端）安全要求

- **IronPLC（V0.1，当前唯一后端）**：通过本地子进程 `ironplcmcp` stdio 调用；无网络监听；适配器把候选与生成的确定性激励测试台写入会话目录；工具链由 `PLC_FAT_GYM_IRONPLC_DIR`、`.tools/ironplc` 或 `PATH` 固定位置解析；`close()` 释放 MCP 会话与子进程；MCP 日志不污染 stdout；**不向宿主机外发送数据**。
- **未来 OpenPLC 等外部后端**：必须运行在隔离容器/专用外部进程；仅暴露回环端口；不得映射真实工业接口/USB/串口/现场总线设备；镜像内 GPL 二进制遵守许可；容器资源上限与墙钟强杀；不得允许容器访问宿主文件系统（除只读工作目录/必要卷）；禁用硬件 I/O 驱动。V0.1 未实现此类后端。
- **通用**：后端被视为受信任软件（需版本锁定/哈希校验），但候选程序始终是不可信数据；后端崩溃不得导致测试框架无界崩溃或泄漏资源。
- **输出消毒**：MCP/CLI 的结构化结果与 JSON 报告是机器格式；HTML 报告对所有候选/诊断文本使用 `html.escape`；日志与异常消息中的候选文本有界截断。诊断可能回显候选文本，跨系统渲染时须按不可信数据处理。

### 2.4 安全验证要求（发布前负向清单）

以下为必须覆盖的负向验证项；**本清单是发布要求，不等于全部已自动化通过**。当前覆盖与残余缺口见 §4：

1. 路径穿越：程序/场景 ID 为 `../x.st`、`/etc/passwd`、`C:\x`、`..\\x`、`NUL`、`CON`、超长/含 NUL/控制字符 → 被拒绝，沙箱外文件未被读取/写入；
2. 符号链接越界：会话内 symlink 指向宿主文件 → 拒绝；
3. 墙钟超时：后端挂起/超时 → 调用被终止、返回受控错误、临时目录清理；
4. Trace 超限：超量 trace → 停止并报限流/错误，无截断伪装 PASS；
5. 超长扫描/模拟时间：超过 `ExecutionLimits.hard_max_scans` / `hard_max_duration_ms` → 校验/协商拒绝或 `UNSUPPORTED`；
6. 无真实网络：MCP/CLI schema 不含 host/url/ip/port 目标参数；IronPLC 仅本地 stdio，不建立监听；
7. 清理：异常/取消后进程无残留、会话目录已删除；
8. 能力缺失：不支持的能力/后端必须返回 `UNSUPPORTED`，不产生伪造结果（V0.1 无 stub 后端）；
9. 日志注入：候选/诊断含 `\x1b` 终端转义、HTML `<script>` → 报告/HTML 输出转义、不会执行；
10. 环境变量/凭据：子进程环境中不注入测试伪凭据或宿主秘密变量。

---

## 3. 工程免责声明与安全认证边界

### 3.1 标准声明（必须随发布物保留）

中文版本：

> **PLC-FAT-Gym 是面向 AI Agent 的虚拟调试研究与实训验收基础设施。本工具仅在隔离的虚拟软件 PLC 环境中运行候选 IEC 61131-3 Structured Text 程序并按场景执行验收断言。本工具不具备 IEC 61508、IEC 62061、ISO 13849 或任何其他工业功能安全标准的认证、评估或合格评定；不得用于设计、验证、批准或放行任何安全相关控制系统/安全功能；不可替代真实工业现场的硬件在环测试（HIL）、安全 PLC 认证及现场工厂验收/现场验收测试（FAT/SAT）。任何真实产线的部署、调试或安全决策必须由具备资质的工程师与相应认证流程完成。**

English version (for README / MCP tool descriptions / HTML footer):

> **PLC-FAT-Gym is a virtual commissioning research and training acceptance infrastructure for AI agents. It executes candidate IEC 61131-3 Structured Text programs only in isolated virtual software PLC backends and evaluates deterministic scenario assertions. It is NOT certified, assessed, or approved under IEC 61508, IEC 62061, ISO 13849, or any other functional safety standard. It must not be used to design, validate, approve, or release any safety-related control system or safety function. It is not a substitute for hardware-in-the-loop (HIL) testing, certified safety PLCs, factory acceptance testing (FAT), or site acceptance testing (SAT) on real industrial sites.**

### 3.2 认证边界细化

| 项目 | PLC-FAT-Gym 的定位 |
|---|---|
| IEC 61508（功能安全一般标准） | **无认证/无评估/无符合性声明**；不作为 SIL 判定依据 |
| IEC 62061（机械安全控制系统） | **无认证/无评估**；不用于安全功能 SIL 验证 |
| ISO 13849（机械安全控制系统部件） | **无认证/无评估**；不用于 PL 等级判定 |
| IEC 61131-3 语言符合性 | 本工具不声称候选程序符合标准；后端（如 IronPLC）亦不声称完整 conformance；trace 测试仅是该维度的一种软件行为证据，不等于认证 |
| HIL（硬件在环） | **不可替代**：本工具不接真实控制器/硬件 I/O；结果只反映虚拟后端中的语义行为 |
| 安全 PLC 认证 | **不可替代**：不验证安全认证硬件/安全运行时/安全指令 |
| 现场 FAT / SAT | **不可替代**：虚拟 FAT 是研发/实训/预验证证据；真实现场验收须由有资质人员按适用法规/标准执行 |
| 真实工厂/产线决策 | 仅作虚拟调试参考；任何真实设备改动/安全决策须另行具备资质与认证的评审 |

### 3.3 声明出现位置（强制）

以下位置必须包含或链接本免责声明（不可仅在仓库深处）：

1. 仓库 `README.md`（显著位置、独立 “Safety & Certification Boundary” 章节）与 `README.zh-CN.md` 对应章节；
2. CLI `plc-fat-gym --help` 尾部、`plc-fat-gym version` 输出；
3. MCP Server 每个工具 description 尾部的缩写边界声明（`SAFETY_NOTE`）；
4. HTML 验收/质量报告 footer（内嵌完整边界声明并注明 `docs/safety-boundaries.md`；报告保持自包含，不依赖外部链接）；
5. Python 包 `__init__` docstring；PyPI 元数据描述（`pyproject.toml` description/README）；
6. `docs/safety-boundaries.md`（本文件）。

### 3.4 对使用者的边界提示（非安全担保）

- 验收结论（`ACCEPTED`/`REJECTED`/`ERROR`/`UNSUPPORTED`/`INCONCLUSIVE`；用例级 `PASS`/`FAIL`/`ERROR`/`UNSUPPORTED`/`INCONCLUSIVE`）仅代表把候选程序在**指定虚拟运行时版本/方言选项/场景时间线**下执行并按**确定性断言**求值得到的软件行为证据；
- `PASS`/`ACCEPTED` 不代表程序在真实设备、不同编译器版本、其他 IEC 61131-3 方言、不同扫描周期/调度环境或安全相关场景中正确；
- 场景库与缺陷语料需人工审签；AI 生成的期望值/断言不是安全担保（参考 `docs/research.md` 中 conformance traces 的 provenance 教训）；
- 若用户将本工具用于真实设备或受监管场景，该用途与后果完全超出本工具的设计与认证边界。

---

## 4. 与实现的映射（证据与缺口）

| 安全条款 | 实现落点 | 现有证据 / 残余缺口 |
|---|---|---|
| 纯虚拟后端 allowlist / 无目标参数 | `src/plc_fat_gym/backends/__init__.py`（`_AVAILABLE_BACKENDS = ("ironplc",)`，未知 id 抛错）；`backends/ironplc.py` 仅本地 stdio；`cli.py`、`mcp_server/` 的 schema | `tests/unit/test_core_and_verification.py`（registry/schema）；`tests/unit/test_reports_and_cli.py`（CLI 无 `--host/--ip/--port/--url/--endpoint` 负向）；`tests/unit/test_mcp_tools_service.py`、`tests/integration/test_mcp_protocol.py`；未做 OS 级网络监控 |
| 防路径穿越、独立会话 | `scenarios/schema.py`、`scenarios/validator.py`、`scenarios/loader.py`；`core/session.py` | `tests/unit/test_core_and_verification.py` 覆盖穿越、绝对路径、源码大小、会话清理；`tests/unit/test_review_audit_fixes.py` 覆盖符号链接越界、YAML 大小/别名上限；无内核级逃逸测试，TOCTOU 竞态仍属残余 |
| 仿真时长/扫描数/墙钟/输出上限 | `core/session.py`（`ExecutionLimits`）、`core/engine.py`、`trace/recorder.py`、`backends/ironplc.py` | `tests/unit/test_core_and_verification.py`、`tests/unit/test_properties.py`、`tests/integration/test_ironplc_backend.py`；无 cgroup/RLIMIT 测试 |
| 能力协商（不伪造支持） | `backends/capabilities.py`、`backends/ironplc.py`（`supports_interactive_step_ipc=false` 等）；V0.1 无 stub 后端 | `tests/integration/test_ironplc_backend.py`；`tests/integration/test_review_test_fixes.py`（review 修复回归）；未来后端的 stub 合同尚未定义 |
| 输出消毒/HTML 转义/自包含报告 | `reports/html_report.py`、`reports/json_report.py`、`mcp_server/tools.py` | `tests/unit/test_reports_and_cli.py` 检查无 `<script>`/外链、转义与控制字符；MCP 结果字段由 `test_mcp_tools_service.py` 覆盖 |
| 免责声明位置 | README（独立 Safety 章节）、CLI help/version、MCP `SAFETY_NOTE`、HTML footer、`__init__` docstring、`pyproject.toml` description、本文件 | 发布前须以实际命令与产物复核（`plc-fat-gym --help`、`version`、`run --html`、MCP tool descriptions）；`tests/unit/test_reports_and_cli.py` 覆盖 HTML/CLI 的部分断言 |
| 扫描周期边界 | `scenarios/schema.py`（`supported_scan_intervals`）、`core/engine.py`、`cli.py` | 场景声明与 run/quality 拒绝逻辑由 `tests/integration/test_review_test_fixes.py` 等回归覆盖；该字段语义见 `docs/scenario-format.md` |
| GPL/无许可隔离 | `docs/research.md` §5、`LICENSE`；无 GPL 依赖；未来 GPL 后端仅外部进程 | 依赖/许可证审计为静态比对，未进行法律意见审查 |
| 隔离增强缺口 | — | 未做 OS 级网络监控、容器/VM 级隔离、内存 cgroup、Windows 非 ASCII 路径竞态实测；审查环境无 Docker，镜像构建与运行待在具备 Docker 的宿主机/CI 验证 |

---

## 5. 违规响应与升级

- 发现实现/依赖/文档突破本规范红线：立即标记为 **release blocker**，不得发布；移除违规代码/接口/依赖；
- 任何新增外部连接能力（包括未来 V0.2 OpenPLC 对接）必须先在 `docs/safety-boundaries.md` 重新评审并更新架构文档与测试，再进入实现；
- 现有 CI 静态护栏与 pytest 必须通过；§2.4 中尚未自动化的项必须在发布说明中明确标注为残余风险，不得宣称已验证；需要新增自动化后再进入实现/发布；
- 本规范与 `docs/research.md`（许可证约束）、`docs/architecture.md`（接口契约）冲突时，以更严格的安全/许可证约束为准，并同步修订文档。

---

*本文件是 PLC-FAT-Gym V0.1.0 安全边界的发布基线；所有接入层、适配层、测试与文档必须遵循。*
