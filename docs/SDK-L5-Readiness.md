# L5 独立作者就绪度评估

2026-12-03。按 SDK 主 Goal 与《新故乡》规格核对 G2Depart 1.0.52、UE4.27.2 和 Pak V11。当前结论为 **尚未达到 L5**。独立作者可以构建带自有资源的混合 Mod，已有角色、装备、天赋、日常以及运行时组件的公开入口。角色资源和移动输入、武器运行时接管、事件驱动天赋仍有接口缺口，作者技能与作者日常仍待实机验收。来源、数值和素材由 L5 题目与验收夹具提供，SDK 必须交付这些内容共用的接口和工具。[主 Goal](../GOAL_SDK_ENGINEERING.md) · [验收规格](SDK-L5-New-Home.md)

| 能力 | 已核实的公开路径和证据 | 关门条件 |
| --- | --- | --- |
| 导入、原生编译、Cook、打包与混合 | 发布 ZIP 的 CLI 已从干净解包环境构建合成四类声明。0.2.31 验证了 PNG、WAV 和带动画的原创 FBX 的无人值守导入与构建。网格和 31 帧动画使用同一 Skeleton，14 个自有成员在融合后哈希一致。0.2.69 可从公开依赖重建 UE4.27 桥接，在作者工程创建并存盘源蓝图，再从独立解包的 SDK 原生编译、Cook 及打包。 [素材构建报告](../build/Verification/SDK-Engineering/author-raw-art-toolchain-experiment/REPORT.md) · [公开作者桥接](../build/Verification/SDK-Engineering/public-author-bridge-0.2.68/REPORT.md) | 在隔离游戏验证成套角色和武器实际使用的作者素材。用仅有公开交付件的新作者会话执行第一组和第二组完整创作 |
| 选角与角色运行时 | 新旧角色能同时入队，未解锁空位实测排在末尾。现有动作模板含闪现。`character.skill` 按已注册角色和技能槽调用作者组件，经原版事务提交正数冷却。回调可延后总冷却，用于作者实现组内充能。`character.recovery-request` 提供原版治疗、回满玩家耐力和回满忍痛的入口，已完成双命名空间融合 | 实机检查新角色和原版角色的技能互相隔离，覆盖冷却、重载、队友及动作中断。完成恢复接口的边界和队友验收，补技能专精、充能 HUD、精力消耗与恢复策略、击退和移动输入接口 |
| 通用战斗接口 | 隔离实测玩家及队友收到原版最终点伤害并有护甲实扣，单人原版委托获正确归属并结算。开火边沿、玩家承伤前和普通确认击杀已有运行证据。0.2.35 完成接收器准入、持续伤害取消以及普通命中三类资源预判的原生作者编译、Cook、融合与隔离挂载 | 实测三个取消接口的玩家、队友、护甲、护盾及生命变化，包括同击破甲后的濒死判定。补上游来源与命中上下文，确认击杀继续覆盖具有独立死亡实现的变体、精英和特殊类型 |
| 装备 | 第三方武器与配件可研发并沿用原版扣点，研发可见条件已部分实测。`weapon.trace` 实机两次各扣一发并回调一次，原版对照枪照常扣弹。0.2.32 的 `weapon.can-fire` 已完成玩家普通射击扣弹前准入的原生作者编译、Cook 和融合。`weapon.reload-started` 已对普通与逐发装填做原生作者编译、Cook 和融合读回，已隔离实测战术、空仓、满弹匣与原版武器对照 | 实测准入允许、拒绝、空仓和原版武器；实测射线回退、玩家全自动及队友分支。0.2.58 半自动松手提交已验证基础扣弹、装填取消及原版武器对照。0.2.59 装填入弹通知通过普通弹匣隔离实测。0.2.60 逐发、低备弹和栓动作者样例通过隔离复测。队友已在隔离探针用例实测原版扣弹、射线回退和装填。还需实测其他开火取消路径与队友自主战斗。作者通过这些入口编写弹道、蓄力、多段和爆炸，并逐目标调用原版结算。武器模型动作、背挂、HUD、AI、改装与重载须单独取证 |
| 天赋 | 公开声明支持等级、解锁、条件、原版数值增益和纯脚本效果，有原版扣点和重复操作实测。`talent.level` 按稳定 ID 发布当前角色已学等级。`economy.research-request` 通过原版固定金额事务发放科研点。绷带和食物原版效果事件进入 0.2.24，隔离日志记录两次队友绷带成功回调。0.2.54 验证原版分类和独立树的作者图标正常融合并读回 | 实测自带图标渲染。实测天赋等级随购买、角色切换和重载刷新，实测玩家绷带和食物成功分支。核对精英击杀、等级、概率与科研点的完整天赋闭环，并核对三个新天赋在相应原版分类下的注册和实机效果 |
| 日常 | `kill-hostiles` 的进度和奖励已在隔离版核对。0.2.56 实测原版委托板接取、放弃、重接各一次通知。0.2.68 区域勘察样例从实际刷新和接取开始，入圈推进、守区中途原版写盘、冷启动恢复作者计数、离圈结算及完成后奖励去重均已验证。 [区域勘察实测](../build/Verification/SDK-Engineering/runtime-region-survey-positive-0.2.68/REPORT.md) | 用独立作者任务验收随机地图采样、区域内离场回退、相机、任务 Actor、引怪、清场和中间态对象恢复 |
| 世界状态与 Profile | 原版加点保存后，0 号、13 号的玩家 int32 字段冷启动切换各读回 101 和 102。0.2.29 作者组件实机在开始游玩前收到一次 `world-state.loaded`，读取 0 号已有值 101。0.2.66 用实际融合包验证兼容变更、缺包和切回组合。两个世界在兼容变更下显示两项提示并各从标题页进入对应地图。缺包时显示缺少的 Mod 和内容，四个 D/S 哈希保持。空白槽首次存档已验证 v2 Profile 标签。 [0.2.66 报告](../build/Verification/SDK-Engineering/runtime-world-profile-matrix-0.2.66/REPORT.md) | 验证显式恢复、装备和天赋与任务进度组合隔离、状态迁移及同世界后续提交回调 |
| 独立作者 | 已有主控构建的样例、包顺序回归和部分实机证据。两套独立 Windows AppContainer 实测各自目录可写、SDK 只读，对端、研发库和受保护档案读取被拒，两侧均用 0.2.69 公开 CLI 生成独立声明包。 [权限预检](../build/Verification/SDK-Engineering/l5-author-isolation-0.2.69/REPORT.md) | 验证同权限下的 UE4.27.2、编辑器桥接及独立模型工具会话。全新作者仅以公开 SDK、验收规格和素材完成第一组；第二作者以不同命名空间完成主 Goal 要求。主控现场验收共存、重排、依赖失败和回滚 |

