# 独立技能树注册接口

SDK 的 Python 注册表支持 `talent-tree`。从旧内容锁继续编译时，已有天赋和其他类型的槽号保持原样。构建配置需显式为 `talent-tree` 分配容量。

```json
{
  "id": "example.recon:talent-tree/recon",
  "kind": "talent-tree",
  "detail": {"name": "侦察训练"}
}
```

把该对象加入 Mod 描述符的 `registrations`。属于此树的 `talent` 将 `detail.category` 设为 `example.recon:talent-tree/recon`，其余字段沿用被动天赋契约。前置按天赋自身的 ContentID 引用。原有天赋可继续用原版分类名。引用不存在的树会使数据构建失败。

调用 `sdk.content_registry.compile_registry` 冻结树和天赋的槽号，再调用 `sdk.talent_data_adapter.compile_talent_table`。返回值的 `classEnum` 是分类资产，`table` 是天赋表，`treeBindings` 提供 ContentID 到分类的映射，`bindings` 提供天赋行号。更新或重装时沿用内容锁。新分类从枚举值 6 开始，现用原版分类 0–5 保持原样。

[侦察训练示例声明](../examples/talent-trees/recon/registrations.json)包含轻装行进与野外体能。两项分别提供移动速度和最大生命增益，野外体能依赖轻装行进 1 级。

## 自定义解锁条件

树和树内技能都可声明 `unlock`。树条件适用于该树内所有技能，与技能自己的条件一起按「全部满足」计算。`floor` 可表达摆放层，`requires` 表达可选的天赋前置。作者可以省略前置，单独用故事或任务推进安排不同位置的技能。

| 条件类型 | 字段 | 语义 |
| --- | --- | --- |
| `story-milestone` | `quest` 为原版剧情任务编号 | 检查该剧情里程碑是否已完成 |
| `quest-complete` | `quest` 为原版任务编号或 SDK 日常任务 ContentID | 检查当前世界完成记录；SDK ID 由融合构建解析 |
| `achievement-unlocked` | `index` 为原版成就编号 | 沿用原版共享成就档口径 |
| `custom` | `id` 为 `modId:condition/name` | 引用 Mod 在树的 `detail.conditions` 中注册的条件 |
| `map-is` | `name` 为地图短名 | 在当前世界的指定地图内满足 |
| `all` / `any` | `conditions` 是非空的条件数组 | 全部满足 / 任一满足，可嵌套 |

`compile_talent_table` 输出按天赋行号索引的 `unlockRules`。在树的 `detail.conditions` 中，可将自定义 ID 指向单个条件或组合表达式。定义必须属于 Mod 自己的命名空间，融合时会展开引用，并拒绝重复、缺失和循环定义。零售版适配器运行内建条件及基于这些条件的 Mod 自定义组合。Python 宿主也可通过 `sdk.talent_unlocks.evaluate_unlock` 提供自己的解析器；该回调接口不等于零售版的任意脚本加载。[混合条件示例](../examples/talent-trees/progression/g2mod.source.json)

零售版适配器从原版世界档读取剧情和任务完成记录，从共享成就档读取成就编号，从当前地图解析 Mod 注册的地点条件。玩家和队友的学习入口与界面调用同一查询。查询本身只读，未满足条件时先于扣点退出。独立树显示在原版技能页底部，使用单独的滚动区域和分组标题。

「野外训练」的巡逻训练要求完成剧情里程碑 13 与避难所巡逻委托 6001。只读评估在 v3 隔离档为未满足，在 v6 隔离档为满足。野外体能在 v6 读到原版成就 22，在 v3 缺少足够数据时返回未知。剧情/委托原型的 6 个 Cooked 成员写回和二次读回通过，两个角色入口的条件检查都位于扣点之前。179 项针对性回归和 17 个子测试通过。[规则、只读评估和 Cooked 回执](../build/Verification/SDK-Engineering/talent-unlock-progression-v1/unlock-proof.json)

