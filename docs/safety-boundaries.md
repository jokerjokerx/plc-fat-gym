# PLC-FAT-Gym 安全与隔离边界规范

> **文档编号**: DOC-SAFETY-001  
> **状态**: Wave 1 基线（强制约束）  
> **版本**: 0.1  
> **撰写**: Agent-1（系统架构师）  
> **关联文档**: `docs/architecture.md`（架构与模块契约）、`docs/research.md`（许可证与竞品事实）  
> **约束级别**: 本文档中的“红线”条款为架构级不变量；实现、测试、CLI、MCP、发布文档均不得违反。

---

## 0. 核心立场（TL;DR）

1. **PLC-FAT-Gym 只连接隔离的虚拟软件 PLC 后端，永远不连接真实生产 PLC、工业现场总线、真实执行器或真实硬件。**
2. **AI 生成的候选 ST 程序是不可信输入。** 必须在其独立的临时沙箱、受控子进程与硬资源上限内编译/执行，任何越界、超时、超量输出都必须被截断/强杀并记录为受控错误。
3. **本工具是面向 AI Agent 的虚拟调试研究与实训验收基础设施，不是功能安全工具。** 不具备 IEC 61508、IEC 62061、ISO 13849 等工业功能安全认证，不可替代真实 HIL 测试、安全 PLC 认证及现场 FAT/SAT。

---

## 1. 纯虚拟环境红线（Pure-Virtual Red Lines）

### 1.1 允许的后端范围

只允许对接**隔离的虚拟软件 PLC 运行时**，且必须通过受控 `PLC Runtime Adapter Protocol`（`docs/architecture.md` §6）访问：

| 允许的后端类型 | 示例 | 约束 |
|---|---|---|
| 本地隔离的虚拟软件 PLC | V0.1 IronPLC（本地子进程/MCP stdio） | 默认零网络监听；不连接现场设备；二进制/依赖 pin 版本 |
| 受控外部进程/容器的开源软 PLC | V0.2 OpenPLC Runtime（仅外部进程/容器 + 回环 REST/CLI） | 只允许容器内/回环通信；GPL 隔离；不得映射或接触真实硬件接口；不得启用真实 I/O 驱动连接物理设备 |
| 预留虚拟编译/仿真后端 | V0.3 PLCSIM Advanced、V0.4 CODESYS（stub/未来接入） | 接入前必须重新评审安全边界；当前仅 `UNSUPPORTED` 占位 |

### 1.2 明确禁止的能力（红线，任何版本不得实现）

| 禁止项 | 具体禁止行为 | 说明 |
|---|---|---|
| 真实生产 PLC 连接 | 连接真实 PLC 的 IP/主机名/串口、上传/下载真实 PLC 程序、读取/修改真实 PLC 的内存或运行状态、SSH/远程会话到真实控制器 | 不提供 `--plc-ip`、`--host`、`--url`、`--port` 类连接真实目标的 CLI/SDK/MCP 参数；不自动发现网段设备 |
| 现场总线/工业协议扫描 | Modbus TCP/RTU 局域网扫描或写站、Profinet、EtherCAT、OPC-UA 生产连接/发现、EtherNet/IP、S7 PUT/GET、SLMP、ADS 等任何现场/工业网络探测或控制 | 即使 IronPLC/OpenPLC 本身支持 Modbus 等，本项目也不将其暴露为外部扫描或现场写入能力；OpenPLC 适配仅允许回环/容器内部受控实验通信且不得桥接到物理接口 |
| 硬件程序下载 | 向真实 PLC、远程 I/O、嵌入式控制板、软 PLC 宿主机上的真实 I/O 设备烧录/下载程序或固件 | 本项目只调用虚拟运行时执行 `.iplc`/容器内程序；不能提供硬件传输层 |
| 真实执行器写入 | 写入真实继电器、阀门、电机、机器人、安全 PLC 输出、物理 I/O 模块；强制真实物理输出 | 场景输入/输出仅存在于虚拟运行时的内存/模拟 I/O 映像中；不接真实硬件 I/O 驱动 |
| 真实设备安全功能验证 | 用本工具输出作为安全 PLC/安全功能（急停、光幕、安全门、STO 等）的认证或放行证据 | 见 §3 认证边界 |
| 外部工业网络攻击面 | 端口扫描、凭据猜解、暴力破解、漏洞利用、DoS、固件提取、横向移动 | 不属于本项目任务；不实现、不提供参数、不打包工具 |