## 实施顺序

1. 用原版保存动作封闭当前状态实测，并追踪退出、切世界和缺包路径。把通过的挂载、输入、杀伤和状态做成可复现公开工程样例。继续维护 1.0.52 的可复验指纹。如果把 1.0.54 作为 L5 目标，必须重新对照受影响的原版资产、构建指纹及实测，旧证据不自动迁移。
2. 先补可复用的角色及战斗原语。以两种不同作者组件验证伤害提交前判定、状态及资源操作、输入或技能接管和权威归属。为每个原语建立空处理、冲突组合及中断回归。
3. 给装备和天赋提供原版事务入口。用通用样例证明一次输入只发生一次正确的开火与扣弹；同一套入口由另一组件用于释放型动作。核对敌我伤害、护甲、队友和原生日常归属。
4. 扩充开放任务阶段及奖励事务，验证多阶段守区类型任务的接取、失败、恢复及一次性奖励。集中检查独立作者工程模板、发布 ZIP 和一键复现，然后执行两组黑箱验收。

阶段通过范围和实机证据独立记录。[公开运行时](SDK-Runtime-v1.md) · [工程验收总表](SDK-Engineering-Acceptance.md)

## 原版角色恢复的接入边界

从 1.0.52 `Player_BP_Child` 的原版 Cooked 解码核对以下三个入口。地址为 `ExecuteUbergraph_Player_BP_Child` 的字节码入口。

