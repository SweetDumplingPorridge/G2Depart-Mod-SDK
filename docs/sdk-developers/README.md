# G2Depart Mod SDK 开发者文档

> 面向：为 G2Depart v1.0.52（UE4.27 / Pak V11）编写武器、配件与离线描述符的 Mod 作者。
> 本文档只描述**仓库里真实存在、可离线运行**的能力；不描述游戏内热加载。
> 代码标识符保持英文；解释用简体中文。

## 0. 先读这一页

这套文档回答三个问题：

1. **我能做什么？** 在构建期声明数据行/字段增量、注册武器与配件身份、让中央编译器生成唯一的合并结果与 UI 计划。
2. **我做不到什么？** 运行期注入、热加载、AssetRegistry 动态新增资产、游戏内 Mod 菜单。发布版唯一已验证的可行路径是**游戏启动前的单一覆盖 Pak**，而 Pak 构建/部署不在本 SDK 内。
3. **我的 Mod 现在处于什么状态？** 只有 `OFFLINE_PLAN`、`COOKED_STATIC_PASS`、`PUBLISHED_GAME_PASS` 三个可声明状态；三者**不能互相替代**。

## 1. 三层模型（务必分清）

| 层 | 代表文件 | 做什么 | 不做什么 |
| --- | --- | --- | --- |
| 离线描述符 SDK | [`sdk/platform_sdk.py`](../../sdk/platform_sdk.py) | 校验 `descriptorVersion: 1`、SemVer、依赖、互斥组、注册 ID、补丁；输出确定性计划与锁指纹 | 不读 ZIP/Pak，不读游戏，不部署 |
| 构建期武器扩展 SDK | [`sdk/weapon_extension_sdk.py`](../../sdk/weapon_extension_sdk.py) + [`frameworks/weapon_framework.py`](../../frameworks/weapon_framework.py) | 加载 `mod.py`，校验原版 JSON 基线 SHA，把多个 Mod 的声明合并成**每个原版资产唯一一份**结果，分配 UI ID | 不生成 Pak，不改原版资产，不启动游戏 |
| 中央构建/编译器 | [`scripts/r7_sdk_merge.py`](../../scripts/r7_sdk_merge.py)、[`scripts/r7_ui_adapter.py`](../../scripts/r7_ui_adapter.py)、研究政策/UI 编译器 | 发现 Mod、失败关闭、输出合并 JSON/UI 计划/锁；可选 UAssetGUI Cooked 回读 | 不部署，不写正式存档，不覆盖失败 Pak |

**运行时不是本 SDK 的一部分。** 详见 [05-build-test-and-publish.md](05-build-test-and-publish.md) 与仓库证据文档 `docs/research-round1/国际版-运行时与存档证据.md` §12。

## 2. 生命周期状态

| 状态 | 含义 | 谁能给出 |
| --- | --- | --- |
| `OFFLINE_PLAN` | 离线计划、静态合并、结构校验通过 | SDK / 中央 CLI |
| `COOKED_STATIC_PASS` | UAssetGUI `fromjson → tojson` 回读一致（imports、export 数、关键字段、函数字节码） | `--apply-ui --cook` |
| `PUBLISHED_GAME_PASS` | 人工在隔离/发布游戏里完成菜单、选择、进入对局、开火等验收 | 只能由人工验收给出；本 SDK 永不自动声明 |

`COOKED_STATIC_PASS` 不等于“游戏里能用”。静态测试与人工游戏测试的区别见 [05-build-test-and-publish.md](05-build-test-and-publish.md) §6。

## 3. 当前事实快照（2026-11-21，仅供对照）

| 项 | 值 | 来源 |
| --- | --- | --- |
| 冻结武器 ID 锁 | `build/ReleaseProbe/R7/main/weapon-ids.lock.json`，指纹 `a382e8dd…f281` | 仓库当前文件 |
| 更大重型手枪 | 锁绑定 ordinal **11**、gunDataRow 11、selectRow 12 | 锁文件 `bindings` |
| PTRD-41 | 锁绑定 ordinal **13**、`NewEnumerator13`、gunDataRow 10、selectRow 11 | 锁文件 `bindings` |
| 枚举哨兵 | `enumSentinel = 14` | 锁文件 |
| 原版 UI 新武器容量 | 最多 **2** 个新武器选择项，其中只有 **1** 个能进活 HUD | [R7 Agent D 报告](../R7-AgentD-WeaponExtension-SDK与动态UI.md) §4 |
| 研发按钮数组 | 原版 104 项（循环上界 103）；R7.1 Cooked 读回为循环 130 / 数组 131 | `r72_research_ui_schema.py` 常量；[R7.2 政策 SDK 报告](../R72-AgentG-PolicySDK.md) §7 |
| 配件选择器 | 每槽 4 格；原版两处满 4 格且没有 `-1` 卸载格 | 同上 |