> **术语澄清（对齐项目定位）**：本项目中的 `FAT`/`SAT` 仅指**纯虚拟仿真环境内的 Factory/Site Acceptance Test 方法与验收案例库**；不表示真实工厂现场验收、不连接真实产线、不替代持有资质的第三方现场验收。

### 1.3 架构级强制措施

为防止红线被无意突破，实现必须落实以下约束：

1. **Adapter 白名单（`AdapterRegistry`）**：CLI/SDK/MCP 的 `runtime` 参数只能解析到显式注册的 adapter id（`ironplc`、`openplc`、`plcsim`、`codesys` stub）；禁止通过 `runtime=module.path` 等动态导入任意模块或任意网络地址。
2. **无网络目标参数**：Scenario YAML v0.1 schema（`extra="forbid"`）不含 `host`、`ip`、`port`、`url`、`endpoint` 等字段；CLI 与 MCP 工具不接受真实目标地址参数；MCP 工具集只接受受管本地 scenario id/run id。
3. **回环/容器边界**：任何后端通信只允许本机回环（`127.0.0.1` / `localhost`）或容器内部受控通道；不得绑定 `0.0.0.0` 对局域网暴露；不得在适配器外发起任意出站连接。
4. **禁止真实 I/O 驱动**：OpenPLC/其他运行时适配不得启用会连接物理设备的硬件 I/O 驱动、现场总线主/从站；只允许纯模拟 I/O（内存映像/虚拟寄存器）。不得透传宿主机 `/dev`、串口、USB 或工业网卡到后端容器。
5. **依赖与测试护栏**：
   - 核心/接入层代码不得包含 Modbus 扫描、OPC-UA 客户端发现、网络扫描、SSH、固件下载、硬件烧录等依赖或工具；
   - CI 安全测试包含静态检查（禁止新增网络扫描/套接字目标连接代码模式）与运行时测试（`run_scenario` 不产生非回环出站连接；MCP schema 无 host/url 参数；`.` 测试 `NotSupported` 对 stub 后端返回 `UNSUPPORTED`）；
   - 文档模板（CLI `--help`、MCP tool description、HTML 报告 footer、README）必须包含“纯虚拟环境、不连接真实 PLC/现场总线”的边界声明。

---

## 2. 不可信 AI 生成代码执行隔离

### 2.1 威胁模型（将候选程序视为不可信输入）

候选 IEC 61131-3 ST 程序由 AI Agent 或外部人员生成，**不可信**。不得信任其内容、注释、字符串、文件名、输出体积、执行时长或资源使用。威胁面至少包括：

