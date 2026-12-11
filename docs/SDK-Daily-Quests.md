# 日常任务公开接口 v1

适用：G2Depart 1.0.52、UE4.27.2、Pak V11。SDK 提供纯声明 `.g2mod`、中央注册/冻结 ID、原版任务池/完整任务/奖励表编译和玩家击杀路由。真实刷新、界面、战斗、奖励到账及退出重载须在隔离游戏验收；本接口文档不表示 GAME_PASS。

## 声明与支持范围

使用 `g2mod.source.json` 的 `registrations` 注册 `kind: "daily-quest"`，ID 为 `author.mod:daily-quest/name`。完整示例见 `examples/daily-quests/alpha/` 和 `beta/`。同一 Mod 可有多个任务，同名任务可分属不同命名空间；作者不填写数字编号、不提供补丁、不修改 SDK。

`detail` 必填：

| 字段 | 约束 |
| --- | --- |
| schemaVersion | 整数 1 |
| displayName、description | 非空 UTF-8 文本；生成独立稳定 FText 键 |
| objective | `type: "kill-hostiles"` 与 `count`，或 `type: "author-stages"`、`count` 与 `component`。`count` 为 1..1000000 |
| rewards | 恰含 experience、credits、research、ammo，均为非负 int32。省略 itemReward 时至少一项大于零 |
| itemReward（可选） | 必填 pool（原版奖池编号 1..4）和 count（抽取次数 1..3）。`"kind": "equipment"` 筛选装备。指定装备时可填 grade（原版装备等级 1..6）进一步筛选 |
| eligibility（可选） | 恰含 minLevel（1..999）及 completedQuest（-1 或已存在的原版主线任务 ID）；默认 1、-1 |
| refresh（可选） | 只支持 `"stock"`，默认相同 |

`kill-hostiles` 沿用原版 4501 模板认可的敌人：其原版敌人日常信息表中的目标标记必须大于零。友方、无效敌人表行、无标记对象不计数，不承诺任意对象或每任务敌人过滤。多个当前已接 Mod 任务可在同次有效击杀各累计一次；未接取和已完成移出当前列表的任务不累计。

### 作者阶段目标

`author-stages` 的 `component` 填写同一作者的 Blueprint ActorComponent 生成类路径。组件在 `extensions.g2runtime` 版本 2 中以 `attachTo: "player"` 登记，并订阅 `daily.stage`。组件资源随 `.g2mod` 打包，使用 `build-mixed` 合并。

在组件实现公共函数 `G2SDKShouldAdvanceDailyStage(QuestId: string, CurrentStage: int, StageCount: int) → ReturnValue: bool`。单机玩家在原版一秒计时器回调中收到当前任务状态。`QuestId` 为稳定命名空间 ID，`CurrentStage` 是已完成阶段数，从 0 开始。未接、放弃或完成后收到 `-1`，可据此清理作者对象。单次返回 `true` 请求推进一步。SDK 核对当前进行中 ID、任务结构及目标数量，并走原版进度、保存与自动奖励事务。处理器应根据读到的阶段判定当前条件，区域、计时和敌群由作者组件管理。

### 即时生命周期

在 `extensions.g2runtime` 版本 2 的玩家组件上订阅 `daily.lifecycle`，并填写 `dailyIds`。列表使用该作者已注册的日常稳定 ID，可以包含 `author-stages` 和 `kill-hostiles`。每条委托允许一个监听组件。Cooked 蓝图中实现公共自定义事件 `G2SDKDailyLifecycle(QuestId: string, Transition: byte)`。原版事务确认后同步通知，`Transition` 为 `0` 接取、`1` 放弃、`2` 完成。重载仍通过 `daily.stage` 快照恢复当前阶段。生命周期回调可用于管理作者对象和计时器，作者对持久状态的修改由之后的原版保存捕获。

此模板达标后沿原版流程**自动结算奖励**。声明 `itemReward` 时，抽取结果与经济奖励一同走原版发放流程。原版四个奖池均包含多种物品类别，抽取可能重复。随机一件金色装备写为 `{"pool": 3, "count": 1, "kind": "equipment", "grade": 5}`。1.0.52 的原版金装等级为 `LV_5_epic`，第三档中有 93 个匹配条目，保留原版重复条目的抽取权重。编译器拒绝无候选的筛选。其他事件、组合目标、自定义图标和自定义刷新周期仍待接入。

