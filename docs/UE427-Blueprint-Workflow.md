# UE4.27.2 蓝图验证工作流

项目 SDK 源工程为 `ModSDK/G2ModSDK/G2ModSDK.uproject`。本机引擎 `D:/Program Files/Epic Games/UE_4.27/Engine` 的版本文件为 4.27.2，Changelist 18319896。SDK 的 `Source` 有 GameMode 和运行时模块，插件包含 PuerTS 与 MCPBridge，`Content` 有 13 个 `.uasset`，含 SDK 自有蓝图、UMG、网格和材质。发行版 v1.0.52 的原始游戏资产来自 15,052,880,107 字节的 Cooked Pak。原版玩家、HUD、研发 UMG 等使用 Cooked 补丁，当前没有对应的可编辑原始节点图。

## 工具选择

| 工具 | 适用范围 | 当前决定 |
| --- | --- | --- |
| 项目现有 UAssetGUI v1.1.0、repak、Kismet 解码 | 4.27 Cooked 包、导入导出、字节码、读取与写回 | 默认使用。通过真实玩家蓝图做前后对照 |
| UE4.27.2 `CompileAllBlueprints`、Asset Registry、Automation Framework | SDK 源蓝图编译、原生引用和自动化测试。SDK Editor Target 用于 C++ | 使用安装好的原生 Commandlet，白名单仅列本批资产，按编译尝试、错误和加载结果计证 |
| 项目现有 MCPBridge `puerts_graph_inspect` | 在同一个已打开的 SDK 编辑器里读取源节点、类型和引脚连接 | 源图需要原始节点证据时复用。源码的引脚序列化保留 PinId、方向、类型与 LinkedTo。独立启动命令不依赖此桥 |
| Cocoon-AI bp-analyzer | UE4.27 Editor 命令和持续服务，可导出完整 JSON | 上游要求复制 Persona 私有引擎源码、编译插件并构建 Go CLI，还含资产编辑接口。现有路径先覆盖所需范围，暂未安装，未在本机 4.27.2 编译 |
| UnrealBPInspect | 离线分析未烘焙资产，上游有 UE4.27 fixture | 可独立评估源资产。分拆的 Cooked `.uasset/.uexp` 不支持，UMG 与动画蓝图只部分支持。暂未安装，避免安装器改变全局 Git 配置 |
| trumank kismet-analyzer | Cooked 字节码 CFG，部分输出依赖 Graphviz | 适合作独立对照。上游示例以 Deep Rock Galactic 为输入，本项目 4.27.2 资产兼容性待验证，暂未引入构建链 |