| 威胁 | 候选行为/输入 | 必须的缓解 |
|---|---|---|
| 路径穿越/任意文件读取 | 源文件名或元数据携带 `../`、绝对路径、符号链接、Windows 盘符、`%2e%2e`、长路径、保留设备名（CON/NUL） | 逻辑文件名白名单 + 解析后必须在沙箱内；拒绝 `..`、绝对路径、分隔符、空字节；不跟随越界符号链接；沙箱外路径不可达 |
| 沙箱逃逸/宿主访问 | 依赖构建脚本/资源路径/相对路径读取宿主凭据、环境变量、用户目录 | 独立临时沙箱（`mkdtemp`）；子进程 `cwd=sandbox`；环境变量白名单；不透传凭据/代理/SSH key；禁用或隔离宿主文件访问；清理沙箱 |
| 无限循环/长时间运行 | 候选 ST 含死循环、巨大循环、等待外部输入、长定时器 | 最大模拟时长 + 最大扫描周期数（场景与 Engine 硬上限取 min）；子进程墙钟超时强制终止（含进程树 kill）；后端必须支持强制 kill；超时 → `ERROR` |
| 运行时 trap/异常 | 除零、数组越界、字符串越界、整数溢出、看门狗超时 | 由后端捕获并转化为诊断；归属 `error.source=candidate`；不使测试框架崩溃 |
| 资源耗尽/内存炸弹 | 大数组/字符串/递归/生成巨量变量、深度嵌套、大量编译单元 | 源文件大小上限、源文件数量上限、编译墙钟超时、后端内存/资源上限（如 Docker/cgroup 或 RLIMIT）、输出上限；Engine 硬上限 |
| 输出/日志 Flood（413/磁盘耗尽） | 候选或编译器输出海量诊断/trace/日志 | `max_trace_bytes`、`max_adapter_output_bytes`、stdout/stderr 截断上限；超限终止并报 `limit_exceeded`；trace 不得截断后当完整 |
| 非法编译产物/轨迹注入 | 候选内容包含伪造 JSONL、终端转义、HTML/JS、MCP 协议文本 | trace 由引擎按结构化字段生成并严格 schema 校验；报告 HTML 对所有不可信字符串转义；MCP 输出结构化 JSON，不直接拼终端控制序列/HTML；日志不写入原始 stdout 至 stdout wire |
| 并发/会话串扰 | 多个 Session 共享缓存/临时目录/后端容器状态（RETAIN/PERSISTENT/force） | 每 Session 独立沙箱与运行标识；每 Session 前 `reset()` 或新容器/新进程；不共享可变全局；后端缓存（如 `container_id`）按 Session 隔离并 `container_drop`/close |
| 供应链/依赖风险 | 被污染的第三方二进制/包 | 锁定版本/哈希；只从受信任源安装；不把 GPL/无许可代码混入；记录依赖清单 |

### 2.2 沙箱与资源上限（强制实现要求）

每个 `Session` 必须满足（对应 `docs/architecture.md` §7.3）：

| 控制项 | 要求 | 默认/硬上限（建议） |
|---|---|---|
| 独立临时目录 | `tempfile.mkdtemp(prefix="plc-fat-gym-", dir=<tmp_root>)`；每次运行唯一；仅当前用户可访问（权限收紧）；结束（成功/失败/取消）后 finally 删除 | 用系统临时根或 `EngineConfig.tmp_root`；禁止在仓库工作区落盘运行态 |
| 路径规范化与穿越防护 | 对所有来自场景/候选/API 的路径做 `Path.resolve()`；必须 `is_relative_to(sandbox_root)`；拒绝 `..`、绝对路径、符号链接越界；逻辑文件名只允许 ASCII `[A-Za-z0-9_.-]` 且不以 `.` 开头，长度≤256；拒绝保留设备名/NUL；候选内容只通过内存/受控写入沙箱（只读副本） | 任何越界 → `SandboxViolationError` → `ERROR(infrastructure/harness)`；不重试、不降级 |
| 最大模拟时长 | 由场景 `timing.max_scans × timing.scan_period_ms` 计算；向后端 `execute` 传入；Engine 硬上限 `hard_max_sim_ms` 限制；不可被场景放大 | 场景 ≤ `max_scans`；Engine 硬上限覆盖（如 60,000 ms / 10000 scans 参考，具体由 EngineConfig 固定并文档化） |
| 最大扫描周期数 | 场景 `timing.max_scans` 为正整数且不得超过 `Capabilities.max_scans` 与 Engine 硬上限；Engine 校验 trace 恰好 `max_scans` 条（或按明确终止条件） | 硬上限由 `EngineConfig.hard_max_scans` 统一约束；场景只能收紧 |
| 墙钟超时强杀 | `execute` 调用在子进程/后端客户端外层有 `limits.wall_clock_s` 超时（取场景值与 Engine 硬上限 min）；超时必须**强制终止**后端进程树（非仅中断线程），回收资源并记录 `timeout` | 缺省 30 s；硬上限如 120 s；可配置但发布默认不可关闭 |
| 输出轨迹大小上限 | `TraceRecorder` 逐行累加字节数；超过 `limits.max_trace_bytes` 立即抛 `TraceLimitExceeded` 并请求终止后端；不得继续写入/截断; | 缺省 8 MiB；超限 → `ERROR`/`limit_exceeded` |
| 适配器输出/日志上限 | MCP/子进程 stdout/stderr 读取有字节上限；超过截断/杀进程；日志写 stderr/文件而非核心 stdout | 缺省 2 MiB；诊断列表条目数与单条长度亦设上限 |
| 文件访问隔离 | 候选只读源副本；子进程工作目录沙箱；环境变量最小白名单（PATH/TMPDIR 等不可含凭据）；不挂载宿主目录；后端若需缓存（IronPLC container LRU）仅在会话生命周期内并由 `close`/`container_drop` 清理 | 无宿主敏感目录读写；无网络（除必需回环后端） |
| 清理与孤儿进程 | `finally` 中 `adapter.close()`：断开 MCP client、杀子进程树、`container_drop`、删除沙箱；超时/异常路径也执行；残留进程/临时目录检测测试 | 安全测试必须覆盖超时/异常后的清理验证 |
| 访问审计 | `run.json` 记录 `run_id`、scenario/program 哈希、sandbox 使用（仅相对标识）、limits 实际生效值、终止原因；不记录宿主敏感路径/凭据 | 默认不保留候选源码副本在沙箱外 |