### 组合阶段与生命周期

在 [UE4.27.2 作者工程](../examples/runtime-author/README.md) 中新建一个 Blueprint ActorComponent，所用类路径须同时出现在任务的 `objective.component` 和运行时组件声明。一个组件可同时实现阶段函数和生命周期事件。以下是 `clean.beta` 作者工程里组件声明的片段，任务 ID 也须在 `registrations` 注册。采用自己的 Mod ID 时，使用 `validate` 返回的 `assets.unrealRoot` 并同步改写类路径和任务 ID。

```json
{
  "attachTo": "player",
  "class": "/Game/G2SDK/m_mnwgkylofzrgk5db/BP_Inspection.BP_Inspection_C",
  "events": ["daily.stage", "daily.lifecycle"],
  "dailyIds": ["clean.beta:daily-quest/inspection"]
}
```

- **接取与重接**。收到 `Transition = 0` 时初始化本轮任务的临时状态。清除上一轮留下的计时、延迟回调和 Actor。在 `CurrentStage = 0` 时根据关卡与站位条件决定何时请求推进。
- **推进**。例如三个阶段分别等待抵达、守区计时结束和剩余目标清理。阶段函数根据当前读到的 `CurrentStage` 返回布尔值。只有后续快照读到下一阶段时才启动相应阶段的对象和事件。区域检测、离开区域的计时规则和敌群控制由作者组件处理。
- **放弃或完成**。收到 `Transition = 1` 或 `2` 时停止本轮计时、解绑委托并清理对象。遇到 `CurrentStage = -1` 时也执行可重复的清理并返回 `false`。无有效进行中记录时都可能得到 `-1`。
- **冷重载**。按阶段快照恢复本轮对象。原版继续游戏不会重发接取通知。需要跨重载恢复的整数数据可按世界注册为 `world-state`，例如地点编号和阶段内计时。先等待 `world-state.loaded` 再使用这些字段，且只按当前有效阶段还原。整数数据在下一次原版动态保存时写入，阶段快照和作者数据应允许分别恢复。 [世界状态接口](SDK-Runtime-v1.md#随世界保存的整数状态预览)

用作者工程的 `Build-Sample.ps1` 编译、Cook 并打包带蓝图的 Mod。若任务还引用自己的模型或音频，使用 `-CookOwnedAssets` 或 `-ImportSettings` 把依赖一起打包。融合时使用 `build-mixed`；升级或换组合时传入上一轮冻结锁。

## 作者打包与集中构建

以下命令从解压后的 SDK 根目录执行。使用 Python 标准库；构建另外需要显式提供合法原版 Pak、repak 0.2.3 和 UAssetGUI 1.1.0。工具及底包通过 SHA-256 检查，不随预览包分发。输出目录/文件必须不存在，父目录须已存在。

```powershell
$questOutput = (Get-Location).Path
$stock = '<原版 Pak 的绝对路径>'
$repak = '<repak.exe 的绝对路径>'
$uassetgui = '<UAssetGUI.exe 的绝对路径>'
$dailyAlpha = Join-Path $questOutput 'daily-alpha.g2mod'
$dailyBeta = Join-Path $questOutput 'daily-beta.g2mod'
$dailyBuild = Join-Path $questOutput 'daily-build-01'
python -B -m sdk.author_cli validate examples/daily-quests/alpha
python -B -m sdk.author_cli validate examples/daily-quests/beta
python -B -m sdk.author_cli package examples/daily-quests/alpha --declarations-only --output $dailyAlpha
python -B -m sdk.author_cli package examples/daily-quests/beta --declarations-only --output $dailyBeta
python -B -m sdk.author_cli build $dailyAlpha $dailyBeta --stock-pak $stock --repak $repak --uassetgui $uassetgui --output $dailyBuild
```

打包不需要 UE 或 Pak 工具。容器包含 `g2mod.json` 与 `payload/declarations.json`，新 payload 类型为 `sdk-declarations`；成员大小、哈希、严格 JSON 与 manifest 声明必须一致，不允许夹带 Pak 或可执行文件。已有作者自有 UE 资产的 `--pak` 打包流程不变。

`build` 集中读取全部有效声明，只生成一份 `candidate/cooked_batch.pak`；保存 `receipt.json`、`content-lock.json`、输入快照、工具/来源哈希、Cooked 写回及二次读回、逐成员提取哈希。当前 build 仅接受纯日常声明包，混入其他内容类型或 Pak 载荷会明确拒绝。输出含原版 Player 的日常适配，不能与另一份覆盖同一 Player 的旧候选直接叠装。

升级/增删包时用原构建的锁：

```powershell
python -B -m sdk.author_cli build $dailyBeta --previous-lock (Join-Path $dailyBuild 'content-lock.json') --stock-pak $stock --repak $repak --uassetgui $uassetgui --output (Join-Path $questOutput 'daily-build-02')
```

停用内容的编号保留墓碑；恢复同 ContentID 取回原编号。适配器当前支持 3999 个冻结日常槽，超容量拒绝并报告。此容量来自原版奖励查询的四位编号约束，尚无实机容量压力验收。

## 刷新、保存及兼容

遵循原版正常日常界面刷新/接取。原版 type4 每次刷新抽取配额为 1，再与其他类型一起随机筛选，因此新任务不保证每轮出现；可正常刷新并逐个接取，已接任务排除后可抽中其他 Mod 任务。SDK 不把任务预置为完成、不写档假造进度。

日常随机缓存、进行中完整任务、当前/完成 ID 以及地图关联由原版 `GG_save_S_<槽>.sav` 保存加载，奖励沿原版经济及角色状态事务。测试应同时保留该槽动态档和静态档，核对相同 ContentID 和内容锁下冷重载的任务身份与进度。兼容标记、缺包或槽号变更由托管 Profile 检查。

原版先保存完成状态再发奖。任务从进行中列表移除后，后续回调不会再次发奖。进程崩溃或断电可能中断两步之间的写入。旧缓存保存完整任务结构，停用内容保留冻结 ID 的墓碑。自动迁移旧日常任务结构仍待验收。

## 隔离游戏验收

v3 测试候选优先使用 **F8**：进入实际地图，关闭菜单并取消暂停，按 F8 后重新打开日常列表。这是 Pawn 的实际物理按键绑定，不依赖控制台；调用同一个原版刷新函数，保留已接进度。新隔离配置也修正为 Saved 层普通 `ConsoleKeys=Tilde`。v2 在 Saved INI 写 `!ConsoleKeys` / `+ConsoleKeys` 的建议有误；该层不执行合并符，不能沿用。

2026-11-29 的 `character-blink-v2` 隔离测试候选增加原生 Pawn 控制台指令：

```text
G2SDKRefreshDaily
```

从该候选的 `Launch-Isolated.cmd` 启动并进入实际地图，按 `~`（Esc 下方的反引号键）打开控制台，输入命令并回车。等待约一秒，再打开日常任务面板。该入口重新生成原版未接随机任务池并保存缓存，保留已接任务、进度和奖励事务；每轮随机抽取，不保证某一 SDK 任务立即出现。控制台输出 `refresh requested` 表示已发起；`not ready` 表示尚未进入可用的游戏状态。按键与实际刷新仍须游戏验收。

原版项目配置将 ConsoleKeys 设为 None。本候选只在新的独立用户目录中恢复 Tilde，不改正式配置。这是测试候选的调试能力，旧 `daily-author-preview-0.2.0` 分发包及 v1 游戏候选没有此指令。

由用户运行交付批次的 `Launch-Isolated.cmd`，只操作该隔离目录内的存档。按正常日常流程测试：

1. 刷新至 Alpha/Beta 委托出现，核对不同名称、目标量、前置及奖励；未接取前击杀不产生该任务进度。
2. 分别接取两项任务，击杀一个合格敌人，核对两项各进 1，同时检查原版日常不丢失。
3. 未达标时正常保存退出，关闭进程后重新启动并继续，核对已接任务、进度与未领取奖励。
4. 达标时核对自动奖励增量，之后继续击杀及退出重载不重复发奖。
5. 继续正常刷新，验证任务可按原版机制再次接取并从 0 开始。不要把完成数组中留有 ID 当作新一轮任务已完成。
6. 在另一隔离存档检查任务和进度相互独立，并回归一个原版日常。

请记录被测 Pak SHA-256、刷新/接取前后画面、进度、奖励前后数值、冷重载结果和原版用例。OFFLINE/COOKED/Pak 成员通过均不能代替此清单的游戏证据。