上游能力和原生边界见 [bp-analyzer](https://github.com/Cocoon-AI/bp-analyzer#installation)、[UnrealBPInspect](https://github.com/MarcedForLife/UnrealBPInspect#supported-formats)、[kismet-analyzer](https://github.com/trumank/kismet-analyzer)、[Epic Asset Registry 4.27](https://dev.epicgames.com/documentation/en-us/unreal-engine/asset-registry?application_version=4.27)、[Epic Automation Framework 4.27](https://dev.epicgames.com/documentation/en-us/unreal-engine/automation-system-overview?application_version=4.27)。

## 每批验证入口

从仓库根目录执行。按需选 Cooked 对照、指定函数、原生编译或本批 pytest。以下样例覆盖超重手枪营地挂点和一个 SDK 源蓝图。

```powershell
python -B scripts/r72_verify_batch.py `
  --baseline build/ReleaseProbe/R72/goal-heavy-reload-sockets `
  --candidate build/ReleaseProbe/R72/goal-heavy-camp-socket `
  --integrate `
  --source-uasset ModSDK/G2ModSDK/Content/MCPGenerated/ReleaseProbe/BP_R6ModBootstrap.uasset `
  --function ExecuteUbergraph_Player_BP_Child `
  --function WP_update_weapon_IK_name `
  --compile-blueprint /Game/MCPGenerated/ReleaseProbe/BP_R6ModBootstrap.BP_R6ModBootstrap `
  --test tests/r72_main_regression/test_balance_ui.py `
  --test tests/r71_ammo_shoot `
  --test tests/platform `
  --changed-file scripts/r72_heavy_reload_sockets.py `
  --pending "超重手枪瞄准与换弹穿模，队友动作，营地配装刷新"
```

输出为 `build/Verification/UE427/<运行编号>/report.json`，并保存所选检查的详细 JSON 或日志。只重新导出修改包和需要复核的配件/武器表，缓存键包含包成员哈希和导出器哈希。分析缓存另含分析器版本和所选函数。SDK 研究目录从 Cooked 表和锁重算，检查新增武器表引用与任务前置。分支、函数签名、变量、显式调用、表行、导入和序列化依赖变化均可定位到对应资产。

单次补丁还未打包时，使用 `--compare-json <修改前导出> <修改后导出> --function <受影响函数>`。Bridge 的含引脚输出可用 `--editor-graph <快照.json>` 检查连线的双向引用、端点方向和执行/数据分类。历史快照结果只对应快照的内容。按需通过 `--test-timeout` 给长套件独立时限。

Cooked 报告的指令和已测量跳转可辅助追踪执行流。原始节点、执行引脚和数据线为 UNKNOWN。函数参数只记录序列化操作数。虚调用最终实现、无法校准的跳转、软加载、别名和隐式数据流仍需单独调查。SDK 源资产可离线读取图的节点成员及函数、事件和变量引用。需要真实节点连线时用已开启的 Bridge 导出，传入 `include_pins=true`，按引脚的 `type` 和 `links` 区分执行线与数据线。命令行编译项只证明白名单中的 SDK 源资产通过原生编译，Cooked 蓝图的结构读回单独报告。

L1 完成后再进入 L2。L2 记录编译和逻辑测试各自结果。C++ 有修改时才额外构建 SDK 的 `G2ModSDKEditor` target。功能批次完成后传入 `--integrate`，才核对融合 Pak 的全部成员和哈希。SDK 或管理器批次同时选择 `tests/platform` 及 `tests/manager`，检查依赖、加载顺序、重复定义和冲突。自动检测范围以所跑测试为准。L4 由 Work 主控自主启动、操作并验收**隔离游戏**，使用独立存档副本；不必等待用户逐轮手动启动。L4 对尚未真实覆盖的运行用例保持 PENDING；仅在整批 L4 或高风险例外时启动隔离游戏，后台 `--background` 只对实际加载和存档行为计证，没有画面/交互证据时不可声称 UI 或战斗通过。每批附唯一 Pak SHA-256、成员清单、`Install-Isolated.cmd`（如适用）、`Launch-Isolated.cmd` 的绝对路径、`Rollback-Isolated.cmd`、测试步骤与截图/日志/存档对照；由 Work 解决无法通过的测试，只有 Work 无法自主验证的环节才交给用户补测。**Work 阶段性 GAME_PASS 与用户最终整体验收分别记录；用户未明确最终签收时 Goal 保持 OPEN。**

## R72 未完成工作批次

| 批次 | L1/L2 和 L3 集成 | 下次 L4 合并验证 |
| --- | --- | --- |
| 武器数值、弹药与战斗 | HUD 枪型、配件收益、射程/伤害/间隔/装填表、PTRD 穿甲、超重手枪特殊弹选择和耗尽回退。对照原版武器，加入同目标对照夹具 | 同距离、护甲与弹种的实际伤害，AI 索敌射击，后备弹、换枪和重载不复制弹药 |
| 研发与共用 UI | 武器/配件组装，研发入口、任务条件、成本与重复购买。核对各分支、UMG 绑定、剪影和 EDL | 两套配装下拉，多分辨率与 UI 缩放，研发实际布局和状态变化，出战配置剪影 |
| 模型、动画与挂点 | 超重手枪枪侧/手侧配件、背挂，PTRD 可动模型和四配件，PTRS 独立及半自动改件，弹鼓细接杆与四倍鼓体。各自按资产许可和骨架核对 | 同批验证玩家/AI、瞄准、拔收切枪、完整换弹、穿模和 PTRD 掏枪卡顿 |
| SDK 和管理器 | 注册、冻结编号、依赖/版本/冲突/覆盖来源，融合与回滚。同一功能的改动分组验证 | 测试 Mod 装载、有效覆盖及换档重启 |
| 存档、角色、天赋 | 独立世界的正常保存、备份恢复与 Mod 清单差异，六个反色角色和 SDK 天赋实例 | 旧档迁移、跨世界切换、退出重启与 Mod Profile 自定义状态/缺包提示组合，超过六名角色的实际选择和显示、天赋注册及重载 |

每批更新 [R72 验收表](R72-Goal-Acceptance.md)，保留明确的复现、根因、改动、离线结果和运行证据。范围与关闭条件继续参见 [GOAL_R72](../GOAL_R72.md)。
