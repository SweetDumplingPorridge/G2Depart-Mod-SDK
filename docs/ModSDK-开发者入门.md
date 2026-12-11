# G2 Depart ModSDK：开发者入门（当前版本）

> **当前状态：开发版 / 离线构建工具链。** 本指南以本机源码为依据：`sdk/platform_sdk.py`、`sdk/weapon_extension_sdk.py`、`frameworks/weapon_framework.py`、`scripts/r7_sdk_merge.py`。内容 Mod 的加载、统一差量、武器展示 UI 和实际游戏运行是不同阶段。**注册成功不代表武器已经可以在游戏中使用。** 正式 R7.1/R7.2 融合包尚未通过实机验收。
>
> 面向：为这款 UE4.27 游戏开发新武器、配件或扩展内容的 Mod 作者。阅读本文件无需理解 Kismet 字节码；底层改动应交给 SDK 构建器。

## 1. SDK 能做什么

本项目同时包含两层：

- **平台层**：`sdk.platform_sdk` 读取 Mod 描述符、依赖、目标版本、互斥与资源校验，生成确定性的离线装载计划与锁文件；它**不会在游戏运行期间动态加载** Python。
- **武器扩展层**：`frameworks.weapon_framework` 提供 `Weapon`、`Attachment`、`AssetOperation`、`UIExtension` 等声明；`sdk.weapon_extension_sdk` 进行合并、编号分配、原版数据表/蓝图前置条件验证；`scripts/r7_sdk_merge.py` 输出合并计划、JSON、可选的 UI Cook 和读回证据。**不负责自动打包成正式 Pak，更不会自动写入游戏目录或存档。**

**最新规则**：所有成功注册、资产完整的主武器都默认可选；**仅配件需要研发**，并由 Weapon/Attachment Extension 基础 Mod 统一接入研究/购买/持久化流程。武器 Mod 不应自行覆盖公共武器选择 UI。大重手枪复用原版重手枪配件；PTRD 本体即完整强度；PTRS 未来初始为一发容量的独立半自动武器。

## 2. 十分钟理解一次武器注册

在工程根目录（PowerShell）运行下面这段**纯内存演示**。它不需要打开游戏，不修改任何数据表，也不会生成可玩武器。

```powershell
@'
from frameworks.weapon_framework import Weapon, UIExtension, WeaponRegistry

MOD_ID = "example.demo"
WEAPON_ID = "example.demo.rifle"

registry = WeaponRegistry()
registry.register_weapon(Weapon(
    id=WEAPON_ID, owner=MOD_ID,
    properties={"display_cn": "演示步枪", "display_en": "Demo Rifle"},
    category="rifle", tags=("rifle", "primary"),
))
registry.register_ui_extension(UIExtension(
    mod=MOD_ID, kind="weapon",
    registration_id="ui.example.demo.rifle",
    weapon_id=WEAPON_ID,
    display_cn="演示步枪", display_en="Demo Rifle",
    status="OFFLINE_PLAN",
))
print("Registered:", list(registry.weapons))
print("UI requests:", len(registry.ui_extensions))
'@ | python -
```

开发实际武器时，`register(registry)` 在 Mod 的 `mod.py` 中执行；上面的演示只是 `WeaponRegistry` 层，不包含必要的 **Mod 描述符、真实游戏资源、枪型映射、DataTable、枪线和伤害、动画、GUI 绑定**。这些必须独立完成并通过后续门禁。

## 3. Mod 目录和接口

已有的真实例子：

- `mods/ptrd_sdk/mod.py`：新 PTRD 武器、来源清单、Cooked 资产差量与运行状态。
- `mods/large_heavy_pistol/mod.py`：基于原版重型手枪构建的新增武器、描述符和表差量。
- `mods/huge_smg_drum/mod.py`：SMG 扩容配件、技术点费用、资源增量与相容性。

建议基础结构：

```text
mods/my_weapon/
    mod.py             # descriptor() / register(registry) / operations()（按需要）
    asset_delta.json   # 版本化、可追溯的数据表修改声明
    assets/            # 你自己有权分发的 Cooked 资源
```

常用类型、用途与调用：