| 操作 | 入口 | 原版效果与约束 |
| --- | --- | --- |
| 存活角色加算治疗 | `reset_HP_step(float, bool, bool)`，533120 | 以正数调用，两个布尔参数都为 `false`，沿用本地控制、倒地、起身和特殊技能守卫。原版在生命上限截断，经 `set_HP_current` 更新 HUD、保存生命并检查 Buff，随后调用 `OFL_HP_check`。公开入口仍需校验正数、有限数和存活条件。 |
| 回满耐力 | `reset_steamina_current_to_max()`，811007 | 本地控制分支把耐力设为上限，刷新 HUD，清除 `reset_stamina_current` 计时器及恢复标志。 |
| 清空已累计忍痛 | `OFL_resistence_full()`，533997 | 原版把剩余忍痛容量恢复至上限并刷新 HUD。`reset_resistence_mode` 会启动原版恢复计时并进入受击相关流程，语义与立即回满不同。已有计时和倒地状态的组合仍需实测。 |

队友的原版 `reset_HP_step`（258722）和 `OFL_resistence_full`（259724）也已核对。治疗继续经过本地控制、倒地及起身检查，并调用原版生命 setter；忍痛回满会刷新 HUD。队友类未导出玩家的 `reset_steamina_current_to_max`，需独立验证队友的原版耐力流程。