仅由作者组件实现效果的天赋可以声明 `"gains": {}`。原版仍负责显示、前置、扣点和存档。作者组件可用 `talent.level` 订阅该天赋的已学等级。[等级回调](SDK-Runtime-v1.md#读取当前角色的天赋等级)

`build-mixed` 支持将新被动天赋接入原版分类。`detail.category` 可填 `01_special`、`02_battle`、`03_survival` 或 `04_support`，`floor` 选择原版层数，`requires` 引用前置天赋的稳定 ID。按钮追加在对应层的原版按钮之后，扩展行支持横向滚动。层数门槛、等级颜色、学习和存档沿用原版分类逻辑。独立树可以与原版分类扩展同时融合。

## 公开打包与融合

原版分类和独立树的天赋均可在 `detail.icon` 填写当前 Mod 的完整 Unreal 纹理对象路径，例如 `/Game/G2SDK/<author-namespace>/UI/T_Training.T_Training`。通过 SDK 的美术导入工具或 UE4.27.2 将 PNG 导入为 `Texture2D`，Cook 后与天赋声明一起用 `package --pak` 封包，再走 `build-mixed`。融合会检查包归属、Cooked 成员及原生纹理类型，并为数据表与天赋按钮写入该图标。不填 `icon` 时沿用原版图标。旧的 `build-talents` 入口使用固定宿主，自带图标走 `build-mixed`。

从 SDK 目录运行。所有命令都只写入显式指定的新输出位置。

```powershell
python -B -m sdk.author_cli package examples/talent-trees/progression --declarations-only --output <progression.g2mod>
python -B -m sdk.author_cli build-talents <progression.g2mod> <daily-alpha.g2mod> <daily-beta.g2mod> --stock-pak <stock.pak> --runtime-pak <v6-sdk-host.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <absolute-new-directory>
```

输出包含一个融合 Pak、回执和内容锁。更新同一世界所用 Mod 组合时，用 `--previous-lock` 传入上次生成的内容锁。当前可用宿主固定为 v6，带日常条件的构建可以引用该宿主中已编译的 Alpha/Beta 委托。构建会检查依赖声明包的哈希；本入口还不接受为宿主重新构建额外日常。可在同一次构建提交多棵独立技能树对应的包。[野外训练融合回执](../build/Verification/SDK-Engineering/talent-progression-fusion-v1/receipt.json)

可选 `--entry-shortcut` 会在原版技能页顶部角色选择栏右侧放置「扩展技能」。点击后滚动到第一棵独立树，原版栏目保持原位置。原版视口宽 1860，最右列到 x=1800，并排增加一列需要重新分配原版列宽。本入口的显示和点击体验仍待实机验证。

## 第三方作者验收

给独立作者公开 SDK、文档、正常工具及原版游戏。作者为自己的 Mod 声明另一整棵树和至少两个带前置关系的天赋，使用自己的命名空间、标题和参数，并通过公开工具打包、融合和安装。研发侧的示例 Pak、Cooked 资产和手工补丁不提供给作者。

隔离实机中，从原版天赋界面进入作者注册的新树。先验证后继天赋在前置未学时无法购买，再通过原版技能点依次学习。每次学习核对实际扣点、等级和属性变化。切换角色或给队友加点后，核对状态独立。正常保存、退出并继续，已学等级、可用点数和效果仍正确。原版树和同时启用的另一棵 SDK 树保持独立，重新融合时沿用原内容锁。游戏内验收由用户执行。

## 当前验证范围

示例以旧 v11 内容锁编译。侦察训练占分类 6，轻装行进为 127，野外体能为 126，旧示例天赋 124、125 及其原有数据保留。枚举与天赋表均写回并二次读回，Pak 逐成员提取哈希通过。此 Pak 仅供数据验证，安装入口尚未提供。[注册证明与成员清单](../build/Verification/SDK-Engineering/talent-tree-recon-data-v1/registration-proof.json)

通用反编译器曾无法精确计算 v6 的玩家事件图。改用项目的 Win64 VM 布局审计器后，实测图长与资产记录均为 922070 字节，13643 个控制流、上下文和入口操作数全部通过。玩家及队友原路径都会先扣点并更新内存等级，再按 0–3 分派分类。新分类会在分派处退出，无法到达等级存档。

学习原型在更新等级后识别注册的树分类，并转入原版的等级保存和后续刷新出口。它沿用原版扣点和按角色的技能等级表，并保留旧分类和层数计数的原路径。独立树的界面、前置显示、实际效果、重载以及第三方公开打包与融合仍需验证。现有游戏构建入口继续拒绝尚未完整接入的新树。

学习原型与枚举、天赋表合计 6 个 Pak 成员通过 Cooked 写回和二次读回。玩家事件图读回后 13645 个 VM 操作数校验通过。注册、内容锁、原版天赋界面及原型分派回归通过 76 项。此产物用于研发验证，源蓝图编译和第四、第五级验收尚未运行。[学习原型回执](../build/Verification/SDK-Engineering/talent-tree-recon-learning-v1/receipt.json)

离线回归通过 158 项测试、17 个子测试。源蓝图编译 NOT RUN，融合与实机 PENDING。