| API | 用途 | 说明 |
| --- | --- | --- |
| `Weapon(id, owner, properties, category, tags)` | 稳定武器身份及属性声明 | `id` 不应使用可变化的游戏行号 |
| `Attachment(id, owner, slot, supports, excludes, properties)` | 配件、支持类型和互斥规则 | 研发费用及效果需要实际消费路径 |
| `registry.register_weapon(...)` | 注册一把武器 | 重复稳定 ID 会报错 |
| `registry.register_attachment(...)` | 注册配件 | 同一 Mod 不应重复注册 |
| `UIExtension(mod, kind, registration_id, weapon_id/attachment_id, ...)` | 请求中央 UI 分配器注册界面项 | 是**请求**，不等于真实控件或事件已绑定 |
| `registry.register_ui_extension(...)` | 将 UI 请求加入注册表 | 能否扩容取决于实际 UE4 蓝图与 SDK 能力 |
| `AssetOperation(mod, asset, op, row, field, value, source_sha256, merge, precondition)` | 声明可合并差量 | 使用原始资产 SHA 作为前置条件，禁止抢占别人行号 |
| `registry.register_asset_operation(...)` | 交给中央合并器处理 | 不要在 Mod 里直接覆写整份原版 UI 资产 |
| `registry.register_behavior(mod, weapon, behavior_id, adapter=..., status=...)` | 声明行为与验证级别 | 注意区分静态与运行时验证 |

`AssetOperation` 已实现的常用 `op` 包括 `clone-row`、`insert-row`、`set-field`、`add-field`、`multiply-field`、`append-array`、`enum-insert`。同一数据字段的不相容绝对赋值应报冲突，而不是“后加载的 Mod 获胜”。

## 4. 描述符和兼容性

每个能参与正式模块合并的 Mod 应提供符合 `sdk.platform_sdk` 的 **descriptorVersion=1** 描述符，包含稳定 `id`、SemVer `version`、`target`、校验值、依赖与注册声明。游戏目标为 **g2depart / UE 4.27 / Pak V11**，具体版本范围必须与实际运行游戏一致。

如果模块使用合成描述符，仅适合离线规划，不应当作已验证可发布 Mod。注意 `artifact.sha256` 是**真实工件内容**的校验，不应随便填 64 个零。

原版文件的 SHA、Frozen SDK ID lock、项目版本和导入依赖都应通过构建器验证。**不要把 `NewEnumerator14` 的尾数当成武器实际 ordinal**；必须以游戏原始枚举读取及 SDK 锁文件解析为准。最终控件行号与 Table 行号也应由构建程序分配。

## 5. 在本机进行离线验证

在工程根目录运行：

```powershell
# 查看当前真实可用的命令行参数
python scripts/r7_sdk_merge.py --help

# 仅生成离线计划，不实际写游戏；严格拒绝不符合规范的描述符
python scripts/r7_sdk_merge.py --mods mods --original research/PTRD/json --use-fixtures never --strict-descriptors --dry-run

# 若你的 Mod 注册与资产基线完整，可生成一份全新的工作目录中的合并计划
python scripts/r7_sdk_merge.py --mods mods --original research/PTRD/json --use-fixtures never --out build/ReleaseProbe/R7/agent_d/dev_test
```

这些命令在现有真实 Mod 仍有未完成的资源或 UI 条件时可能返回非零退出码；**这是防御性阻断，不应为了“构建通过”而改用 fixture 假装真实运行通过**。UI 转换需要 `--apply-ui`；可选 `--cook` 对 UAssetGUI 生成和读取 Cooked 资源进行静态校验。此脚本**不会生成、部署最终融合 Pak**。

建议作者按以下阶段推进：`OFFLINE_PLAN`（注册和表操作可规划）→ `COOKED_STATIC_PASS`（实际 Cook 和读回验证）→ `PUBLISHED_GAME_PASS`（隔离游戏人工测试）。不要把第一个或第二个状态宣传成“已经能玩”。