`character.recovery-request` 已接入公开 `g2runtime` 和中央融合。两个作者命名空间各自通过 UE4.27.2 编译、Cook，再融合为单一 Pak。写回后核对了玩家、队友的原版恢复结算与调用顺序。妖怪兽道实机提交 150 生命，玩家 HUD 和原版动态档从 650 变为 800。0.2.48 隔离实测还确认一次原版跳跃后经作者请求把玩家耐力从 1207.849976 恢复到 1225。0.2.48 后台隔离实测确认椛以 550 生命载图后，经作者请求增加 150 生命并写回当前世界主动态档。队友档先克隆 550，随后保持该快照值。仍需实测满血、未初始化、倒地、即时承伤后的队友恢复和忍痛。[队友治疗证据](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/hp-clone-headless-r1/proof.json) · [公开接口](SDK-Runtime-v1.md#角色恢复请求) · [双作者融合证据](../build/Verification/SDK-Engineering/character-recovery-quota-preview-20261204/recovery-cooked-proof.json) · [生命读回](../build/Verification/SDK-Engineering/character-recovery-quota-preview-20261204/recovery-game-proof.json) · [耐力实机日志](../build/Verification/SDK-Engineering/character-recovery-vitals-preview-20261204/stamina-runtime-proof.json)

`character.stamina-recovery-delay` 按作者已注册的角色绑定。1.0.52 的 `check_start_reset_stamina` 在 806823 写入最终等待，806850 更新 HUD，806873 启动原版 `RetriggerableDelay`。SDK 在写入与消费之间选择等待时间，保留初始计算、两处原版读者与计时结束后的检查。角色号 6 和 153 的 Cooked 读回结构通过，独立 0.2.48 作者包融合及注册角色耐力等待已实测。冲刺精力不足还有入口及持续阶段两道原版门禁。[实机取样及融合证据](SDK-Engineering-Acceptance.md#2026-12-04-耐力恢复等待与-0248-作者预览)

公开 `stamina.cost` 接入原版 `cost_stamina` 的 808536–808633。作者可以在原版倍率之后修改本次扣减额，仍由原版限制范围、写值并更新 HUD。`stamina.sprint-health-ratio` 接入原版四个耐力门禁。按住和切换输入在 670840 汇合，瞄准后恢复跑动在 861834 检查正耐力，移动转入冲刺在 862286 将基础消耗与 `Can_Sprinting?` 合并，持续阶段在 809325 检查基础消耗。原版启动和持续扣减共享种类 `0`，均按实际耐力缺口经原版有符号生命调整入口结算。作者可以在比例回调中读取由 `talent.level` 发布的等级。仍需隔离实测耗尽继续、作者组合、关闭效果后停止和致死路径。[公开耐力消耗接口](SDK-Runtime-v1.md#调整玩家耐力消耗) · [生命代付接口](SDK-Runtime-v1.md#冲刺耐力不足时折算生命) · [等级回调](SDK-Runtime-v1.md#读取当前角色的天赋等级)

## 承伤事务的实现边界

1.0.52 已读回玩家和队友的伤害图。按原版分类之后、首次资源写入之前实现可拒绝的伤害事务。玩家和队友的生命直扣分支起点分别为 `506595`、`241725`。护甲分摊分别为 `511253`、`242788`，其中原版会先扣甲再算生命损失。纯护盾分支当次不溢出至生命。事务沿用原版同一次闪避判定、原版 DoT 分类及伤害来源，禁止为预判重复掷骰。取消后检查该伤害分支的后继栈，避免仍派发其受击副作用。验收应覆盖护甲耗尽、纯护盾、直接伤害、DoT、濒死分支及未订阅的原版行为。

玩家破甲路径在 `511556` 提交护甲，再于 `511668` 更新原版防御类型，之后在 `511994` 取生命防御倍率。`set_HP_DEF_rate%` 读取 `HP_DEF_*` 和角色修正。原版防御类型、物理材质、护甲保存和破甲移速变化保留在批准后的提交侧。

`damage.authorize` 在原版接收器写入命中字段前拒绝整次接收。`damage.dot-authorize` 在玩家 `536269`、队友 `261959` 的原版持续伤害事件前取消此跳。`damage.settlement-authorize` 提供普通命中前后的生命、护甲和护盾，可以据此判定预测生命是否从正值降到零。玩家及队友的直扣、破甲分摊和纯护盾共六个入口完成原生读回校验，原版闪避、护盾判向、资源更新和命中提示的调用数保持。[0.2.34 验证报告](../build/Verification/SDK-Engineering/runtime-dot-authorization-author-0.2.34/REPORT.md) · [0.2.35 验证报告](../build/Verification/SDK-Engineering/runtime-damage-projection-author-0.2.35/REPORT.md)

## Profile 的存档授权边界

以预启动校验返回的已激活 Profile 与冻结内容锁为依据。逐项比较旧世界登记的内容 ID 和槽号，允许新增内容，阻止缺包或已有 ID 的重编号。槽位界面可复用 broker 的逐槽状态与预览字段。继续游戏前要复核该槽的动态档、静态档和当前请求令牌。持久化与正常保存、备份、恢复及槽号复用一起验收。现有历史档没有 Profile 元数据，仍按现有原版流程载入。

内容映射比较已实现并通过自动测试。已存活跃 ID 必须仍存在于当前活跃映射并占用同一槽。当前内容更多时可继续，当前墓碑命中已存 ID 时报告缺失，单独重编造成原槽号变化时报告重映射。比较前校验两份锁与指纹。R5 旧档通过 Continue 的令牌与双档签名门禁并成功载图。公开混合构建的 `--save-infrastructure` 已在 Profile A 的两个世界实际写入标签并保留不同的 int32 状态。B 缺包时两个世界均拒绝载入，四个 D/S 哈希保持原值。冷启动切回 A，作者组件在 13 号及 0 号各读回 102、101。修订版在缺包时成功原样备份 13 号。空白槽位从「新游戏 → 跳过序章」进入避难所后，第一份动态存档的 v2 标签与激活回执完全一致。同 ID 的 Mod 版本变化及变更顺序的游戏内提示仍待验证。[组合实机报告](../build/Verification/SDK-Engineering/world-profile-state-isolated-a/REPORT.md) · [首次写盘报告](../build/Verification/SDK-Engineering/world-profile-new-world-isolated-v2/REPORT.md)

0.2.66 让兼容变化共享预览首行。用公开 CLI 构建原组合、版本变化且顺序反转、缺包三套 Profile。以 0 号、13 号双档副本验证 A → 变更 → 缺包 → A，旧令牌失效，四份档案的 SHA-256 和各自的 101、102 状态保持。兼容变更的两条文字在标题页预览同时出现，两个世界从标题页分别完整载入训练区及 139 号避难所。缺包在两个冷启动进程均由原版标题页展示具体 Mod 和内容并拒绝载入。 [管理器与标题页证据](../build/Verification/SDK-Engineering/runtime-world-profile-matrix-0.2.66/REPORT.md)

## 武器动作的接入边界

1.0.52 的 `weapon.trace` 已接入 `shooting_cost_ammo` 后紧邻原版 `shooting_trace_event` 的三条常规路径，分别覆盖玩家半自动、玩家全自动、队友。融合按调用和相邻原版动作定位。作者武器按 `Gun_type_number_current` 对照冻结武器行识别，处理成功后只替代本次常规射线，原版后坐力和动画照常执行。无订阅、组件缺失或回调返回 `false` 时回到原版射线。玩家特殊技能沿既有跳转直接调用原版射线。隔离实测玩家半自动两次各扣一发并只分派一次回调，未订阅原版武器照常扣弹。玩家全自动、队友射击和作者返回假的实机路径仍待核对。[实机报告](../build/Verification/SDK-Engineering/runtime-weapon-trace-author-0.2.26/REPORT.md)

蓄力需要扣弹前的动作准入。接受蓄力的作者组件先拦下原版开火，释放时校验武器、弹药及动作世代，确认后一次性提交原版射击成本，再由作者生成弹丸和命中。换枪、开始装填、倒地和组件退场取消待提交的动作。验证原版半自动、全自动、队友、空仓、长按、取消和重装填。

`weapon.can-fire` 在玩家全自动与半自动查完 `Ammo_current_state > 0` 后、在原版 `87525` 与 `642140` 的续流程栈建立前运行。其后半自动才调用角色弹药特性、全自动才设置射击事件。全自动特殊免扣弹路线保留。拒绝沿原版动作守卫的退栈路径离开。[0.2.32 验证报告](../build/Verification/SDK-Engineering/runtime-weapon-authorization-author-0.2.32/REPORT.md)

0.2.58 新增单机本地玩家半自动武器的 `weapon.fire-on-release`。按下只记录同一组件、武器行和槽位的请求，释放时再次校验并询问作者，随后复用原版开火和释放。回归已核对原版入口和 21 处装填、换枪、倒地及持枪状态写入后的取消。妖怪兽道隔离探针经两个原版输入包装器，实测作者枪按住不扣弹、松手扣一发、重复松手不再扣、开始装填后请求取消。原版对照枪仍在按下时扣弹。换枪、倒地、组件退场及作者拒绝待隔离实测。 [0.2.58 验证报告](../build/Verification/SDK-Engineering/runtime-weapon-release-portable-0.2.58/REPORT.md)

0.2.59 的 `weapon.reload-committed` 复用十处原版弹匣写入以及八条弹药写回、HUD 更新的后续路径。入口记录写入前的弹匣余弹，写回和刷新完成后仅在余弹增加时派发。普通武器隔离实测中，战术和空仓各一次，满弹、主动取消和原版对照枪均零次。栓动与泵动的作者配方结合扣弹后射线、开火准入和实际入弹通知，作者自行编排动画、上膛条件和中断清理。该批次留下逐发、低备弹及作者栓动组合用例。 [公开武器接口](SDK-Runtime-v1.md#自定义栓动或泵动武器) · [0.2.59 验证报告](../build/Verification/SDK-Engineering/runtime-reload-commit-portable-0.2.59/REPORT.md)

2026-12-07，`example.bolt` 用发布版 0.2.59 公开接口实测了付费射击、拉栓、原版入弹上膛及取消装填。作者霰弹枪逐发失败，装备融合用枚举名称后缀 `3` 选中了整批入弹分支。0.2.60 改用原版枚举表中的实际值 `4`，沿用同一作者包与内容锁完成隔离复测。作者枪四次逐发入弹各通知一次，低备弹只转移一发，栓动、装填上膛和取消装填通过。该轮留下队友装填和独立作者黑箱验收。 [0.2.59 复现](../build/Verification/SDK-Engineering/runtime-author-bolt-0.2.59/REPORT.md) · [0.2.60 验证](../build/Verification/SDK-Engineering/runtime-author-bolt-0.2.60/REPORT.md)

0.2.60 队友隔离用例已从原版一号槽加载作者武器。实测原版扣弹 12→11，作者射线回调一次并返回 `false`，随后进入原版射线，原版装填 11→13。原版武器对照保持相同弹量变化并走原版射线。冷启动实测存档副本后，同一队友仍装备作者枪，并以原版初始弹量再次跑通流程。队友自主索敌、实际命中及装备界面待验收。 [队友实机证据](../build/Verification/SDK-Engineering/runtime-companion-weapon-author-0.2.60/REPORT.md)

0.2.61 验证公开 `character.roll-request`。动作锁拒绝请求时作者组件零回调，作者接管后未触发原版翻滚或扣耐力，作者放行后正常执行原版翻滚及耐力结算。原版角色零回调且保留原版动作表现。隔离探针调用原版按键事件函数，冲刺分支另有 Cooked 结构证据。飞扑、匍匐和起身的组合动作仍待作者样例实现和实测。 [公开接口](SDK-Runtime-v1.md#接管角色翻滚输入) · [实机报告](../build/Verification/SDK-Engineering/runtime-character-roll-author-0.2.61/REPORT.md)

0.2.62 验证公开 `character.locomotion-input`。只使用公开接口的作者样例用翻滚回调进入自定义姿态，零耐力时仍可用跳跃退出，也可用冲刺退出。退出后允许下一次按下继续进入原版处理，原版松开事件持续执行，原版角色零回调。下一项移动能力的原版候选入口是统一生成五种基础速度的 `update_move_speed`。仍须实现姿态相关速度调整、即时刷新和异常中断清理，再验证飞扑、匍匐、起身动画及战斗效果。 [公开接口](SDK-Runtime-v1.md#接管跳跃或冲刺按下) · [隔离实测](../build/Verification/SDK-Engineering/runtime-character-posture-author-0.2.62/REPORT.md)

0.2.63 已在 `update_move_speed` 接入公开 `character.movement-speed`，并复用原版刷新事务提交翻滚、跳跃或冲刺回调后的速度变化。隔离作者样例实读 `345→155→345`，重复刷新保持 155，原版强制停止时为 20。五种常规速度字段均和倍率一致，原版角色对照保持原速度。倒地和起身动画状态有多条原版写入路径，仍需在同一 Pawn 上验证中断清理，另需验证跨图组件退场与真实飞扑、匍匐和起身动作。 [公开速度接口](SDK-Runtime-v1.md#调整角色移动速度) · [隔离实测](../build/Verification/SDK-Engineering/runtime-character-speed-author-0.2.63/REPORT.md)

0.2.64 的 `character.action-state` 在原版 Tick 后发布角色首次状态及变化。同一 Pawn 的原版倒地 setter 和过渡标记均触发了作者姿态清理，恢复可行动后移速回到 345。切到 139 号避难所时旧组件收到一次 `EndPlay`，新实例收到一次首次状态。原版角色全程零状态回调。仍需验收完整战斗致死与起身动画、公开接口下的实际飞扑和匍匐，以及存档重启和 Profile 缺包组合。 [公开状态接口](SDK-Runtime-v1.md#观察角色行动状态变化) · [隔离实测](../build/Verification/SDK-Engineering/runtime-character-lifecycle-author-0.2.64/REPORT.md)

0.2.65 接入公开 `character.dot-cleanse-request`。作者样例用原版入口施加燃烧与中毒，翻滚回调发出一次清除请求，两项原版状态与计时器均由 1 变为 0。尚未提交请求时和原版角色对照均维持两项效果。附着怪物清理已追踪原版路径，实机附着 Actor、HUD 和其它负面状态仍待验收。 [公开清除接口](SDK-Runtime-v1.md#请求清除原版持续伤害) · [隔离实测](../build/Verification/SDK-Engineering/runtime-character-cleanse-author-0.2.65/REPORT.md)

## 作者自定义日常的原版事务

`QS_accept_quest_day_main` 先把任务 ID 和结构添加到进行中列表，再保存并更新界面和任务图标。`QS_request_input_class` 按任务声明的输入 ID 查找已接取的结构，将计数增加到目标上限，保存当前任务结构并刷新界面，达到目标时走 `QS_request_complete`。原版 135 个不同任务输入 ID 均未占用 SDK 日常的 6001–9999 范围。编译器会检查活跃和退役日常的进度编号，冲突时拒绝融合。`QS_remove_quest` 从进行中列表移除任务与结构，保存后清理地点映射。原版完成函数也有处理未接任务的路径，公开接口应以已接任务的输入事务作为唯一提交入口。[原版事务跟踪](../build/Verification/SDK-Engineering/daily-quest-stock/native-trace-v2.json)

通用模板把原版整数进度作为已完成阶段数量，作者组件负责区域、计时、生成 Actor 和阶段内行为。融合器用冻结 ID 绑定本包拥有的任务，并将作者驱动任务从击杀推进分派中排除。原版委托板事务和冷重载已实测。公开说明给出阶段快照、事务通知和世界状态的组合用法。作者仍需通过守区样例验证旧 Actor、计时及延迟请求的清理和跨世界恢复。 [公开组合用法](SDK-Daily-Quests.md#组合阶段与生命周期)

新命名空间 `example.survey` 的区域勘察结合 `daily.stage`、`daily.lifecycle` 与 `world-state.loaded`。已从独立解压的 0.2.67 编译、Cook、打包、复用缓存融合，并从妖怪兽道冷启动触发一次回填通知。进图回填时 Pawn 仍处在位置初始化阶段，0/3 夹具未误推进。0.2.68 补充可选 UE4.27 桥接编辑流程与正确的参数类型描述。 [编辑、构建和隔离运行证据](../build/Verification/SDK-Engineering/runtime-region-survey-author-0.2.67/REPORT.md)

0.2.68 区域勘察正向用例用同一个作者内容锁，复用原版出生点和原版任务缓存、接取及保存。进圈后实际落盘为原版阶段 1/3 和作者计数 1。重开进程读回两者后推进至 2/3，离圈时发放一次 20 信用点，完成后冷启动无重发。测试覆盖定点区域样例，实际守区期间离场再入、地图随机点和任务对象恢复仍待验收。 [正向实机报告](../build/Verification/SDK-Engineering/runtime-region-survey-positive-0.2.68/REPORT.md)

0.2.69 的独立工程可用公开 PuerTS 文件重建桥接。用原生命名管道创建并存盘 `example.bootstrap` 蓝图后，从另一份 SDK 解包原生编译、Cook、打包。与区域勘察包自动融合后，在同一次隔离游戏冷启动中，两个命名空间各收到一次 `world-state.loaded`。该轮验证工具链和组件共存，完整独立作者创作仍待运行。 [工具链与实机证据](../build/Verification/SDK-Engineering/public-author-bridge-0.2.68/REPORT.md)

《新故乡》和第二题《接力哨站》已有分别交付的原创原始素材 ZIP、许可和 SHA-256 清单。公开 0.2.69 在 UE4.27.2 复验了 26 件静态模型、两具角色蒙皮、22 个额外动作和 38 个音图文件。动作逐一读回，分别引用本组 Skeleton。作者正式开工前仍需验证受限环境内的工具，实机确认角色重定向、武器和配件模型绑定与任务演出。 [素材与导入证据](../build/Verification/SDK-Engineering/l5-author-media-0.2.69/REPORT.md)

0.2.70 为配件公开 `displayMesh`。隔离候选的原版背挂显示表保留 107 条原有记录，新配件编号 108 使用作者自有网格和所选原版样板变换。负例确认同命名空间中的 Texture2D 无法冒充 StaticMesh。配件的手持 Actor、主武器网格绑定和角色实际动作仍需分项验收。 [配件显示表验证](../build/Verification/SDK-Engineering/equipment-author-display-0.2.69/REPORT.md)

0.2.71 新增武器 `baseStats`，开放基础伤害、射击间隔、弹匣、普通和空仓装填，以及散布、后坐与射程。采用同一样板的两把通用测试枪对照，9 条原版枪表行均保持。实机验证通过正常枪表读取和原版装填入口，校准组空仓完成时间晚于对照组。等 DPS 目前采用基础枪表口径，受控目标上的连续命中和实扣值待验收。 [基础数值及实机证据](../build/Verification/SDK-Engineering/equipment-base-stats-0.2.71/REPORT.md)

0.2.71 的自动开火诊断用原版输入与实际扣弹打点。对照组与校准组分别扣弹 12 和 22 发，间隔中位数为 0.150082 秒和 0.093756 秒，分别符合原版基础设置和校准设置。对照轮的 0.514 秒断档保留在完整数据及均值中。该项为发射节奏证据。 [原版射击时序](../build/Verification/SDK-Engineering/equipment-dps-0.2.71/REPORT.md)

0.2.71 同靶诊断将变换先写入带类型的局部变量后，原版瞄准和枪口射线正常命中训练靶并实际扣血。实际使用原版第 5 行的枪与校准组普通命中请求 DPS 相差约 0.032%，短轮实扣估计相差约 1.9%。保留逐发写入及靶生命不足造成的截断，完整弹匣、带换弹的持续 DPS 和作者成品仍待验收。 [同靶射击与实扣报告](../build/Verification/SDK-Engineering/equipment-dps-0.2.71/REPORT.md#原版射线和枪靶实扣)

同一候选的两组完整首匣分别命中 30/30 和 26/26，均通过原版自动换弹并打完第二匣。以首发到下一匣首发计算，含换弹的实扣 DPS 分别为 1,550.47 和 1,125.53。约一秒的恢复开火采样重试计入实测周期，无法从本轮观测精确分辨自动空仓换弹的时长差。独立作者成品仍待验证。 [完整弹匣与空仓续射](../build/Verification/SDK-Engineering/equipment-dps-0.2.71/REPORT.md#完整弹匣与空仓续射)