### 2.3 编译/执行环境（后端）安全要求

- **IronPLC（V0.1）**：通过外部子进程/`ironplcmcp` stdio 调用；无网络监听；工作区只放候选与测试台源文件；固定可执行文件路径（`.tools`/安装包）；`container_drop` 释放缓存；子进程硬超时；MCP 日志不污染 stdout；**不向宿主机外发送数据**。
- **OpenPLC（V0.2）**：必须运行在隔离容器/专用外部进程；仅暴露回环端口；不得映射真实工业接口/USB/串口/现场总线设备；镜像内 GPL 二进制遵守许可；容器资源上限与墙钟强杀；不得允许容器访问宿主文件系统（除只读工作目录/必要卷）；默认不启用网络桥接对外服务；禁用硬件 I/O 驱动。
- **通用**：后端被视为受信任软件（需版本锁定/哈希校验），但候选程序始终是不可信数据；即便编译器/运行时本身存在漏洞，沙箱与进程/容器隔离限制爆炸半径；后端崩溃不得导致测试框架崩溃或泄漏资源。
- **MCP/CLI 输出消毒**：MCP 结果不包含未消毒终端控制序列/未转义 HTML；HTML 报告使用严格转义（`html.escape`）；日志/异常消息中的候选文本截断并有界。

### 2.4 安全验证要求（必须测试）

必须包含自动化测试（至少以下负向用例）：

1. 路径穿越：ProgramSource name 为 `../x.st`、`/etc/passwd`、`C:\x`、`..\\x`、`NUL`、`CON`、超长/含 NUL/非 ASCII 控制字符 → 被拒绝（`SandboxViolationError`/校验错误），沙箱外文件未被读取/写入；
2. 符号链接越界：sandbox 内 symlink 指向宿主文件 → 拒绝；`resolve()` 后校验；
3. 墙钟超时：后端模拟超时/挂起 → 进程树被杀、返回 `ERROR(infrastructure/timeout)`、临时目录清理；
4. Trace 超限：注入超量 trace → 停止并报 `limit_exceeded`，无截断伪装 PASS；
5. 超长扫描/模拟时间：超过 `EngineConfig.hard_max_scans` 的场景 → 校验/协商拒绝；
6. 无真实网络：运行一个场景时断言不存在非回环持久出站连接；MCP/CLI schema 不含 host/url/ip 参数；
7. 清理：异常/取消后进程无残留、sandbox 目录已删除；IronPLC `container_drop`/close 行为可观测；
8. 后端能力缺失：stub（PLCSIM/Codesys）返回 `UNSUPPORTED`，不产生运行副作用；
9. 日志注入：候选/诊断包含 `\x1b` 终端转义、HTML `<script>` → 报告/输出转义、不会执行；
10. 环境变量：子进程环境中不含测试注入的伪凭据（白名单验证）。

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