开发时可通过 `python -B -m sdk.devtools --debug list` 查看隔离实机探针和离线读回，包括科研点交易、原生下拉、旧档弹匣迁移和队友弹药存档。入口默认关闭，带游戏内注入的探针使用单独的 Debug Pak。构建、安装前置条件、运行和回滚见 [SDK Debug 开发工具](../sdk/README.md#debug-开发工具)。

## 6. 武器 GUI 与配件研发需要如何声明

目前 `UIExtension` 的正式字段主要是 `display_cn`、`display_en`、`gun_type`、`data_row`、`select_row` 等，并不足以自动获得与原版相同的 **信息按钮、悬停介绍、属性可视化条、图标、枪械预览、装备态和 HUD**。正在扩展中的 `g2.weapon.gui.v2` 计划由 Mod 声明图标/模型/文本的资源位置及数据源，SDK 从真实 `Table_gun_data` 与 `Table_gun_info_table` 读取并统一可视化；**在该接口实际合并并通过 Cook 和游戏测试前，不要把 `presentationSchema` 等规划字段视为已发布 API。**

配件的技术点成本、拥有记录、装备允许态应沿用中央配件研发机制（已有原版 `use_ECO_tech`、`save_attach_player_have` 等流程）；扩展 UI 正在解决原版 104 格研究按钮限制和四格装备选择器没有永久卸载入口的问题。新配件必须同时有可达研发条目、有效的实际装备选择器、效果消费入口和存档回归；只有数据表中的一行不能证明完整实现。未确定的费用及特殊能力（例如 PTRD 削短枪管的移动散布、敌方 AI 降噪）不得标注为已生效。

有任务前置的配件可在 `Attachment.properties` 中声明以下字段。中央研发构建从启用 Mod 的 SDK 注册报告读取声明，并按合并后配件的解锁行号绑定。共享同一个解锁行的声明须一致。

```python
properties = {
    "researchPrerequisite": {
        "mission": "example.supply_trial",
        "questIndex": 91,
        "text": "完成补给试验",
    },
}
```

`mission` 是稳定标识。示例中的 `questIndex` 必须换成游戏实际写入 `QS_quest_index_03_complete` 的任务编号。说明会出现在锁定配件旁。构建研发验证包时，将包含 `attachments` 的合并后注册报告交给 `scripts/r72_feedback_candidate.py --research-order-followup --research-registry`。该接线已通过 Cooked 读回，任务完成前后和测试 Mod 组合仍需游戏内验证。

## 7. Mod 作者最常遇到的阻断

- **发现 `MODULE_INVALID` / `MODULE_BLOCKED`**：先检查描述符版本、资源 SHA、操作前置条件和模块是否声明了不可合并的原版资产替换。
- **发生 `UI_ALLOCATION_BLOCKED`**：原版蓝图可能已耗尽空闲 switch case 或 widget 行；不能仅修改 Python 注册表来突破真实游戏 UI 限制。
- **出现 `FIELD_CONFLICT`、`DUPLICATE_ROW_INSERT`**：两个 Mod 争用同一原版表字段/行号，需修改 Mod 的稳定声明并交给 SDK 重新分配，禁止直接修改别人构建结果。
- **游戏里选得到枪但不开火/没伤害**：检查 `Player_BP_Child` 的枪型射击分派、子弹/枪线映射、弹药/射程状态以及 AI/玩家路径；GUI 通过不意味着伤害通过。
- **模型不显示或换弹动作怪异**：需要真实 Cooked Actor、材质、SkeletalMesh、骨骼、装填动画和 Socket；不能只有注册字符串。
- **配件能购买却卸不掉**：原版四格装备选择器被四个选项占满后没有“不装备”动作，属于界面阻断，不能宣称装备系统可用。
- **想移植第三方 Workshop 资产**：本机已安装不代表可以重新发布；需核实原模型、纹理、动画的许可或取得作者授权。

## 8. 进一步阅读

- `docs/ModSDK-接口规范.md`：平台描述符、版本/依赖、安全校验。
- `docs/R7-AgentD-WeaponExtension-SDK与动态UI.md`：中央合并、旧 UI 能力与原版限制（历史技术报告，部分上限正在重做）。
- `docs/R71-WeaponAttachment-Research-Policy-20261121.md`：**最新的初始解锁和配件研发规则**。
- `docs/R72-Weapon-GUI-Parity-Contract.md`：**正在开发的原版 GUI 等效接口及验收要求**。
- `docs/R72-AgentG-PolicySDK.md` 与 `docs/R72-AgentH-DynamicResearchUI.md`：研发策略与动态 UI 的实验实现，不应误作稳定 API。
- `tests/r7_weapon_framework/`、`tests/platform/`：SDK 行为参考测试。

> 文档冻结点：2026-11-21。它是一份**已核对源代码的开发者入门说明**，但正式 R7.1/R7.2 SDK 和 Mod 发布前，仍需单独通过构建、Cooked 资源、UI 和实机验收。

## 完整的开发者教程与 API 参考

如果你准备真正开发 Mod，而不是只了解 SDK 架构，建议从 [SDK 开发者文档总目录](sdk-developers/README.md) 开始，按顺序阅读 01～09 章节；配套的 registry-only 示例位于 `examples/sdk_developers/simple_weapon/`，自动化验收位于 `tests/sdk_developer_docs/`。最新独立测试结果见 [文档验证状态](sdk-developers/STATUS.md)。