> 这些数字是**当前事实，不是永久约定**。内容 Mod 不得硬编码最终 ordinal/行号；以锁与中央编译器校验结果为准。仓库里 `mods/large_heavy_pistol/mod.py` 仍写着 `NewEnumerator14`，而冻结锁是 ordinal 11——这正是“不要硬编码”的现场反例，政策校验会以 `REGISTRY_LOCK_DRIFT` / `LOCK_BINDING_INCOHERENT` 暴露漂移。

## 4. 文档导航

| 文件 | 读它做什么 |
| --- | --- |
| [01-quickstart.md](01-quickstart.md) | 10 分钟写出第一个注册型 Mod，跑通离线 CLI |
| [02-mod-manifest-and-loading.md](02-mod-manifest-and-loading.md) | `mod.py` 契约、描述符字段、加载优先级、状态含义 |
| [03-weapons-and-attachments.md](03-weapons-and-attachments.md) | `Weapon`/`Attachment`/`UIExtension`/`AssetOperation` 真实字段与 clone-row 证明 |
| [04-gui-and-stats.md](04-gui-and-stats.md) | GUI 展示契约、研发政策、数值来源、哪些数字不能编 |
| [05-build-test-and-publish.md](05-build-test-and-publish.md) | 完整 CLI、失败关闭、状态门禁、发布与回滚 |
| [06-api-reference.md](06-api-reference.md) | 公开 API 签名、错误码、常量表 |
| [07-troubleshooting.md](07-troubleshooting.md) | 报错码 → 原因 → 修复 |
| [08-migration-and-versioning.md](08-migration-and-versioning.md) | SDK 版本、锁迁移、动态枚举/UI 注册稳定性 |
| [09-sample-mod-walkthrough.md](09-sample-mod-walkthrough.md) | 逐行讲解 `examples/sdk_developers/simple_weapon` |
| [STATUS.md](STATUS.md) | 文档/测试/证据状态与剩余限制 |

仓库里已有的背景规范（不在本目录重复维护）：

- [ModSDK 接口规范](../ModSDK-接口规范.md)
- [Mod 系统第三方开发者指南](../Mod系统-第三方开发者指南.md)
- [G2mod 分发格式规范草案](../G2mod-格式规范草案.md)（物理 ZIP/Pak 层，不属于本 SDK）

## 5. 选择你的路径

**只想写描述符（跨 Mod 依赖/冲突）：** 读 [02](02-mod-manifest-and-loading.md) → [06](06-api-reference.md) 的 `platform_sdk` 部分。

**想加武器/配件内容：** 读 [01](01-quickstart.md) → [03](03-weapons-and-attachments.md) → [04](04-gui-and-stats.md) → [05](05-build-test-and-publish.md)。

**想把 SDK 接进自己的工具链：** 读 [06](06-api-reference.md) 全文 → [08](08-migration-and-versioning.md) 的稳定性承诺。

## 6. 诚实声明（请勿跳过）

- R7 发布版人工测试**失败**：更大重型手枪曾出现无枪线/无伤害与百万级弹药循环；失败 Pak 必须保留，不得覆盖。见 `docs/R7-人工测试失败与R7.1验收门禁.md`。
- R7.1 / R7.2 的修复与 GUI 一致性**仍在人工验证中**；静态合并通过不等于游戏通过。见 [R72 GUI 契约](../R72-Weapon-GUI-Parity-Contract.md)。
- PTRS-41 是**计划武器**（`PLANNED_UNBOUND`，初始 1 发），没有冻结绑定，不能当作已可玩内容。
- Ravenfield 第三方模型/贴图**没有明确再分发许可**，只能本地沙箱参考；不得装入公开发布 Pak。
- 文档中任何示例武器都只是**数据/注册演示**，不是完整可玩武器；完整武器还需要 cooked 网格/动画/蓝图分发/GUI 资产，而本 SDK 的 `replace-asset` 对原版资产是拒绝的。

## 7. 验证

本目录自带最小验证：

```text
python -m pytest tests/sdk_developer_docs -q
```

它检查：文档文件齐全、相对链接存在、Python 代码块可编译、最小 API 存在、示例 Mod 可在离线注册表中运行、clone-row 数据表证明可复现。测试结果与未执行项记录在 [STATUS.md](STATUS.md)。