1. 仓库 `README.md`（显著位置、独立“Safety & Certification Boundary”章节）；
2. CLI `plc-fat-gym --help` 尾部、`plc-fat-gym version` 输出；
3. MCP Server tool descriptions 或 `get_safety_boundaries` tool（每个可能产生验收结论的 tool description 尾部提示）；
4. HTML 验收报告 footer（含链接到 `docs/safety-boundaries.md`）；
5. Python 包文档首页/`__init__` docstring；发布 PyPI 元数据描述；
6. `docs/safety-boundaries.md`（本文件）。

### 3.4 对使用者的边界提示（非安全担保）

- 验收结论（PASS/FAIL/ERROR/UNSUPPORTED/INCONCLUSIVE）仅代表把候选程序在**指定虚拟运行时版本/方言选项/场景时间线**下执行并按**确定性断言**求值得到的软件行为证据；
- `PASS` 不代表程序在真实设备、不同编译器版本、其他 IEC 61131-3 方言、不同扫描周期/调度环境或安全相关场景中正确；
- 场景库与缺陷语料需人工审签；AI 生成的期望值/断言不是安全担保（参考 `docs/research.md` 中 conformance traces 的 provenance 教训）；
- 若用户将本工具用于真实设备或受监管场景，该用途与后果完全超出本工具的设计与认证边界。

---

## 4. 与架构/实现的映射（控制清单）

| 安全条款 | 架构落点（`docs/architecture.md`） | 待实现/测试证据（需 2 号及后续成员补齐） |
|---|---|---|
| 纯虚拟后端 allowlist / 无 host 参数 | §6.1 AdapterRegistry；§8.1–8.3 SDK/CLI/MCP | registry 单元测试；CLI/MCP schema 无 host/url 测试；安全测试 #6 |
| 防路径穿越、独立沙箱 | §7.1、§7.3；`core/sandbox.py` | 安全测试 #1/#2/#7；沙箱单元测试 |
| 模拟时长/扫描数/墙钟超时/输出上限 | §3.2 `Limits`、§7.3、§6.1 ExecuteRequest/ExecutionResult | 安全测试 #3/#4/#5；Engine 硬上限测试 |
| 能力协商（不伪造支持） | §6.2 negotiate、§6.4 stubs | 安全测试 #8；UNSUPPORTED 合同测试 |
| 输出消毒/HTML 转义/日志隔离 | §3.5、§8.3、§9 | 安全测试 #9；MCP schema/结果测试 |
| 免责声明位置 | §3.5 报告、§8 CLI、§8.3 MCP；本文件 §3 | README/CLI/报告快照测试；MCP tool description 断言 |
| GPL/无许可隔离 | `docs/research.md` §5；架构 §6.3–6.4 | 依赖/许可证审计；OpenPLC 外部进程边界测试 |

---

## 5. 违规响应与升级

- 发现实现/依赖/文档突破本规范红线：立即标记为 **release blocker**，不得发布；移除违规代码/接口/依赖；
- 任何新增外部连接能力（包括未来 V0.2 OpenPLC 对接）必须先在 `docs/safety-boundaries.md` 重新评审并更新架构文档与测试，再进入实现；
- 安全测试（§2.4）必须在 CI 中运行；未通过则不得打发布 tag；
- 本规范与 `docs/research.md`（许可证约束）、`docs/architecture.md`（接口契约）冲突时，以更严格的安全/许可证约束为准，并同步修订文档。

---

*本文件是 PLC-FAT-Gym V0.1 安全边界的强制基线；所有接入层、适配层、测试与文档必须遵循。*
