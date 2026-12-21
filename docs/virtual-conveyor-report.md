# One virtual acceptance report / 虚拟验收实测

**Both programs compiled. The defective one passed 5/7; the reference passed 7/7.** 两份程序都通过编译；虚拟验收才分出了差异。

| Same seven virtual cases / 同一套虚拟用例 | A · Defective / 缺陷版 | B · Reference / 参考版 |
| --- | --- | --- |
| Normal start / 正常启动 | PASS | PASS |
| Normal stop / 正常停止 | PASS | PASS |
| Material sorting / 分拣 | PASS | PASS |
| Material counting / 计数 | PASS | PASS |
| Sensor fault alarm / 传感器故障 | FAIL | PASS |
| Fault recovery / 故障恢复 | FAIL | PASS |
| Repeated start / 重复启动 | PASS | PASS |
| Recorded result / 记录结论 | **REJECTED · 5/7** | **ACCEPTED · 7/7** |

### The first failure / 首个失败

At scan **5** in `tc05_sensor_fault_alarm`, both traces recorded the same virtual inputs. The written expectation for `Conveyor` was `false`. A recorded `true`; B recorded `false`.

第 **5** 号扫描中，两个版本的虚拟输入一致。预期传送带输出为 `false`（停止）；缺陷版实际为 `true`，参考版为 `false`。

### Source and replay / 来源与复现

- [Pinned PLC-FAT-Gym source `7326a35e3d25`](https://github.com/jokerjokerx/plc-fat-gym/commit/7326a35e3d254b66bfbd6081b243fc7db62ec03b), [workshop demo](https://github.com/jokerjokerx/plc-fat-gym/blob/7326a35e3d254b66bfbd6081b243fc7db62ec03b/examples/minimal_fat_demo.py), [scenario assertions](https://github.com/jokerjokerx/plc-fat-gym/blob/7326a35e3d254b66bfbd6081b243fc7db62ec03b/scenarios/conveyor_sorting_001/tests.yaml), [virtual IronPLC 0.241.0](https://github.com/ironplc/ironplc/releases/tag/v0.241.0).
- After the pinned checkout's Quick Start, run `uv run python examples/minimal_fat_demo.py --archive-dir demo-evidence`. Use the printed IDs with [offline archive comparison](../README.md#review-two-saved-runs-offline). This preview was condensed from the two checked archives: **7 case traces per run**. [中文复现与离线审阅](../README.zh-CN.md#离线对比两次历史运行)。

**Virtual evidence only.** This is a fictional teaching scenario, not proof about a real conveyor or safety certification. 本页只展示虚拟样例，不代表实物验收或安全认证。
