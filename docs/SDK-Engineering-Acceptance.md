# SDK 工程化验收总表

## 2026-12-10 世界存档的兼容变化与缺包组合

0.2.66 修复版本或包哈希与加载顺序同时变化时预览少一项的问题。三套 Profile 使用公开 CLI 和共享缓存构建，45 项定向回归通过。托管隔离目录完成 A → 兼容变更 → 缺包 → A，验证旧令牌失效、四个 D/S 哈希与自定义状态不变。G2Depart 1.0.52 标题页四次冷启动实测通过。两个兼容档各显示两条变化并载入对应地图，两个缺包档均显示缺失 Mod 及内容并留在标题页。先前原组合返回后从作者组件实机读回两个世界的 101、102。显式恢复及装备、天赋、日常进度组合仍按主 Goal 验收。 [0.2.66 构建与运行证据](../build/Verification/SDK-Engineering/runtime-world-profile-matrix-0.2.66/REPORT.md)

## 2026-12-04 作者武器装填开始通知与 0.2.57 作者预览

`weapon.reload-started` 以作者的武器稳定 ID 订阅，由中央融合解析武器表行。玩家普通装填与逐发装填的两个原版状态提交处均检查从未装填到装填中的转换，然后向作者事件传入原版槽位、武器行和装填前的弹匣余弹。作者可用该通知取消待提交动作，原版继续完成后续装填步骤。涵盖开火准入、射线接管、装填通知共存的图审计通过。24 项融合与导出回归通过，追加组合后两项装填定向复测通过。[公开接口](SDK-Runtime-v1.md#自有武器开始装填)

首轮作者探针的 CustomEvent 类型描述没有生成参数引脚，融合按合同拒绝。修正为引擎引脚类型对象后，探针通过 UE4.27.2 原生编译和 Cook，三个参数以原版整数类型读回。干净解包的 0.2.57 使用共享原版缓存融合单一 34 成员 Pak，SHA-256 为 `6cff62a718354d1eb29ca540d9950dc57d11e85787a945e14504a53e61d03df4`。武器行 13 的两个通知调用和 VM 跳转均实际读回。换枪取消和延时射击提交仍待接入。[0.2.57 作者预览](../build/Verification/SDK-Engineering/runtime-weapon-reload-portable-0.2.57/G2ModSDK-0.2.57.zip) · [原生编译](../build/Verification/SDK-Engineering/runtime-weapon-reload-portable-0.2.57/author-output-r1/compile.log) · [读回证明](../build/Verification/SDK-Engineering/runtime-weapon-reload-portable-0.2.57/reload-proof.json) · [融合回执](../build/Verification/SDK-Engineering/runtime-weapon-reload-portable-0.2.57/fusion-r1/receipt.json)

**普通装填 GAME_PASS。** 后台隔离诊断包保留 0.2.57 的通知和原版事务，只在玩家一秒计时器驱动原版持枪及两次连续装填输入。五份独立副本均在妖怪兽道载入。作者武器战术装填 7→13 发及空仓装填 0→12 发，各收到一次事件。原版同源武器战术装填同样 7→13 发，作者组件收到零次事件。作者满弹匣的 12 发和 13 发两种种子都未进入原版装填状态，也未发通知。13 发种子在用例结束后读回 12 发。测试留存原有动画和枚举警告，逐发装填实机与动画效果仍待验证。[诊断包差异](../build/Verification/SDK-Engineering/runtime-weapon-reload-isolated-0.2.57-r2/driver-receipt.json) · [战术装填](../build/Verification/SDK-Engineering/runtime-weapon-reload-isolated-0.2.57-r2/author/proof.json) · [空仓](../build/Verification/SDK-Engineering/runtime-weapon-reload-isolated-0.2.57-r2/empty-author/proof.json) · [原版对照](../build/Verification/SDK-Engineering/runtime-weapon-reload-isolated-0.2.57-r2/stock-control/proof.json) · [满弹匣](../build/Verification/SDK-Engineering/runtime-weapon-reload-isolated-0.2.57-r2/nominal-full-author/proof.json)

## 2026-12-04 日常生命周期通知与 0.2.56 作者预览

0.2.55 诊断日志经过原版成功分支、公共返回出口以及 SDK 的单机检查，随后被委托管理器 Actor 的 Authority 检查拦住。0.2.56 按原版事务的 `REF_player` 检查有效性和 Authority，接取、放弃、完成共用该作用域，再按稳定任务 ID 寻找作者组件。三处 Cooked 写回与读回通过。24 项生命周期及融合回归和 90 项日常打包及运行时回归通过。干净解包构建复用作者 Cooked 内容和原版缓存，14 成员 Pak 的 SHA-256 为 `643c3009773498cc5debd7f2d5b3b9920fea3fe1135a252918397d8475f77329`。[旧版诊断](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-debug-0.2.55/active-stage-headless/progress.log) · [0.2.56 预览包](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-portable-0.2.56/G2ModSDK-0.2.56.zip) · [融合回执](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-portable-0.2.56/fusion/receipt.json)

**完成通知、进行中冷重载和奖励去重 GAME_PASS。** 妖怪兽道隔离版 0/3→1/3→2/3→完成，收到一次原版完成通知，原版背包新添一件金色装备、信用点增加 20。完成后另起进程，余额、装备和唯一完成记录保持一致，未再请求进度或发出完成通知。另以游戏实际写出的 1/3 快照单独冷启动，只发出两次阶段推进请求，再收到一次完成通知，该分支亦到账一次 20 信用点与一件金色装备。[完整推进](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-isolated-0.2.56/background/progress-proof.json) · [完成后重启](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-isolated-0.2.56/background/cold-restart-proof.json) · [从 1/3 冷重载](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-isolated-0.2.56/checkpoint-restart/resumed-from-stage-one-proof.json)

**委托板接取、放弃、重接及重接后冷启动 GAME_PASS。** 两条同 ID 的邀约夹具经用户在原版委托板操作，日志依次收到一次接取、一次放弃、一次重接。重接后落盘为一条进行中委托。新进程使用原版落盘副本，进度保持 0/2，无重播通知或发奖。另用同一融合包重跑阶段任务和 1/3 中间档，完成后再重启仍只发一次奖励。 [委托板和阶段复验](../build/Verification/SDK-Engineering/runtime-daily-board-restart-0.2.56-20261210-221627/REPORT.md)

## 2026-12-04 作者日常结算与 0.2.55 作者预览

**分段推进、装备及信用点奖励 GAME_PASS。** 0.2.38 使用已接夹具后台载图后完成第三阶段，在任务保存之后、发奖之前发生空地址写入。装备抽取曾直接把随机函数表达式用作 `EX_SwitchValue` 的索引。UE4.27.2 的索引步骤读取属性地址，0.2.55 先把抽取结果写入局部整数变量，再由 Switch 读取。原版装备发放、原版信用点结算及未匹配任务的原抽奖路径保留。24 项定向回归通过。干净 SDK 解包环境复用已 Cook 的作者包和原版缓存，14 成员 Pak 的 SHA-256 为 `9d5540666e479f63969059cf2e6d2a50585bbc8a8823659f383f2e922fdb4399`。[0.2.38 崩溃日志](../build/Verification/SDK-Engineering/runtime-daily-lifecycle-isolated-0.2.38/active-stage-headless/progress.log) · [0.2.55 预览包](../build/Verification/SDK-Engineering/runtime-daily-reward-portable-0.2.55/G2ModSDK-0.2.55.zip) · [融合回执](../build/Verification/SDK-Engineering/runtime-daily-reward-portable-0.2.55/fusion/receipt.json)

0.2.55 按相同字节重制旧版的已接 0/3 静态档，以三个作者回调和原版存档读回确认 0/3 → 1/3 → 2/3 → 完成。信用点从 7916.4755859375 增至 7936.4755859375，背包新增一件来自第三奖池金装筛选的装备，原版目录行号为 378。冷重启保留一条完成记录、余额和装备，作者探针未重复请求进度。初始已接状态由夹具预置。**完成生命周期 FAIL。** 作者探针未记录完成通知，接取、放弃、重接及进行中间态冷重载仍待验证。[分段与奖励证据](../build/Verification/SDK-Engineering/runtime-daily-reward-isolated-0.2.55/active-stage-headless/progress-proof.json) · [冷重启证据](../build/Verification/SDK-Engineering/runtime-daily-reward-isolated-0.2.55/active-stage-headless/cold-restart-proof.json) · [启动](../build/Verification/SDK-Engineering/runtime-daily-reward-isolated-0.2.55/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/runtime-daily-reward-isolated-0.2.55/Rollback-Isolated.cmd)

## 2026-12-04 作者天赋图标与 0.2.54 作者预览

`build-mixed` 接受天赋的可选 `detail.icon`。融合核对纹理属于注册天赋的同一 Mod，并将公开原生 `Texture2D` 引用绑定到数据表与对应天赋按钮。原版「特殊」分类的首张模板卡省略了 `spell_type`，现在使用完整原版卡的属性模板补齐默认省略字段。干净解包的 SDK 复用已 Cook 的示例纹理及原版缓存。原版「特殊」与独立树的两项天赋在 14 成员 Pak 中通过实际写回、图标引用和 EDL 依赖读回。融合 SHA-256 为 `e834b33634f6b90d8bde033304c62d69fce0ba34aa0ce8499370b7cf69b4788e`。30 项定向回归通过。干净解包的负例在融合前拒绝了同包的 `SoundWave`。游戏内渲染 PENDING。[类型拒绝日志](../build/Verification/SDK-Engineering/runtime-talent-icons-portable-0.2.54-r1/wrong-type-rejected.log) · [公开声明](SDK-Talent-Trees.md#公开打包与融合) · [作者预览](../build/Verification/SDK-Engineering/runtime-talent-icons-portable-0.2.54-r1/G2ModSDK-0.2.54.zip) · [Cooked 读回证明](../build/Verification/SDK-Engineering/runtime-talent-icons-portable-0.2.54-r1/icon-readback-proof.json) · [融合回执](../build/Verification/SDK-Engineering/runtime-talent-icons-portable-0.2.54-r1/fusion/receipt.json)

## 2026-12-04 原版天赋分类扩展与 0.2.53 作者预览

新版 `build-mixed` 将声明为原版分类的被动天赋放到对应分类和层数的原生横排，并为扩展行保留滚动空间。原版完整和按层刷新数组包含新按钮，独立树的条件和计数路线仍可同时使用。窗口写回失败由新增滚动容器的编号式 FName 引起，改用普通名称后原生写回及严格读回通过。干净解包环境复用缓存，合并声明包与旧天赋等级作者包，得到 12 成员 Pak，SHA-256 为 `d9985e14f176c68cb36c2a37b452071b2233bca56b3576d99c4d984bf63ae833`。既有独立树天赋仍是 124，战斗、辅助和生存新行分别为 125、126、127。30 项定向回归通过。新图标目前沿用原版同层模板。[公开声明](SDK-Talent-Trees.md#公开打包与融合) · [0.2.53 作者预览](../build/Verification/SDK-Engineering/runtime-stock-talent-portable-0.2.53-r1/G2ModSDK-0.2.53.zip) · [融合回执](../build/Verification/SDK-Engineering/runtime-stock-talent-portable-0.2.53-r1/fusion/receipt.json)

**混合包载图和既有等级 GAME_PASS。** 隔离版挂载修正版 Pak 并载入妖怪兽道，既有独立天赋的作者组件重新读到 2 级。十份原始存档的哈希保持一致。桌面正在用于其他游戏，本轮未切换前台。新增原版分类按钮的可见性、横向滚动和购买扣点仍为 PENDING。[载图证据](../build/Verification/SDK-Engineering/stock-talent-isolated-0.2.53/startup-proof.json) · [隔离启动](../build/Verification/SDK-Engineering/stock-talent-isolated-0.2.53/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/stock-talent-isolated-0.2.53/Rollback-Isolated.cmd)

## 2026-12-04 科研点发放与 0.2.52 作者预览

`economy.research-request` 汇总玩家组件返回的正有限请求，在单机当前存档已就绪后调用一次原版 `get_ECO_tech(1, Amount)`。原版事务读取并保存 `GG_save_S`，固定金额分支沿用原版余额上限。4 项定向回归覆盖公开签名、与恢复 Tick 共存的图跳转以及导出闭包。UE4.27.2 作者探针原生编译、Cook，从干净解包的 0.2.52 与天赋等级包一起复用缓存融合。14 成员 Pak SHA-256 为 `1d86318501ef0dae027c64cdfdbb1b0b12e5fe656a16c39d23b4a1059c32dc0e`，L2 Cooked 和 L3 PASS。[公开接口](SDK-Runtime-v1.md#发放科研点) · [0.2.52 作者预览](../build/Verification/SDK-Engineering/runtime-research-request-portable-0.2.52/G2ModSDK-0.2.52.zip) · [融合回执](../build/Verification/SDK-Engineering/runtime-research-request-portable-0.2.52/fusion/receipt.json)

**科研点发放 GAME_PASS。** 妖怪兽道两个同源隔离副本独立载图，作者探针在每次运行只提交 200 点。当前世界的 `GG_save_S_0.sav` 均从 9531 增至 9731。复测监测读回连续 5 秒稳定，含多次后续存档写入。同源的天赋等级对照仍为 9531，原始存档哈希复查一致。原版写回使用 `ECO_TECH`，复测用大小写无关的字段匹配，第一轮原始日志保留。精英触发及概率尚未纳入本次用例。[实机证据](../build/Verification/SDK-Engineering/research-request-isolated-0.2.52/background-research-recheck-proof.json) · [隔离启动](../build/Verification/SDK-Engineering/research-request-isolated-0.2.52/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/research-request-isolated-0.2.52/Rollback-Isolated.cmd)

## 2026-12-04 已学天赋等级与 0.2.51 作者预览

公开 `talent.level` 以作者的稳定天赋 ID 绑定融合行，在两处当前角色天赋表载入后发布等级，在原版购买保存后发布被购买天赋的等级。原版活跃角色的内存表是数据来源。初轮空增益表写回时缺少键值类型，读回与原版空表不同，现明确写入原版 `ByteProperty`、`FloatProperty` 类型。纯脚本示例的空增益表已通过严格读回。作者探针经 UE4.27.2 编译、Cook，干净解包的修正版 0.2.51 复用原版资产缓存融合。单一 Pak SHA-256 为 `47c9ca0c754fcf693c9997569367555447d7db000bb2a51fd6f121c32e8346ab`，10 项定向回归通过。L4 仍待验证初始等级、购买后通知、角色切换和重载。[公开接口](SDK-Runtime-v1.md#读取当前角色的天赋等级) · [0.2.51 作者预览](../build/Verification/SDK-Engineering/runtime-talent-level-portable-0.2.51-r1/G2ModSDK-0.2.51.zip) · [融合回执](../build/Verification/SDK-Engineering/runtime-talent-level-portable-0.2.51-r1/fusion/receipt.json)

**载入天赋等级 GAME_PASS。** 从现有妖怪兽道隔离档制作两份测试副本。一份保留原状，另一份在原版 `Spell_map_save_data_AYA` 增加融合分配的 124 行，初始等级为 2。使用同一融合 Pak 分别后台载图，作者组件日志分别读到与存档相符的 `level=0` 和 `level=2`。原始十份存档的哈希经复查一致。购买、切换角色和重新打开同一已购买存档仍需实测。[种子副本](../build/Verification/SDK-Engineering/talent-level-isolated-0.2.51/seed-copy.json) · [未学对照](../build/Verification/SDK-Engineering/talent-level-isolated-0.2.51/background-talent-unlearned-proof.json) · [已学等级](../build/Verification/SDK-Engineering/talent-level-isolated-0.2.51/background-talent-level-proof.json) · [隔离启动](../build/Verification/SDK-Engineering/talent-level-isolated-0.2.51/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/talent-level-isolated-0.2.51/Rollback-Isolated.cmd)

## 2026-12-04 冲刺生命代付与 0.2.50 作者预览

公开 `stamina.sprint-health-ratio` 已接入四个原版耐力门禁，实际生命代付由原版有符号生命调整入口处理。起步和持续扣减均按 `stamina.cost` 调整后的缺口结算。真实玩家 Cooked 图的跳转、读回及双适配器组合通过。公开回调探针经 UE4.27.2 编译、Cook，使用干净解包的 0.2.50 与上一版作者消耗组件缓存融合，单一 Pak SHA-256 为 `ab5e521d4aaa02637e17b8ce3f2dc8a96c2deaa1b2045cdf98f05ac991682df7`。L3 PASS，隔离实机仍待记录实际扣减。[公开接口](SDK-Runtime-v1.md#冲刺耐力不足时折算生命) · [0.2.50 作者预览](../build/Verification/SDK-Engineering/runtime-sprint-health-portable-0.2.50/G2ModSDK-0.2.50.zip) · [真实资产读回](../build/Verification/SDK-Engineering/sprint-health-cooked-20261204/receipt.json) · [融合回执](../build/Verification/SDK-Engineering/runtime-sprint-health-portable-0.2.50/fusion/receipt.json)

五项定向回归通过。隔离启动器校验并挂载了双作者 Pak，游戏进入主菜单加载流程。桌面在运行另一个游戏，本轮止于挂载证据。欠额生命扣减、恢复正常冲刺和倒地的实机结果仍为 PENDING。[隔离日志](../build/Verification/SDK-Engineering/sprint-health-isolated-0.2.50/game-20261204-131056-813.log) · [隔离启动](../build/Verification/SDK-Engineering/sprint-health-isolated-0.2.50/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/sprint-health-isolated-0.2.50/Rollback-Isolated.cmd)

## 2026-12-04 玩家耐力消耗回调与 0.2.49 作者预览

`stamina.cost` 在原版倍率之后和资源扣减之前处理有限非负的作者返回值，多个组件按 Mod 解析顺序串接。继续由原版完成耐力上下限、HUD 和后续恢复。本轮发布闭包包含适配器。单资产 Cooked 写回及跳转读回通过。独立作者探针从 0.2.49 解包环境完成 UE4.27.2 Blueprint 编译、Cook、封装和共用缓存融合。融合 Pak SHA-256 为 `a6f1ea47e5468ce096e861a71f9c1cea4bd9091fb32567683809548f6b76f5f5`，L3 PASS。隔离实机 PENDING。资源耗尽后的动作许可和支付仍需接入。[公开接口](SDK-Runtime-v1.md#调整玩家耐力消耗) · [0.2.49 作者预览](../build/Verification/SDK-Engineering/runtime-stamina-cost-portable-0.2.49/G2ModSDK-0.2.49.zip) · [单资产读回](../build/Verification/SDK-Engineering/stamina-cost-cooked-20261204/receipt.json) · [融合回执与成员清单](../build/Verification/SDK-Engineering/runtime-stamina-cost-portable-0.2.49/fusion/receipt.json)

新接口真实资产回归及 `tests/platform`、`tests/manager` 共 702 项通过，另有 73 个子用例通过。0.2.48 队友定量治疗另见下方后台复测，忍痛仍待取得实测读数。

## 2026-12-04 耐力恢复等待与 0.2.48 作者预览

**耐力恢复等待 GAME_PASS。** `character.stamina-recovery-delay` 按作者角色 ID 分派。SDK 在 HUD 与 `RetriggerableDelay` 消费同一原版变量前接受正有限值。零值、无组件和原版角色路径保留原版值。角色编号 6 和 153 的 Cooked 读回与跳转检查通过。独立 0.2.48 作者包编译、Cook 并复用共用缓存融合，单一 Pak SHA-256 为 `4a82b92d742ae94680a464a027e193d7de21b5429f02907ec837034f8ec7ef4b`。妖怪兽道的注册角色跳跃时，作者回调记录原版 1.5 秒及返回值 0.25 秒。首张截图显示耐力仍低于上限，第二张在输入后 584–730 毫秒内已回到 1000 / 1000。取样分辨率支持恢复发生在原版 1.5 秒等待以内。[公开接口](SDK-Runtime-v1.md#调整耐力恢复等待时间) · [融合成员及角色绑定](../build/Verification/SDK-Engineering/stamina-delay-author-0.2.48/fusion/receipt.json) · [实机日志](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/game-20261204-123532-861.log) · [取样区间](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/delay-jump-frames.json) · [耐力未满](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/delay-jump-frame-0.png) · [耐力回满](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/delay-jump-frame-1.png) · [隔离启动](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/stamina-delay-isolated-0.2.48/Rollback-Isolated.cmd)

0.2.48 预览补齐两个恢复适配器。独立解包后经 `python -I` 使用公开 `build-mixed` 和已有作者探针，从共用缓存读取原版资产，产出与工作区构建 SHA-256 完全一致的 6 成员 Pak。`tests/platform` 与 `tests/manager` 共 700 项及 73 个子用例通过。[0.2.48 作者预览](../build/Verification/SDK-Engineering/runtime-recovery-portable-0.2.48/G2ModSDK-0.2.48.zip) · [干净解包证明](../build/Verification/SDK-Engineering/runtime-recovery-portable-0.2.48/portable-proof.json)

**玩家耐力回满 GAME_PASS。** 同一 0.2.48 资源探针隔离版在妖怪兽道执行一次原版跳跃。作者组件先记录 1207.849976 / 1225，下一帧记录 1225 / 1225，两条日志相距 8 毫秒。这条用例覆盖主动回满请求。耐力恢复等待、忍痛和队友定量治疗各自验收。[实机日志及数值](../build/Verification/SDK-Engineering/character-recovery-vitals-preview-20261204/stamina-runtime-proof.json) · [隔离启动](../build/Verification/SDK-Engineering/character-recovery-vitals-isolated-20261204/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-recovery-vitals-isolated-20261204/Rollback-Isolated.cmd)

**队友存档路由静态 PASS。** 首轮把两份档的椛生命均设为 550，运行后 `GG_save_D_0.sav` 为 1030，`GG_save_D_AI_5.sav` 仍为 550。原版队友 `load_player_HP_current` 经玩家的 `GG_load_AI_HP_current` 和 `GSS_AI_HP_current_cache` 从当前世界动态档读取 `AI_HP_current_MMJ`。`save_player_HP_current` 经 `GG_save_AI_HP_current`、`SSS_AI_HP_current_cache` 与 `save_D_slot_loco_end` 写回同一动态档。`GG_copy_save_data_to_AI` 另行将主档克隆到 `GG_save_D_AI_5.sav`，两份档的写入时机不同；第二次载入后两份档均读回 1030。首次具体哪一次事务写入 1030 仍为 UNKNOWN。战斗中即时承伤后的治疗仍需比较命中、治疗前后实际生命和当前世界主动态档。[首次隔离日志](../build/Verification/SDK-Engineering/character-recovery-vitals-isolated-20261204/game-20261204-042400-831.log) · [第二次读回](../build/Verification/SDK-Engineering/character-recovery-vitals-preview-20261204/stamina-runtime-proof.json)

0.2.48 队友治疗复测将友伤和恢复作者包融合成 8 成员 Pak，SHA-256 为 `14309204d32b372562025a7cff0dcdd0b92ee164e22dbeb7d0f6397ca080af6f`。测试副本把椛的起始护甲设为 0，保留 1030 生命。游戏载入时，`GG_save_D_AI_5.sav` 被写成与 `GG_save_D_0.sav` SHA-256 相同的内容，复现了原版克隆路径。F10 已触发，现有命中对象为木箱。该次 F10 交互未覆盖队友或忍痛恢复。[融合成员](../build/Verification/SDK-Engineering/companion-treatment-author-0.2.48/fusion/receipt.json) · [存档时间线](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/companion-bank-timeline.jsonl) · [实机日志](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/game-20261204-124217-956.log) · [隔离启动](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/Rollback-Isolated.cmd)

**队友定量治疗与存档先后顺序 GAME_PASS。** 复用同一 0.2.48 隔离安装及 8 成员 Pak，在独立副本分别给当前主动态档、队友克隆档及两份备份设为 550 / 725 / 890 / 925。后台真实载入妖怪兽道，克隆档先从 725 写为 550。随后恢复探针在生命低于 700 时请求 150，主动态档精确由 550 增至 700，克隆档保持 550，两份备份仍为 890 和 925。该用例证明低血量队友的原版治疗写回及两份档分歧的顺序。历史首轮 1030 的来源、战斗受击后的治疗及忍痛回满仍待取证。[后台实机与 Pak 哈希](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/hp-clone-headless-r1/proof.json) · [存档时间线](../build/Verification/SDK-Engineering/companion-treatment-isolated-0.2.48/hp-clone-headless-r1/timeline.jsonl)

## 2026-12-04 公开原版角色恢复

`character.recovery-request` 接入原版 Pawn Tick。两套独立命名空间作者组件各自完成 UE4.27.2 原生编译和 Cook，复用原版解码缓存融合成一个 8 成员 Pak。写回与读回复核通过。普通恢复入口沿用原版加算治疗、回满玩家耐力和回满忍痛事务。[公开接口](SDK-Runtime-v1.md#角色恢复请求) · [双作者 Cooked 证据](../build/Verification/SDK-Engineering/character-recovery-quota-preview-20261204/recovery-cooked-proof.json)

**玩家生命 GAME_PASS。** 妖怪兽道对照副本保持 650 生命。第二个作者组件只在生命低于 700 时请求恢复 150。同一初始存档的 HUD 和原版动态档均读回 800，十个来源存档 SHA-256 均保持。F7 点按未能单独完成有效验证。耐力与忍痛、队友恢复、倒地以及重载后行为仍为 PENDING。[对照 HUD](../build/Verification/SDK-Engineering/character-recovery-preview-20261204/health-after-F7.png) · [150 点加算 HUD](../build/Verification/SDK-Engineering/character-recovery-quota-preview-20261204/health-after-quota.png) · [存档读回](../build/Verification/SDK-Engineering/character-recovery-quota-preview-20261204/recovery-game-proof.json) · [隔离启动](../build/Verification/SDK-Engineering/character-recovery-quota-isolated-20261204/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-recovery-quota-isolated-20261204/Rollback-Isolated.cmd)

## 2026-12-04 融合构建的原版解码缓存

`build-mixed --stock-cache` 实测通过两个已有日常委托包的公开融合入口。8 个 Pak 成员通过提取、哈希及 Cooked 读回检查。原版枚举另做冷读和热读，热读结果与首次解码完全一致且未启动提取器。验证保留 Pak、内容锁、回执和压缩缓存，确认可重建的中间文件已按清单移入 `trash`。本轮无游戏内验收。[融合回执](../build/Verification/SDK-Engineering/stock-cache-mixed-proof-20261204/receipt.json) · [原版热读回执](../build/Verification/SDK-Engineering/stock-cache-proof-20261204-034701-050754/receipt.json)

## 2026-12-03 公开 SDK 原始素材与四类融合

0.2.31 干净作者工程通过 UE4.27.2 原生导入、编译和 Cook，用公开 CLI 把合成 PNG、WAV、带动作的原创 FBX 和作者蓝图放入单一 Pak。最终 Pak 提取出的 14 个作者成员与暂存 Cooked 文件哈希一致，骨骼网格与 31 帧动画共享 Skeleton。额外纯素材包再与原有两组声明联合编译，角色、装备、天赋、日常和存档基建全部参与融合。融合 124 个成员，延续原来全部冻结 ID，10 个自有媒体成员逐项哈希一致。L2 Cooked 和 L3 PASS，隔离游戏使用 PENDING。[素材与四类融合报告](../build/Verification/SDK-Engineering/author-raw-art-toolchain-experiment/REPORT.md)

公开作者工程还独立安装了 PuerTS 和 UE4 MCP Bridge。使用短目录及 `-MaxParallelActions=3` 完成原生 Editor 插件编译。实时连接、以该环境发起的新 Blueprint 创作和黑箱权限隔离继续单独验收。[UBT 日志](../build/Verification/SDK-Engineering/author-raw-art-toolchain-experiment/author-bridge-ubt-3-jobs.log)

主 Goal 为 [GOAL_SDK_ENGINEERING.md](../GOAL_SDK_ENGINEERING.md)。目标版本为 G2Depart 1.0.52、UE4.27.2、Pak V11。证据级别依次为 OFFLINE、COOKED、GAME、RELEASE。离线测试、历史候选和局部实测均限定对应版本、场景与能力。

## 2026-12-03 公开点伤害实机复核

- 0.2.18 开火输入 GAME_PASS。同一作者组件在妖怪兽道启动后连续收到两组原版 Shoot 按下与释放回调。实际弹丸、扣弹和远端客户端派发暂不计证。[隔离复验](../build/Verification/SDK-Engineering/public-fire-isolated/REPORT.md)

- 0.2.19-r2 承伤前和确认击杀阶段性 GAME_PASS。妖怪兽道记录玩家承伤前回调及一次 F9 击杀回调。同帧目标为 `MG_AI_enemy_N_S015`。实扣变化、队友回调和特殊敌人的独立死亡路径仍待核对。[隔离复验](../build/Verification/SDK-Engineering/public-combat-events-isolated/REPORT.md)

- 0.2.20 世界整数字段与独立存档基建组合 L2/L3 PASS。0 号世界旧档回填实测 PASS。原版能力加点已触发活动档写入，但 SDK 字段缺失，记为 L4 FAIL。13 号档的活动动态文件保持种子哈希。[隔离诊断](../build/Verification/SaveInfrastructure/isolated-r4-world-state/REPORT.md)

- 同槽重载修复版的原版加点、双世界整数字段与冷启动阶段性 GAME_PASS。先后向隔离 0 号、13 号写入 101 和 102，退出重启后又在游戏内分别读回。后续跟踪确认 13 号从自己的 LV.1 动态档原版升级到 LV.3。只给 13 号灵巧加点后，0 号仍为种子哈希。装备、任务和不同 Profile 的全量隔离仍待逐项实测。[双世界报告](../build/Verification/SaveInfrastructure/isolated-r4-world-state-r2/REPORT.md)

- 0.2.23 独立作者样例从新解包目录用原生 UE4.27.2 编译和 Cook，再通过公开 CLI 打包并融合成单一 8 成员 Pak。L2/L3 PASS，组合 L4 和独立作者 L5 PENDING。[公开作者工程验证](../build/Verification/SDK-Engineering/runtime-author-blank-0.2.23/REPORT.md)

- 管理器混合构建回执已增加经验证的冻结内容锁。安装与预启动重新核对作者包哈希、注册 ID、槽号与墓碑指纹。真实 0.2.23 包读回世界状态槽 1。[含冻结锁的托管回执](../build/Verification/SDK-Engineering/runtime-author-blank-0.2.23/managed-receipt-with-content-lock.json)

- R5 的 13 号旧档通过新的 Continue 授权，实际保留原版预览并进入 139 号避难所。托管 `build-mixed --save-infrastructure` 实测在 0、13 两世界写入同一 Profile 标签，保留各自的整数状态 101、102。缺包 Profile 对两个世界均显示依赖并拒绝继续，D/S 四个文件的哈希均保持。冷启动恢复原 Profile 后两份状态均在游戏内读回。修订版显示完整预览，缺包时仍可原样备份 13 号。[旧档实机](../build/Verification/SaveInfrastructure/isolated-r5-continue-token/REPORT.md) · [组合实机](../build/Verification/SDK-Engineering/world-profile-state-isolated-a/REPORT.md)

- 0.2.24 消耗品效果事件通过玩家和队友的四条原版分支 Cooked 回归、作者蓝图原生编译及干净环境融合。队友绷带回调和玩家原版拒绝分支已实测。玩家绷带与食物的成功路径 PENDING。[作者样例和回执](../build/Verification/SDK-Engineering/runtime-consumable-author-0.2.24/REPORT.md)
- 空白 0 号槽按原版流程创建并跳过序章。进入 139 号避难所后的第一份动态存档已带 v2 Profile，包 ID、版本、容器哈希和内容锁均与激活回执相同。完整序章和同 ID 包升级提示仍 PENDING。[首次写盘实机](../build/Verification/SDK-Engineering/world-profile-new-world-isolated-v2/REPORT.md)
- 0.2.26 公开预览增加 `weapon.trace`，按作者拥有的武器 ID 接管扣弹后的原版常规射线。探针通过 UE4.27.2 原生编译和 Cook，干净解包环境构建出 34 成员单一融合 Pak。平台与管理器 678 项测试及 73 个子测试通过。[武器接管报告](../build/Verification/SDK-Engineering/runtime-weapon-trace-author-0.2.26/REPORT.md)
- 0.2.28 增加原版随机物品池、装备分类及等级筛选。金装筛选使用第三档奖池内 93 个匹配条目，物品发放沿原版领取事务。干净解包环境构建及 72 项自动测试通过。候选已载入兽道，奖励到账和重复结算仍 PENDING。[奖励报告](../build/Verification/SDK-Engineering/daily-native-reward-audit/REPORT.md)
- 0.2.29 增加 `world-state.loaded`。作者探针在冷启动隔离版载入既有 0 号世界后自动读到保存的 101，回调仅记录一次。多字段回填顺序通过 Cooked 回归，原版加点后的事件次数仍 PENDING。[回调实测](../build/Verification/SDK-Engineering/runtime-world-loaded-author-0.2.29/REPORT.md)

- 0.2.17 相机射线作者样例经公开 SDK 构建成 116 成员的单一 Pak。妖怪兽道实测 7 次向 4 个尸变体实例提交原版点伤害，引擎均返回 425。同轮原生存档首次写入完成的 First patrol（6001），信用点增加 20。用户确认队友同时开火，逐只击杀归属和任务 0→1 中间态尚待在单人用例取证。[命中日志及双档对照](../build/Verification/SDK-Engineering/public-damage-camera-isolated/l4-hit-and-quest-readback.json)
- 第一轮射线未选中队友。随后使用原版 `trace_check_other_player` 同一查询通道的独立作者样例，四次 F10 均命中同一犬走椛实例。该隔离档中原版护甲 255.07→0，生命 993.82→1，友伤及护甲落盘为 GAME_PASS。测得的是四次命中后的净变化，单发护甲公式未单独取证。[命中日志与血甲档案对照](../build/Verification/SDK-Engineering/public-damage-companion-isolated/l4-companion-vitals.json)
- 单人闭环 GAME_PASS。独立兽道副本关闭队友，重试成功后仅记录到玩家组件挂载。用户确认委托计数期间只用了 F9。First patrol 原版进度读回 0/2→1/2→完成，ID 6001 仅写入完成列表一次，信用点增加 20。首次载图退出留存为历史失败，未取得崩溃栈。[单人复验](../build/Verification/SDK-Engineering/public-damage-solo-isolated/REPORT.md)

## 2026-12-02 干净作者环境及四类混合

- 0.2.10 独立解包的公开 CLI 使用两个新作者包，从原版与固定工具自动编译角色、枪及配件、独立天赋与日常。中央内容锁逆序一致。L2 Cooked PASS，源蓝图原生编译 NOT RUN。L3 自动融合 110 个成员、依赖阻断、隔离安装复验及回滚后重装 PASS，隔离存档哈希保持。
- L4 部分通过。空档真实进避难所和训练区，隔离静态档已写入新增角色 6，冷启动继续训练区。原版角色枚举 0–5 保留。装备预览六个映射属性缺失记 FAIL。标题服装和背包日志暴露原版选择键遗漏。数组 Ensure 在已有隔离包也出现，记录问题但仍正常退出。[阶段报告](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.10/REPORT.md)
- 已在通用编译链加入按当前档解锁状态重排出征卡片，复用原版 UMG 横向列表与卡片 ID。已补装备预览映射声明，保留原版分派，并明确 AI 自定义第三槽仍为 PENDING。自动排版、运行修正和其余交互进入后续候选验收。
- 0.2.11 隔离实测确认原版和新增角色能同时入队，两个未解锁空位排在末尾，新增领队写入独立枚举。新增卡片名称、等级与数值错误。部件研发页显示 3 点的自定义项目，点击触发访问异常。此候选未通过完整 L4。[0.2.11 实机记录](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.11/REPORT.md)
- 0.2.11 F8 诊断候选在独立档实测原版刷新、First patrol 接取与自动结算。原生存档显示任务 6001 已完成，信用点增加 20。随后给犬走椛学习 Field endurance，实机等级 1、点数 7→6，重复点击不再扣点。精确击杀计数与单独的经验奖励仍待核对。[F8 诊断实机记录](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.11-f8/REPORT.md)
- 0.2.12 装备研发阶段性 GAME_PASS。原版与第三方武器及其配件共用两级下拉和原版确认流程。Field magazine 研发后科研点 1,000→997，重复点击余额不变，原生档读回配件编号 108。与 0.2.11 的融合包逐成员对比只有研发页资产发生变化，内容锁逐字节一致。[0.2.12 研发验收和对照图](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.12/REPORT.md)
- 用户确认 0.2.13 隔离版部件研发已验收，并指出部件下拉仍缺少历史逐项颜色。0.2.14 接入 `goal-research-managed-rows` 的行控件。实测研发轻型手枪镭射前浅灰排在深灰之前，扣除 500 科研点后镭射变黄并移到末尾，原生档包含配件编号 20 和 108。用户指出非想轮铳缺少天子解锁过滤。[0.2.14 研发下拉验收](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.14/REPORT.md)
- 0.2.15 复用原版研发页的天子解锁条件。隔离实测未解锁时隐藏非想轮铳，原版和第三方其他选项均可用，下拉仍按状态着色并将已研发项排到末尾。天子已解锁存档的显示分支待实机验收。[0.2.15 隔离验收](../build/Verification/SDK-Engineering/mixed-author-isolated-0.2.15/REPORT.md)
- 0.2.17 的 `build-mixed` 将带作者资源的 `--pak` 包与纯声明包融合，记录资源归属与成员哈希。玩家和队友的权威端组件挂载与退场 GAME_PASS，两个隔离实例的原生 BeginPlay/EndPlay 分别成对。公开最终点伤害节点已通过 UE4.27 原生编译及 Cook，实际伤害与击杀归属仍待实机。[公开运行时 v1](SDK-Runtime-v1.md) · [0.2.17 隔离验收](../build/Verification/SDK-Engineering/mixed-runtime-isolated-0.2.17/REPORT.md)
- 《新故乡》的原版对照与白板 DPS 暂定值有单独证据。流畅度、匹配靶实测及完整 SDK 自定义接口仍为 PENDING。[参考基线](../build/Verification/SDK-Engineering/mixed-quest-talent-stock-v1/REFERENCE-BASELINE.md)

## 2026-12-01 首组最终方案复核

第一组 L5 验收题已定为 [《绝地潜兵2，但是新故乡》](SDK-L5-New-Home.md)。以下分开记录现有能力与整题阻塞，阶段性证据沿用其原验收范围。

| 能力 | 当前证据 | 对最终方案的缺口 |
| --- | --- | --- |
| 标准角色 | v6 角色阶段性 USER PASS。双专精、原版动作模板、闪现有公开接口及部分运行证据。 | `skillModule` 仍仅支持闪现。承伤前拦截、持续爬行与输入替换、治疗周期、投放事件、充能组和专精扩展仍缺。 |
| 装备 | 公开装备数据构建和 v3 固定宿主融合有 Cooked 证据。当前源码和 [新作者 ID 回归](../tests/r72_main_regression/test_public_equipment_runtime_registry.py) 已覆盖新 ID 与跨包配件依赖的运行时注册入口。 | 任意公开作者包的完整构建仍受固定宿主及输入包限制。装备 0.2.7 预览缺运行时构建模块。行为、数值和自带素材接口未覆盖四把枪。 |
| 天赋 | 现有树扩展及「野外训练」独立树均有阶段性 USER PASS。 | 组合解锁条件已可用；绷带、精力耗尽及精英击杀的可组合公开效果缺失。第二作者复用仍待验收。 |
| 日常任务 | `kill-hostiles` 经济奖励模板有 Cooked 与部分实机证据。 | 升旗地点、区域与阶段、音乐与敌群、清场、物品池及进行中状态恢复均缺。 |
| 独立存档基建 | r2 有基本实机认可，r4 的 0/13 原生档预览读回与隔离候选存在。[存档候选说明](../mods/save_infrastructure/README.md) | PENDING。继续验收最终 UI、继续与新建、回收、原版继承、正常保存与双档写回。组合实机覆盖跨世界切换及退出重启，核对不同 Mod Profile 下的自定义状态和缺包提示。 |
| 完整公开 SDK 和融合 | 管理器已验证真实包的依赖阻断、托管隔离挂载及回滚。 | 纯声明容器尚未接入角色，未验证可分发 SDK 的四类统一构建、原始素材全流程、权限隔离、双作者和额外包自动融合。 |

本次确认 Steam 存在参考安装 BuildID 26568081。未采集参考版机制实测或测定两把基准枪的 DPS。主 Goal 保持 OPEN。

## 2026-11-29 阶段验收与下一批

- 角色 v6：用户确认上一轮基本验收通过。F6 回血与起身、F7 诊断文件、角色 6 的本次忍痛阈值路径记为阶段性 USER PASS。[实机诊断复核](../build/Verification/SDK-Engineering/character-probe-v6-runtime-review/REPORT.md)
- 日常任务：v3 主世界静态档的当前任务包含 6001、6002、6003，v4 装载时复制了该档的原字节，v4 最终档三项已转入完成列表。v5、v6 保留三项完成 ID，v6 用户运行后的主世界档哈希也已改变。v3→v4 信用点 +350、子弹原料 +23，与三项声明的合计相同。科研点净增 +19，声明合计 +17；缺少独立发奖快照，经验也未单独归因。接取、完成落盘和完成记录跨批保存有实机证据，进行中进度的冷重载、逐项奖励及防重发保持 PENDING。原始档在 `character-blink-isolated-v3` 至 `v6` 各自的 `user/Saved/SaveGames/GG_save_S_0.sav`。
- 下一批被动天赋：现用 v6 的技能树界面与天赋表沿用 v11 的相同成员。核对了角色 6、7 的存档字段、读写路由及升级点数引用。v6 与备用 v11 的隔离安装校验均通过。学习、实际效果及冷重载为用户实机 PENDING。[实机用例](SDK-Talent-Runtime-Verification.md)

## 2026-11-30 现有技能树扩展签收与独立树注册

用户确认在现有技能树上加技能的验收通过，此项记为 USER PASS。独立技能树另作验收项，已增加公开声明、稳定树槽、独立分类和“侦察训练”示例。注册、Cooked 写回与读回 PASS；游戏界面和学习运行时 PENDING。[接口与验证边界](SDK-Talent-Trees.md)

独立树验收要求第三方作者仅用公开 SDK 制作另一棵树并融合到原版机制。已精确恢复玩家和队友两条加点分派，侦察训练可在原型中沿用扣点、按角色写等级和提交存档。6 个测试 Pak 成员通过读回，76 项针对性回归通过。公开构建、界面、实际效果、重载以及用户实机仍为 PENDING。[第三方作者验收与原型回执](SDK-Talent-Trees.md)

「野外训练」已从三份声明 `.g2mod` 走公开 `build-talents`，生成 106 成员单融合 Pak。原版技能页中的独立区与玩家、队友的扣点入口共用成就、地图、剧情和任务查询。保留 98 个宿主成员，原版及旧测试天赋 ID 保留。Cooked 和 v3/v6 安装复验 PASS，实机 PENDING。v3 为条件不全档，v6 为满足条件档。[实机用例](../build/Verification/SDK-Engineering/talent-progression-fusion-v1/TEST-CASES.md)

实机 v1 记 FAIL。用户报告切图前后两个技能均无法学习。游戏日志确认人间之里使用 `MP_036_HV_main`，用户返回时剧情 13、委托 6001 和成就 22 也都已满足。原型把共用布尔查询的结果写到本地变量帧，却从函数输出槽读取。v2 使用原版布尔函数的输出槽，同时补齐分类提示框并消除查询普通原版技能时的缺失分支警告。修复待用户实测。

v2 和可选顶部入口均已融合及隔离校验，分别保留独立启动与回滚。入口版只改动技能页资产两个成员。可用 SDK 参数 `--entry-shortcut` 生成。L4 PENDING。[实机复测说明](../build/Verification/SDK-Engineering/talent-progression-fusion-v2-final/REPORT.md)

用户确认本轮验收通过，记为「野外训练」独立树阶段性 USER PASS。独立作者、全面跨 Mod 和未单独点名的游戏路线仍按各自证据验收。

枪械及配件新增公开 `build-equipment`。两作者三把武器、两件配件使用公开声明包从独立 SDK 重建，13 资产读回、26 个 Pak 成员核验及逆序内容锁均通过。作者构建和管理器配置预检拒绝缺必要前置、版本不符或重复启用 ID；跨包配件另外要求显式 `required`。产物为独立 Cooked 数据，原版装备运行时及托管挂载尚待接通。[报告](../build/Verification/SDK-Engineering/equipment-public-build-v2/REPORT.md)

## 接续基线

- 起始 Git 工作树没有首个提交，索引为空。首个提交 `db1959891e5bb0cbe429954465ed9bf7d0564ca4` 纳入 43 个已审核文件，覆盖 Python SDK、框架、管理器、Schema、工程目标和公开文档。现有脚本、测试、示例及 UE 源工程分阶段审计。
- 当前隔离挂载候选是 `G2_R72_GoalPTRDWristMotion_P.pak`，SHA-256 `b19fe7c244b36b469d3471f8d8076617e0fe8b4bf960111d440fcc46a1010968`，141 个成员检查通过。273 项主回归、配件和研发、SDK 文档的离线测试通过。该包的首人称握持和战斗图挂载有真实运行证据。持续开镜及腕部连续性仍待确认。[测试及 Pak 报告](../build/Verification/UE427/20261124-174242-920941/report.json) · [R72 分项验收](R72-Goal-Acceptance.md)
- 隔离游戏底包 `G2_depart-WindowsNoEditor.pak` 已现场核对 SHA-256 `fb307bb742a560766141675392f29eb8a497395f233921f74dc43f7efec217fd`。工具基线包括 repak 0.2.3 `fcd538e5994b9bb833622d425ae346f4e0692f02d4b0025114a559f9b6286022` 和 UAssetGUI 1.1.0 `b7d75c0893f1a60e565853ae638bc21f2416cd12c2d9d854e297abb87ceb3263`。这些是研发基线校验值。

- 提交 `fba76e0` 纳入已审计脚本、测试、示例和测试 Mod 声明。`3ddf39b` 保存 UE 工程的第一方 C++、Target、uproject 和配置。第三方插件、编译物、素材和日志保留在现存位置，发布前按许可单独审计。安装 UE 的 Build.version 给出 4.27.2，Changelist 18319896。
- 嵌套 UE4 MCP Bridge 仍在原工作树。M0 对基线 `52325fb1` 的 17 个已跟踪修改保存二进制兼容补丁，反向 `git apply --check` 通过，并按原字节备份两份新增源码。此检查点保留 R72 的 FBX 动画导入工作。[检查点及 SHA-256](../build/Verification/SDK-Engineering/m0-bridge-source-checkpoint/checkpoint.json)
- L5 权限预检已用两个 Windows AppContainer 实测作者目录可写、SDK 只读、对端和研发文件不可读，两侧均成功使用公开 CLI 打包。UE4.27.2 工具、桥接和模型会话还需在隔离权限下验收。 [权限预检](../build/Verification/SDK-Engineering/l5-author-isolation-0.2.69/REPORT.md)

## 能力矩阵

| 范围 | 现有实现和证据级别 | 当前状态及未验收项 |
| --- | --- | --- |
| 工程基线、正常工具发现、公开入口 | OFFLINE。作者 CLI 本地预览 ZIP 可重复生成，独立解压实测环境检查、创建、验证及封装。[回执](../build/Verification/SDK-Engineering/author-preview-verification-v1/verification.json) | PENDING。正式发布、完整资产 build/test 及兼容策略 |
| 全局身份、稳定 ID、中央融合 | OFFLINE。中央注册表接入原有依赖解析和通用 ContentID 锁。通过乱序、单 Mod 多件、跨所有者同名、停用墓碑、恢复和无效归属拒绝测试。[公开 API](SDK-Content-Registry.md) | PENDING。部分装备版本路由已接入，其他类型、作者载荷自动融合及完整实机扩容仍待验证 |
| 角色 | COOKED。两个作者角色映射至新增枚举 6、7 和模型行 19–24。八槽选择器、默认可选列表及两角色各三套服装的身体和首组头发路由已读回。[数据](../build/Verification/SDK-Engineering/character-stock/checked-data-readback/report.json) · [候选](../build/Verification/SDK-Engineering/character-stock/character-mesh-candidate-v1/receipt.json) | PENDING。真实角色选择、头像、能力和动作路由、新美术构建、身份保存加载 |
| 枪械与配件 | COOKED。两套原版选枪列表六行扩至九行，玩家挂点分派增加 15 个分支，双作者两个配件追加到同一武器同槽的选择组。拒绝跨原版枪型误继承。[挂点](../build/Verification/SDK-Engineering/weapon-rig-from-base/report.json) · [配件](../build/Verification/SDK-Engineering/attachment-stock/checked-data-readback/report.json) | PENDING。需实机验证列表可选、装备、HUD、行为、研发、模型、配件和持久化 |
| 天赋 | COOKED。被动天赋适配器追加两个作者的表行，保留 123 个原版数据行，读回验证增益和前置引用，拒绝缺失前置、成环及未知增益。[输出](../build/Verification/SDK-Engineering/talent-stock/merged-readback-b/report.json) | PENDING。角色成长、天赋 UI 扩容、学习扣点、被动及事件效果、保存与重载 |
| 日常任务 | COOKED / GAME（部分）。公开 kill-hostiles 声明包、稳定 ID、三表及独立击杀分支已接通。两个独立作者示例包构建三项任务，Cooked 二次读回及融合校验通过。用户确认可接取，隔离档保留三项接取、完成及跨批保存的证据。 | 仍需逐项验证正常刷新、进行中冷重载、精确发奖和防重发。组合目标、其他模板及启停迁移尚未交付。[公开接口](SDK-Daily-Quests.md) · [构建回执](../build/Verification/SDK-Engineering/daily-quest-loop-v1/fusion/receipt.json) |
| 多存档 | OFFLINE / COOKED。已有文件事务、槽与 Profile 模型。从原版玩家蓝图精确解析动态、静态档读写及命名，备份与成就分支仅有近似分析。[15 个函数的报告](../build/Verification/SDK-Engineering/save-stock/boundaries.json) | PENDING。正常保存的成对提交、显式恢复、跨世界切换、跨地图及退出重启后的世界隔离，以及不同 Mod Profile 下自定义状态和缺包提示的组合实机。 |
| 玩家管理器 | OFFLINE 与部分 COOKED。新 `.g2mod` 读取器校验了真实 R72 Pak，`compile-registry` 从两个独立容器编译三个声明并保留物理包来源和冻结锁。[实际包](../build/Verification/SDK-Engineering/container-stock/report.json) · [CLI](../build/Verification/SDK-Engineering/package-content-bridge/manager-cli-tests.log) | PENDING。安全资产合并、运行时适配器联通、自动部署与真实游戏事务 |
| 独立分发、双作者黑箱与自动融合 | 现有历史产物用于回归 | PENDING。须两组全新独立 DeepSeek 会话、合法素材、真实权限边界及逐项实际游玩 |

派工与审核见 [DELEGATION_LOG.md](../DELEGATION_LOG.md)。所有最终交付仍按主 Goal 的 L1–L5 和用户最终验收关闭。

## M0 全量基线与 M1 逻辑回归

| 检查 | 结果 | 范围与证据 |
| --- | --- | --- |
| M0 全量逻辑基线 | FAIL | 1243 通过，14 失败，3 跳过，169 个子测试通过。原始日志见 [pytest.log](../build/Verification/UE427/20261124-214644-961375/pytest.log) |
| M1 内容锁 L1 | PASS | `sdk/content_lock.py` 与独立测试的候选 SHA-256 已核对，审查覆盖类型、归属、编号互斥和墓碑 |
| M1 内容锁 L2 逻辑 | PASS | `python -B -m pytest -q -p no:cacheprovider tests/platform`，310 项及 73 个子测试通过。[日志](../build/Verification/CMDC-R72/tasks/SDK-M1-CONTENT-LOCK/work-platform-review.txt) |
| M1 中央注册表 L2 逻辑 | PASS | `python -B -m pytest -q -p no:cacheprovider tests/platform tests/manager`，410 项及 73 个子测试通过。[日志](../build/Verification/CMDC-R72/tasks/SDK-M1-CENTRAL-REGISTRY/work-registry-integration.txt) |
| M1 武器适配 L2 逻辑 | PASS | `python -B -m pytest -q -p no:cacheprovider tests/platform tests/r7_weapon_framework`，432 项及 73 个子测试通过。[日志](../build/Verification/CMDC-R72/tasks/SDK-M1-WEAPON-DATA-ADAPTER/work-data-integration.txt) |
| M1 武器表 Cooked 写回 | PASS | 从固定隔离底包读取枚举和四个表，生成两作者三条新增武器注册，旧成员和旧行逐项保留。停用和恢复沿用原绑定。五资产写回、二次读取及哈希校验通过。[底包](../build/Verification/SDK-Engineering/weapon-data-from-base/stock-manifest.json) · [输出](../build/Verification/SDK-Engineering/weapon-data-from-base/merged-readback/report.json) |
| M1 数字映射 Cooked 写回 | PASS | 四个原版选择器资产的六个函数，各追加三条数值映射。逐项验证旧分支和默认分支，重新校验 Kismet 地址，拒绝旧键冲突及越界。验证仅限数值映射，与真实显示列表分开验收。[输出](../build/Verification/SDK-Engineering/weapon-routes-from-base/merged-readback/report.json) |
| M1 选枪列表扩容 Cooked 写回 | PASS | 两个原版选择器各从六行扩至九行。验证三个新增 Widget 槽、文本 Getter、点击目标表行、Kismet 跳转及 EDL 创建顺序。旧默认克隆在两份 R72 原输入上树结构完全相同。[输出](../build/Verification/SDK-Engineering/weapon-routes-from-base/expanded-picker-readback/report.json) |
| M1 中央编译及数据组 Pak L3 | PASS | 单次编译同时连接三个声明与九个原版覆盖资产，验证 18 个 Pak 成员的提取哈希。停用、恢复及输入乱序回归通过。该包标明不可部署，保留所有运行时缺口。[L3 报告](../build/Verification/SDK-Engineering/weapon-batch-integration-v1/report.json) |
| M1 原生编译、可玩融合候选、实机、黑箱 | NOT RUN / PENDING | 完整候选仍需装备提交、武器表现、战斗、研发、存档等真实路由。九资产数据组候选未安装或启动，后续采用独立的十三资产组合候选 |

全量基线在引入内容锁前启动。4 项失败引用旧隔离路径缺失的 `G2Mods_P.pak`，其中 3 项在复制测试输入时失败，1 项在检查路径时失败。R71 配件研发控件找不到未占用的可达 donor（9 项），历史素材清单缺 `expected_sha256`（1 项）。保留失败、历史 Pak 与回滚归档。新游戏版本适配器纳入控件容量和隔离包启停回归，启动前先验证 Pak 清单。

## 枪械配件合编及原生存档字节回归

| 检查 | 结果 | 实际范围 |
| --- | --- | --- |
| 枪械配件合编 L1/L2 | PASS | 两个作者、三个武器声明、两个配件声明，原版玩家及队友挂点分派均纳入 Cooked 检查。13 个资产完成写回与二次解析。[日志](../build/Verification/SDK-Engineering/equipment-combined-batch-v1.log) |
| 枪械配件合编 L3 | PASS | 26 个 Pak 成员逐件核对提取哈希。融合 Pak SHA-256 为 `3527d5945e823a2d6dac35eca56379c3f69c34f63717bdf875a7e0278d201f93`。[成员清单](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/report.json) |
| 原生存档字节封装 L2 | PASS | 四份隔离 GVAS 样本成对保存并逐字节读回。12 个人工档；自动档仅保留序号 3–12 是旧策略的历史证据，已由 2026-11-29 平行世界设计取代，不作为现行验收标准。截断、损坏、错误标识或只提供一份队友档均被拒绝。[报告](../build/Verification/SDK-Engineering/native-save-pair/report.json) |
| 通用 Cooked 批次写回 L3 | PASS | 内部写回器复现 13 个资产，检查序列化后导出和依赖，26 个成员与已有真实挂载候选哈希相同。拒绝四种 Windows 非法路径，Pak SHA-256 保持不变。[可复现性报告](../build/Verification/SDK-Engineering/equipment-emitter-readback-v1/receipt.json) |
| Python 回归 L2 | PASS | 539 项通过，1 项跳过及 73 个子测试通过。[日志](../build/Verification/SDK-Engineering/equipment-sdk-regression.log) |
| UE 原生编译 | NOT RUN | 本批完成 Cooked 写回验证。 |
| 游戏启动与 Pak 挂载 L4 | PASS | 独立副本完成候选 Pak 挂载和主菜单地图加载。旧 R72 候选、底包及检查范围内的 20 个存档未变化。[启动复核](../build/Verification/SDK-Engineering/equipment-isolated-v1/game-startup-review.json) |
| 游戏内装备、战斗、研发、持久化 | PENDING | 下一批运行需实际进入可装备界面，验证两种枪型、跨作者配件、HUD、重载动作、射击和存档。原生游戏多档位与 Mod 配置切换另行实测。 |

### 本批隔离候选

- [安装](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/Install-Isolated.cmd) · [启动](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/Launch-Isolated.cmd) · [校验](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/Verify-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/Rollback-Isolated.cmd)
- [Pak 成员与哈希](../build/Verification/SDK-Engineering/equipment-combined-batch-v1/report.json) · [隔离文件清单](../build/Verification/SDK-Engineering/equipment-isolated-v1/staging-receipt.json) · [回滚测试](../build/Verification/SDK-Engineering/equipment-isolated-v1/rollback-test.log) · [重新安装测试](../build/Verification/SDK-Engineering/equipment-isolated-v1/reinstall-test.log)
- 游戏使用独立运行目录、独立 UserDir 和底包副本。隐藏启动只取运行日志，本次未采集画面。第一次自动解析使用的挂载文本与该游戏的 UE 日志不一致，导致挂载判定假阴性。复核直接匹配同一份日志中的引擎挂载回调和地图完成事件，未再次启动游戏。

### 日常任务调用及作者资产归属

- 原版玩家、任务主控、任务 Actor 和选择界面共四个资产已追踪。刷新流程调用日常任务抽取及缓存。接受流程更新当前索引、写回任务和地图关联。原版输入任务推进路由调用进度保存及完成函数。完成函数、部分类型抽取与物品奖励的字节码地址只能近似解析，具体奖励行为继续保持 PENDING。[静态报告](../build/Verification/SDK-Engineering/daily-quest-stock/native-trace-v2.json) · [验证日志](../build/Verification/SDK-Engineering/daily-quest-stock/native-trace-review.log)
- 管理器内部的作者资产索引采用稳定可逆目录。两份含合成成员的 V11 Pak 已逐件提取校验，使用原版 120514 条成员索引检查重叠，并通过 12 项拒绝用例。新增合法美术的 Cooked 引用和管理器启停融合仍待集成实测。[资产归属报告](../build/Verification/SDK-Engineering/owned-author-index/report.json)

### 作者环境入口

- `python -B -m sdk.author_doctor` 已从独立导入目录核对实际原版游戏、UE4.27.2 版本与两款工具。路径均缺失时以退出码 2 报告 8 个必需项错误。首轮诊断发现旧 UAssetGUI 哈希记录误多一位，已按本机二进制重算并保留失败证据。正式 SDK 发布和黑箱作者验收保持 PENDING。[实际依赖检查](../build/Verification/SDK-Engineering/author-doctor/portable-ready.json) · [缺失路径负例](../build/Verification/SDK-Engineering/author-doctor/portable-missing.json)

- 统一作者入口 `python -B -m sdk.author_cli` 的 `doctor`、`init`、`validate` 通过 17 条独立目录命令。验证合法依赖声明、ContentID 归属、重复键、重复 ID、类型不符及已有目录保护。[入口回归](../build/Verification/SDK-Engineering/author-cli-portable/report.json) · [公开容器规范](SDK-G2mod-Container.md)
- 两份物理 `.g2mod` 经过容器检查进入装备适配器，从实际原版资产编译三个武器和两个配件的 13 个 Cooked JSON。保留真实归档身份及停用、恢复的冻结编号。两份包的自有载荷用于命名空间和完整性夹具，实际融合及可玩能力保持待验证。[编译报告](../build/Verification/SDK-Engineering/physical-equipment-package-bridge/compiler-report.json)
- 多存档的主菜单接口读取原版槽 0 并使用动态、静态文件名前缀。两个删除调用仅可近似解码，当前 GameInstance 没有已声明的槽位字段。在确定所有读、写、清理路径前保留原生多存档运行验收 PENDING。[四资产报告](../build/Verification/SDK-Engineering/save-stock/main-menu/contract.json)

### 物理包至 Cooked 候选的工程入口

```powershell
python -B scripts/sdk_build_stock_equipment_candidate.py --stock-pak <原版Pak绝对路径> --limits <容量文件> --output <新输出目录绝对路径> <首个.g2mod> <第二个.g2mod>
```

- 在真正的 v1.0.52 底包及两份物理包上完成一次固定源成员提取、声明编译、13 组二次解析和 26 个 Pak 成员提取哈希核验。错误底包在创建输出前拒绝。新输出 SHA-256 为 `ca6578d3eeaded0091592c1c386ac35e3212eef24c799a0dda31f07641453d45`，范围为 Cooked 数据候选，启用与游戏验收待后续功能批次。[回执](../build/Verification/SDK-Engineering/stock-equipment-cli-v1/receipt.json)
- 容器、作者入口及调度更新后，本批运行 457 项逻辑回归及 73 个子测试，均已通过。[测试日志](../build/Verification/SDK-Engineering/package-author-regression.log)

### 作者封装与天赋学习入口

- `author_cli package` 校验已烘焙 Pak 的归属和固定工具，生成可重复校验的 `.g2mod`。两次输出字节一致，独立导入时也复现。负例涵盖其他作者资产、错误工具及已有归档。样本含合成资产字节，验收限物理结构与注册，未运行游戏。[封装验证](../build/Verification/SDK-Engineering/author-package-proof/report.json) · [独立目录验证](../build/Verification/SDK-Engineering/author-package-proof/portable-import-report.json)
- 在三个原版天赋 Widget 和原版玩家蓝图上，精确定位当前玩家与其他角色的学习调用。原生学习与存取分支的事件参数已记录。表读取函数只能近似恢复部分地址，学习扣点、效果、UI 容量和重载保持待验收。[天赋调用和精度](../build/Verification/SDK-Engineering/talent-stock/runtime-ui/contract-v3.json)

- 首次隔离启动实际生成了原生 `GG_save_D_0.sav` 与 `GG_save_S_0.sav`。离线工具从相同的独立 UserDir 捕获两份文件，在新仓库逐字节读回，生成的原始存档没有改动。游戏内新建和切换多档仍为 PENDING。[实际游戏生成存档](../build/Verification/SDK-Engineering/equipment-isolated-v1/native-save-capture.json)

### 角色选择路由与作者包合并

- 在真实原版角色选择蓝图的两个 getter 上验证了数组及类型分派扩展。六个旧字段及分支保留，两个预声明字段接入编号 6、8。WidgetTree 布局、角色能力、存档与游戏内选择保持待验证。[原版 Kismet 验证](../build/Verification/SDK-Engineering/character-stock/selector-route-proof.json)
- 将 26 个中央生成成员与两个作者夹具各 3 个成员融合成一个 Pak。32 个成员的提取哈希与来源一致，错误作者归属在落盘前拒绝。作者成员是合成夹具，本候选未部署。[成员及归属](../build/Verification/SDK-Engineering/central-owned-fusion-v1/receipt.json)
- `author_cli init` 和 `validate` 公开 `assets.unrealRoot` 及 `assets.pakRoot`，两者使用与管理器相同的 ModID 编码。[作者路径](../build/Verification/SDK-Engineering/author-namespace/report.json)

### 物理包端到端融合

`scripts/sdk_build_owned_fusion.py` 接受原版 Pak、编号容量文件、新输出目录与物理 `.g2mod`。中央构建和作者载荷提取均使用同一批归档快照，回执保留真实内容锁与归档指纹。以两份独立物理包完成一次中央构建和最终 Pak 融合，32 个成员逐件匹配独立基线，重复 ModID 在中央构建前拒绝。本阶段每份物理包接入一个可信作者 Pak。样本使用合成作者资产，本轮未部署或启动游戏。[命令回归](../build/Verification/SDK-Engineering/g2mod-fusion-entry/verified.log) · [完整回执](../build/Verification/SDK-Engineering/g2mod-fusion-entry/candidate/receipt.json)

原版角色选择器的六个复合子控件各有单独的水平容器插槽。静态分析核对类字段、父容器、插槽 Content 反向引用和 EDL 记录。独立记录界面读回、视觉布局与角色选择行为。[原版控件报告](../build/Verification/SDK-Engineering/character-stock/widget-contract.json)

本轮角色资产融合原版派生枚举、模型映射表和角色选择 WidgetTree。选择数组从 6 扩至 8，两个新插槽及类型对应关系经原生 Cooked 二次解析复核，交付 6 个 Pak 成员。模型为已有资产验证夹具。点击、实际角色切换、选择布局及存档保持待验收。[WidgetTree 读回](../build/Verification/SDK-Engineering/character-stock/widget-extension-readback-v1/report.json) · [角色 Pak 清单](../build/Verification/SDK-Engineering/character-stock/character-structural-candidate-v1/receipt.json)

另验证物理包内单字节篡改在中央构建前按内容哈希拒绝。[篡改检查](../build/Verification/SDK-Engineering/g2mod-fusion-entry/tamper.log)

### 角色默认可选列表

`sdk_cooked_character_enrollment.py` 使用中央角色绑定追加 `Player_char_main` 和 `GG_save_S` 类默认对象的 `character_select_array`。原版四个条目的顺序与属性保持一致。拒绝越界编号、旧名称、重复名称及已改变的原版数组。L1 与 L2 逻辑通过，UE 编辑器原生编译未运行。L3 将默认列表、角色枚举、模型表和八槽选择器写入一个 V11 Pak，经 Cooked 二次解析和十个成员逐件提取验证。L4 待验证。下一批实机检查新档角色启用、点击切换、实际模型、原版角色回切和重载。已有存档的可选列表仍需身份兼容策略。[验证命令输出](../build/Verification/SDK-Engineering/character-stock/enrollment-verified.log) · [Pak 回执](../build/Verification/SDK-Engineering/character-stock/character-enrollment-candidate-v1/receipt.json)

`sdk_character_runtime_dispatch_trace.py` 精确定位 14 个原版 Cooked 函数。子控件传递选中编号，父控件用可选数组决定按钮启用，并调用玩家选择入口。玩家模型函数原有六个角色编号分支，其他编号进入返回。报告保留角色创建与保存入口的包装调用地址，玩家主事件图及实际状态切换仍待验证。登记与平台回归共 134 项及 17 个子测试通过。[只读报告](../build/Verification/SDK-Engineering/character-stock/runtime-dispatch-stock-v1.json) · [平台回归](../build/Verification/SDK-Engineering/character-stock/enrollment-platform-regression-v2.log)

### 角色模型与装备 Cooked 合包

`sdk_cooked_character_mesh_dispatch.py` 为每个新角色编号增加服装分派，沿用原版表读取和网格设置函数。每名角色的三个服装编号分别读取不同表行，非法服装编号落到第一套。L1 精确检查保留的原版指令、跳转目标及新增分支。L2 逻辑通过四个错误绑定用例，平台、管理器及 SDK 文档回归共 470 项及 73 个子测试通过。UE 原生编译未运行。[路由验证](../build/Verification/SDK-Engineering/character-stock/mesh-verified.log) · [回归](../build/Verification/SDK-Engineering/character-stock/character-sdk-regression.log)

L3 将这条路由应用于已包含装备修改的同一玩家蓝图。仅该模型函数发生变化，其余 34 个 Pak 成员保持原哈希，36 个成员全部重新提取核验。角色仍使用既有模型引用作为验证夹具。L4 待验证，头像、原版角色残留配饰、第二组头发与 Groom、战斗图出生、动作和旧档需要补齐或检查。[合包验证](../build/Verification/SDK-Engineering/character-stock/character-equipment-combined-v1.log) · [Pak 成员清单](../build/Verification/SDK-Engineering/character-stock/character-equipment-combined-v1/receipt.json)

合包已放入独立运行目录和独立 UserDir，校验、回滚和重新安装通过。启动脚本仍待本轮游戏内批量验收执行。候选 SHA-256 为 `c1c14e99f78ad2cd23424136672d92491c418d0b58a0cf44ac779c52842876f3`。[隔离清单](../build/Verification/SDK-Engineering/character-equipment-isolated-v1/staging-receipt.json) · [启动](../build/Verification/SDK-Engineering/character-stock/character-equipment-combined-v1/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-stock/character-equipment-combined-v1/Rollback-Isolated.cmd) · [回滚实测](../build/Verification/SDK-Engineering/character-stock/character-equipment-combined-v1/isolation-rollback.log)

### 作者 CLI 本地独立预览

`python -B scripts/sdk_export_author_preview.py --version 0.1.0 --output <新 ZIP>` 生成固定清单的本地预览。归档包含十个允许的源码或 Schema 文件、快速开始和逐成员大小与哈希清单。两次构建逐字节一致，解压后以隔离 Python 导入实际运行 `doctor`、`init`、`validate`、`package`。测试确认已有输出保护、版本校验、设备名、扩展名和父路径拒绝。正式分发许可、工具链的资源构建和黑箱验收保持 PENDING。[本地预览包](../build/Verification/SDK-Engineering/author-preview-verification-v1/first.zip) · [命令回执](../build/Verification/SDK-Engineering/author-preview-verification-v1/verification.json) · [清单复核](../build/Verification/SDK-Engineering/author-preview-manifest-audit.log)

### 角色选择头像增量

原版子控件的启用状态和三种高亮状态各有一条独立头像选择。四条路由均新增两个绑定并保留原版条目，验证绑定必须指向真实 `Texture2D` 导入。仅重写子控件，复用已验证的 36 个成员，生成 38 成员 Pak。样本使用已存在的纹理，新作者纹理的输入、Cook 和依赖仍待接入。UE 源编译未运行，视觉效果与操作待在隔离游戏验收。[读回](../build/Verification/SDK-Engineering/character-stock/portrait-verified.log) · [增量合包](../build/Verification/SDK-Engineering/character-stock/character-equipment-portrait-candidate-v1/receipt.json)

### 原版存档槽位输入

原版玩家在本机控制分支中将 `Slot_ID` 转为数字后缀，动态和静态存档分别使用 `GG_save_D_` 与 `GG_save_S_`。主菜单的存在检查只读取静态档。原版清理函数只能近似解析，当前证据观察到两处写死的 `"0"` 后缀及对应删除调用。补丁尚未修改这条路由，真实多档的删除与槽位选择仍待实现并验收。报告保留精确的三条原生事件包装入口，游戏内事务和菜单选择向玩家传播的过程保持 UNKNOWN。[槽位证据](../build/Verification/SDK-Engineering/save-stock/native-slot-bindings-v1.json) · [拒绝和存档保全](../build/Verification/SDK-Engineering/save-stock/native-slot-bindings-verified.log)

### 队友模型路由与完整候选

同一角色模型适配器根据 Cooked 函数所属类选择经测量的玩家或队友布局。队友原版 1,407 个节点按实际字节码重定位，保留旧逻辑并添加两名角色的六条服装分支。玩家原分派回归与队友二次读取通过。合包仅替换队友的两个二进制成员，另外 36 个哈希直接复用。[玩家回归](../build/Verification/SDK-Engineering/character-stock/dual-layout-player-regression.log) · [队友读回](../build/Verification/SDK-Engineering/character-stock/companion-mesh-verified.log) · [38 个成员](../build/Verification/SDK-Engineering/character-stock/character-companion-suite-candidate-v1/receipt.json)

隔离游戏实际挂载此 Pak，正常打开 1.0.52 主菜单，从新档跳过序章后加载 `MP_055_site_139` 并显示出征编成，第七张卡在 1920×1080 画面上被右边界裁切，新增卡显示了原版文本。用户确认原版未提供横向滚动，角色选择未通过。另将用户报告的固定衣柜布局列为需求，右侧角色纵向滚动，每名角色服装横向滚动，并覆盖新增角色及第四套服装的模型、预览、解锁、确认和重载。[主菜单](../build/Verification/SDK-Engineering/character-suite-isolated-v1/01-main-menu.jpeg) · [裁切实测](../build/Verification/SDK-Engineering/character-suite-isolated-v1/02-squad-selector-initial.jpeg) · [隔离清单](../build/Verification/SDK-Engineering/character-suite-isolated-v1/staging-receipt.json)

### 出征编成滚动与原版衣柜约束

出征编成复用 1700×640 的原版画布范围，使用原生横向 `ScrollBox` 承载已有角色卡列表。Cooked 写回、原有八项和选择字节码保持、导出依赖及两成员读回均通过。内部角色批次从同一真实登记表生成八个覆盖资产，要求扩展角色时提供滚动模板，可直接使用已含装备修改的玩家和队友资产。物理 `.g2mod` 的全类型合成和滚动实机仍待验收。[滚动读回](../build/Verification/SDK-Engineering/character-stock/character-scroll-verified.log) · [登记编译](../build/Verification/SDK-Engineering/character-stock/character-batch-registry-v2.json)

从固定底包提取 `cloth_box_main`，确认六个角色面板、每行三个独立服装控件、18 个原版点击委托。六个原版预览分派均使用 0–3 的纹理分支，确认保存接口显式传递六个独立服装字段。布局和输入结构已确认，解锁与事件图的近似部分保留符号结果。新增角色与服装的持久化仍待扩展。[衣柜源码回读](../build/Verification/SDK-Engineering/character-stock/wardrobe-stock/trace-v1.json) · [实机检查点](../build/Verification/SDK-Engineering/character-suite-isolated-v1/game-checkpoint-v1.json)

衣柜右侧包裹一层原生纵向滚动容器，六行各加入一个横向容器，保留原有标题、返回按钮和 18 个服装点击回调。原版面板由 388 个导出增至 414 个，真实资源二次解析通过。批次以增量方式生成 40 成员 Pak，复用 36 个已验证成员。L4 待验证，衣柜扩展数据和服装存档继续待办。[衣柜读回](../build/Verification/SDK-Engineering/character-stock/wardrobe-scroll-verified.log) · [融合回执](../build/Verification/SDK-Engineering/character-stock/squad-and-wardrobe-scroll-candidate-v1/receipt.json)

40 成员候选在新 UserDir 中真实挂载，通过主菜单、新档和进入避难所。启动时复用先前的隔离游戏文件，先归档旧测试 Pak，20 个受保护的存档哈希一致。自动化未抵达实体编成和衣柜终端。用户后来提供画面确认编成出现横向滚动条，衣柜滚动仍待游戏内验收。[实机日志和截图](../build/Verification/SDK-Engineering/squad-wardrobe-isolated-v1/game-checkpoint-v1.json) · [本轮启动](../build/Verification/SDK-Engineering/character-stock/squad-and-wardrobe-scroll-candidate-v1/Launch-Isolated.cmd) · [本轮回滚](../build/Verification/SDK-Engineering/character-stock/squad-and-wardrobe-scroll-candidate-v1/Rollback-Isolated.cmd)

额外服装的预览适配已验证原版角色两组第四套和一组第十二套的纹理分派，与双向滚动同时完成 Cooked 读回。本轮的 40 成员游戏候选暂未包含这些额外预览。生成实际按钮、运行时穿戴以及保存重载仍待实现。[额外预览读回](../build/Verification/SDK-Engineering/character-stock/wardrobe-scroll-preview-integration.log)

### 新角色跨界面回归

用户实机反馈列为 FAIL。编成悬停简介缺失和大头像空白，背包出现 LV.0、HP 1/1000 与默认容量，能力下拉漏掉新增身份，特性显示原版射命丸文内容，配置界面头像、姓名、等级和经验异常。原版状态与各菜单的读取链路需逐一核对，确认 SDK 注册同时建立身份、初始属性、独立背包与配置及对应显示数据。[原始截图清单](../build/Verification/SDK-Engineering/character-stock/user-character-ui-report/screenshots.json)

原版编成的大头像有四条独立路由，位于 `update_up_slot_image` 与 `update_other_up_slot_image_online`。共用原有卡片头像的导入校验及偏移调整器，扩展这四条路由，并从 489 导出的滚动候选写入、读回及验证 Pak 两成员。该证据使用两张现有测试纹理，配置界面的头像及真实新素材仍待验收。[编成头像回执](../build/Verification/SDK-Engineering/character-stock/squad-summary-portraits-proof-v1/receipt.json)

特性展示表保留原版 48 行，为每个注册角色生成固定的八行展示数据。两个稀疏编号的 Unicode 名称及说明、原版行、拒绝重复编号和写入读回已验证。特性页与编成悬停使用不同 UMG 消费者，两者都有固定六人分支。背包和能力下拉循环读取已注册角色数组，但在转换名字时仍进入固定六人选择器的默认分支。配置页的等级从玩家状态读取，与编成展示等级有独立来源。先保留这些问题的游戏内 FAIL，再扩展各自路由。[菜单 Cooked 路由](../build/Verification/SDK-Engineering/character-stock/character-runtime-ui/work-focus-routes.json) · [特性表回执](../build/Verification/SDK-Engineering/character-stock/character-trait-table-proof-v1/receipt.json)

玩家当前等级、经验及生命值的六条读写函数，以及动态存档类模板，已为两个稀疏新增身份写入各自的数据字段。原版的读取和写入分支仍存在，旧版存档文件未参与写入。Cooked 的四成员验证通过。目标角色读取、属性、背包容量、道具和配置仍有独立原版分派，实际档案生命周期、玩家与队友的属性和菜单显示待 L4。[状态边界](../build/Verification/CMDC-R72/tasks/SDK-M2-CHARACTER-STATE-BOUNDARY/attempt-2/stock-report.json) · [等级、经验及生命值写回](../build/Verification/SDK-Engineering/character-stock/character-progression-proof-v1/receipt.json)


### 2026-11-28 Work 接手剩余自动验收

用户报告 cmdc 周额度耗尽，本轮由 Codex Work 接管，并由 Codex 内部只读审查复核。当前编排器枚举/天赋契约在独立累积候选中复现 5 个失败并修正，冻结测试 19/19、三份 fixture 哈希及原工作区保全通过；原工单库及会话未伪造转换。较广回归 677 项/112 子测试、编排器 138 项通过；新 native_text/特性路由 18 项通过。原生编译 NOT RUN。

角色 UI/状态融合候选 48 成员读回与提取哈希 L3 PASS。实机真实挂载、正常新档、避难所、原版特性页通过；背包新增角色名字空白、选择后仍显示原版角色数据为 GAME FAIL。新增角色特性/大头像、编成/衣柜终端、独立状态与保存重载继续 PENDING。正常退出并回滚本批、恢复旧候选；22 份既有档哈希一致。未关闭 SDK Goal 或 USER_FINAL_PASS。

[本轮报告](../build/Verification/SDK-Engineering/work-auto-acceptance-20261127/REPORT.md) · [实机逐项及截图](../build/Verification/SDK-Engineering/character-ui-state-isolated-v2/game-checkpoint.json) · [48 成员](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v2/receipt.json)

### 2026-11-28 角色菜单手动返工

背包与能力页原有菜单名称 switch 和选中回调使用不同的数据。新适配器同时扩展名称、原版回调读取的文本映射和回调的映射索引到冻结编号，并保留六条原有分支。角色批次可传入三份菜单资产，由注册表供给名称。两个必须展开的事件图仅接受已测量的固定底版，按 Cooked switch 地址移动跳转、相对 Context 长度及包装入口，未恢复的原始蓝图节点仍为 UNKNOWN。

第一版使用文字常量作为 switch 结果，打开背包立即触发访问冲突。UE4.27 的引用参数读取会使用最近属性地址，文字常量不会把 switch 留下的编号地址替换为文本地址。改用与原版一致的已初始化 FText 局部变量后，同一隔离档复测打开背包通过。[首版崩溃](../build/Verification/SDK-Engineering/character-ui-state-isolated-v3/game-checkpoint.json)

L2 390 项测试与 73 个子测试通过。原生源蓝图编译 NOT RUN。三个 Cooked 资产写回读回通过，单一 V11 Pak 共 54 成员，其中 48 成员沿用上轮。融合 SHA-256 为 `88f6baa0d1efa56e9ac9ecb7e22a93a846fb42736b63154802bfa6183ebc2206`。[成员清单](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v4/receipt.json)

L4 从隔离档继续游戏进入避难所，背包和能力页均显示 Alpha 与 Beta，可分别选择并返回射命丸文。能力页右侧当前角色面板对原版非当前角色也保持遮罩和当前角色读数。新增角色的左侧能力点及加点入口仍缺失，背包剪影仍空白，两名角色显示相同装备，不能据以接受独立装备或存档。特性、衣柜、出征及实际扮演新增角色继续 PENDING。保护的 32 份源档哈希一致。[实机逐项、日志及截图](../build/Verification/SDK-Engineering/character-ui-state-isolated-v4/game-checkpoint.json) · [启动](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v4/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v4/Rollback-Isolated.cmd)

### 2026-11-28 背包剪影、手动加点及冷启动重载

v5 按冻结编号接入背包的当前角色和目标角色剪影，以及能力点和六项属性增量的独立字段。剪影使用两张原版测试纹理。L1 Cooked 分派、纹理导入及字段校验 PASS，原始蓝图节点和引脚 UNKNOWN。L2 通过 391 项测试和 73 个子测试，三个 Cooked 资产写回及二次读取 PASS，源蓝图原生编译 NOT RUN。L3 单一融合 Pak 的 54 个成员提取哈希通过，复用 v4 的 48 个成员。SHA-256 为 `cc7656ded665606f501b79795b9cee5b32a0897ee68975a64b8a5f7f30b725ed`。[回归](../build/Verification/SDK-Engineering/character-stock/menu-rework-evidence/attribute-regression.log) · [成员清单](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v5/receipt.json)

L4 阶段性 GAME_PASS 覆盖两名角色分别显示剪影，以及从能力页给 Alpha 加 1 点力量。Alpha 从 2 点可用、力量 0 变为 1 点可用、力量 1，Beta 为 3 点可用、力量 0。原生动态档可读出 Alpha 的两个改动字段。退出进程并从主菜单继续游戏后，两名角色的读数均与存档前一致。第一次返回主菜单时窗口裁切了右侧，完整重启后菜单可用。已正常退出、撤下 v5 并恢复上一版隔离 Pak，42 份受保护存档 SHA-256 一致。[逐项截图和日志](../build/Verification/SDK-Engineering/character-ui-state-isolated-v5/game-checkpoint.json) · [隔离启动](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v5/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v5/Rollback-Isolated.cmd) · [回滚核验](../build/Verification/SDK-Engineering/character-ui-state-isolated-v5/post-rollback-verification.json)

`LV_up_get_point_all` 的 Cooked 实现仍只给原版角色发放升级点，需扩展并用升级实机流程验证。新增角色的背包及装备独立性、战斗属性、特性、衣柜、出征和 USER_FINAL_PASS 仍为 PENDING。

### 2026-11-28 SDK 角色菜单注册与 v7 手动验证版

角色批次编译从同一 ContentID 注册表读取显示名和冻结角色编号。背包和能力列表沿用统一映射，额外修复背包当前角色顶部姓名。天赋的 `EQ_load_character_list` 和选择事件新增姓名、正向索引及反向身份分派。配置页的十个姓名分派和十个头像分派也接入注册表，头像使用该页自己校验过的 `Texture2D` 导入。两个测试作者共存；交换作者输入顺序后指纹一致；同一作者追加 `斥候 Ω` 并停用另一作者后，角色保留编号 8、列表连续，三个下拉相关资源保留正确选项文本。

| 静态排查面 | 结论 |
| --- | --- |
| 背包与能力 | 列表与选择回调 PASS，背包顶部姓名 PASS。背包排序中的六路分派读取物品等级。真实背包和配置独立状态仍为 PENDING。 |
| 天赋 | 列表的两个姓名分派、当前选项映射和回调 PASS。图标状态的十组六路分派读取天赋类别。角色学习、扣点、效果和重载 PENDING。 |
| 配置 | 原版姓名和头像固定六路的缺口已修正。等级、经验和装备状态的游戏行为 PENDING。 |
| 特性、编成与衣柜 | 特性页范围和编成悬停有各自的角色编号路由，候选继承已有特性显示和编成头像改动。衣柜仍有固定角色栏与确认分派，新增角色衣柜完整操作 PENDING。 |

L1 检查 Cooked 分派和资产引用通过，原始蓝图节点及动态目标 UNKNOWN。L2 149 项回归、五个覆盖资产 Cooked 写回和二次解析通过，源蓝图原生编译 NOT RUN。L3 58 个 Pak 成员逐个提取检查通过，其中 48 个沿用 v5。SHA-256 为 `d91f46823c60254e9583d1cf65deca558203364371d0b0ed0d2b286c61e60f90`。按用户要求将 L4 留给手动验证。候选验证的是 SDK 角色编译器生成的菜单资产，使用原版模型和纹理作为两组作者注册的夹具。公开 `.g2mod` 融合命令的角色接入与正式 SDK 黑箱创作仍为 PENDING。[构建回执](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v7/receipt.json) · [回归日志](../build/Verification/SDK-Engineering/character-stock/menu-rework-evidence/menu-regression-v7.log)

启动隔离版本后选择“继续游戏”。先在背包、能力和技能页逐个切换 Alpha、Beta 和原版角色，检查选中项、姓名、返回当前角色和页面刷新。搭配已有的力量加点存档可检查能力页选中身份。再用出征终端切换当前角色并查看背包顶部和配置页姓名与头像。天赋学习、配置变更、保存和重载可分别记录，以区分选择身份和状态读写问题。关闭游戏后可恢复上一版隔离 Pak。[隔离启动](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v7/Launch-Isolated.cmd) · [恢复上版](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v7/Restore-Previous-Isolated.cmd) · [安装核验](../build/Verification/SDK-Engineering/character-ui-state-isolated-v7/install-verification.json)

### 2026-11-28 SDK 背包容量和双专长注册

v7 实机截图中 Alpha 的 `0 / 5` 来自原版父类 `backpack_slot_state=5` 和旧背包页只读取当前角色的 `get_bag_count`。角色 `detail` 现可声明 `backpackCapacity`（整数 1–999）及 `skillSpecialties`（从 STR、DEX、VIT、AGI、INT、POW 选两个不同代码）。旧声明可以省略。角色批次按冻结编号将容量传入原版背包整形、满包判定和当前角色的容量公式，保留原版的装备、天赋和模式加成。查看另一名已声明角色时，面板显示其注册基础容量并统计其存档中非空索引。目标角色装备或天赋的容量加成仍待接入。物品阵列及槽位索引均有独立的动态存档字段和当前、目标角色读写分派。

原版 `set_skill_damage` 用 DEX+AGI 计算射命丸文的技能伤害。新增角色使用注册的两个属性进入同一条伤害结算路径，基础伤害采用 `450 + 7.5 × (属性一 + 属性二)`，再沿用原版倍率和暴击处理。专有技能的持续时间、范围和非伤害效果保持 PENDING。v8 夹具指定 Alpha 12 格及 DEX/AGI，Beta 17 格及 STR/INT。编号有空洞的另一份离线注册用例声明 21 格及 VIT/POW。实机需检查两名角色的背包容量、当前角色装备加成、上限判定、切换及冷重载，再使用同一技能分别提高两项专长和一项对照属性，比对伤害。[回归日志](../build/Verification/SDK-Engineering/character-stock/menu-rework-evidence/runtime-regression-v8.log)

用户在 v7 发现两名测试角色都没有头发。表行中 Alpha、Beta 的主发片来自各自原版模型，旧新增角色分支只设置网格。原版按服装设置主发片相对位置、旋转和缩放，另有角色会关闭该发片组件的可见性。SDK 现根据 `meshVariants[].hair1Transform` 生成主发片变换，字段为 `translation`、`rotation`（Pitch、Yaw、Roll）和 `scale`，各由三个数组元素组成。指定 `hair1` 时可省略变换以使用单位变换。玩家和队友都会应用注册值、重置组件临时物理状态并恢复可见性，未登记主发片的服装会隐藏该组件。测试夹具沿用原版六套服装对应的相对变换。副发片、Groom 绑定、材质和动画继续单独验收。

v9 同时交付容量、双专长和主发片。L1 回读六行，身体和主发片路径与原版一致，玩家和队友各六条变换与可见性分支通过。L2 共 157 项回归、五个覆盖资产的 Cooked 写回与二次读取通过，UE 源蓝图原生编译 NOT RUN。L3 单一融合 Pak 的 58 个成员逐个提取校验通过，其中 48 个沿用 v7，SHA-256 为 `28fe3e499319d99260c9fbd725a4e1f46b2a43660e13175ada03b31bf3f65a52`。按用户要求，L4 保持 PENDING。先读隔离档分别核对 Alpha/Beta 的 12/17 格，再在出征终端分别设为玩家和队友观察头发，建议从使用 Groom 的原版角色切回两名夹具再看一次。退出游戏后可恢复 v7。[回归日志](../build/Verification/SDK-Engineering/character-stock/menu-rework-evidence/runtime-regression-v9.log) · [融合清单](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v9/receipt.json) · [隔离启动](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v9/Launch-Isolated.cmd) · [恢复 v7](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v9/Restore-Previous-Isolated.cmd)

### 2026-11-28 能力页专长高亮

用户在 v9 实机看到 Alpha 已注册的 DEX/AGI 都没有黄色高亮。伤害计算已读取 `skillSpecialties`，能力页的 `UI_set_gain_state_color` 原先进入只列出六个原版角色的事件图。SDK 现把同一份注册值传给能力页，按所选角色的冻结编号调用两次原版黄色样式函数。页面首次打开与角色切换沿用原版清色流程，保留原版角色和未声明专长的分派。v10 仅替换能力页的两个 Pak 成员，Cooked 写回、二次读取和 58 个融合成员哈希核验通过。源蓝图原生编译 NOT RUN，L4 等待用户验证。请在能力页从射命丸文切换到 Alpha、Beta 再切回，预期 Alpha 仅 DEX/AGI 为黄色，Beta 仅 STR/INT 为黄色。[回归日志](../build/Verification/SDK-Engineering/character-stock/menu-rework-evidence/ability-highlight-regression-v10.log) · [融合清单](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v10/receipt.json) · [隔离启动](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v10/Launch-Isolated.cmd) · [恢复 v9](../build/Verification/SDK-Engineering/character-stock/character-ui-state-candidate-v10/Restore-Previous-Isolated.cmd)

用户确认 v10 能力页高亮验收通过。本次签收覆盖该界面项，整体验收仍开放。

### 2026-11-28 技能树扩展与主菜单存档位

技能树原版只枚举 120 个技能图标。SDK 将被动天赋的冻结 ID、类别、楼层、满级和前置条件编译到原版表和原版图标。受影响的类别行可横向滚动，楼层刷新保持原版的下一层前瞻。玩家与查看目标的技能点、已学等级、类别及层数累计使用各自的动态存档字段。升级时新增角色进入原版保存事务前的发点路径，复用原版技能点及属性点增量。原生当前/目标学习路径固定扣 1 点，因此当前运行时构建只接收 1 点费用；图标沿用原版素材，事件天赋和自定义图标仍在待办。学习、前置、实际效果、退出重载继续按 L4 验收。

v11 以两份被动声明生成 ID 124/125，第二项依赖第一项。四个 Cooked 资产写回与二次读回通过，60 个 Pak 成员逐个提取校验，52 个复用 v10。SHA-256 为 `0cb189216b8aca3e0b3d963dd0bed5bd9e8e33bab801661e8531ca577e185e88`。539 项测试和 73 个子测试通过。源蓝图原生编译 NOT RUN，游戏内仍为 PENDING。测试档中 Alpha/Beta 初始各 2 技能点。技能页战斗类第一层的用例是先尝试学习第二项、学习第一项、再学习第二项，并检查点数和重新载入后的等级。[融合清单](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/receipt.json) · [隔离启动](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/Launch-Isolated.cmd) · [恢复 v10](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/Restore-Previous-Isolated.cmd) · [回归](../build/Verification/SDK-Engineering/talent-stock/tree-and-save-regression-v11.log)

主菜单交互已明确。由一张槽位表替换原版“继续游戏”和“开始新游戏”。完整档可继续、备份或移入系统回收站，空档只提供开始新游戏，底部始终有一个可用空档。SDK 槽位模型和文件操作已实现，十个以上手动槽、异常半档、备份不覆盖及 Windows 回收失败分支通过离线测试。备份和回收独立，回收测试使用替代适配器；没有回收真实文件。已追踪原版设置与教程跳过通过 `GG_save_S_NGBU_<槽号>` 传递，成就与收藏沿用共享的 `GG_save_S_ACHI`。原版标题页仍固定使用槽 0，Gameplay 初始化也会写 0。次级菜单、选中槽跨地图传递、与 Windows 回收桥接、双档提交及原版继承实机验证仍需接入。运行时验收以正常保存、跨世界切换、退出重启、显式恢复，以及不同 Mod Profile 下自定义状态和缺包提示为准。[槽位实现](../sdk/native_save_menu.py) · [原版读写边界](../build/Verification/SDK-Engineering/save-stock/native-slot-bindings-v1.json)

其他待验收项仍包括日常任务刷新至领奖的运行时闭环、角色和天赋作者包的公开自动融合、正式 SDK 分发与双作者独立制作。原版素材占位图不一致和衣柜扩容保留在角色回归清单。


### 2026-11-28 日常任务公开闭环候选

本轮按用户指令由用户完成隔离实机验收，Work未启动游戏。新增公开 `kill-hostiles` 模板、经济奖励、资格、稳定ContentID/锁、纯声明sdk-declarations容器及作者build入口。两作者共三项任务（同一Mod两项）通过独立SDK解压、隔离Python打包和真实原版Cooked构建，生成6001/6002/6003。三表由194/29/29行增至197/32/32；新增玩家击杀分支可同时向多个当前已接任务发送正常输入进度，保留原4501–4503分支。

L1修改面PASS，原始节点/引脚与部分未改大函数UNKNOWN。L2平台、容器与本轮运行时回归498项及73子测试PASS，Cooked写回/二次读取PASS；源蓝图原生编译NOT RUN。L3保留v11基线合成66成员单Pak，逐件提取哈希PASS；Verify→Rollback→Install→Verify均退出0。SHA-256 `6193a733a8160572204f762ff969e00583dbbd0031aa24e6a97930bb1d54d394`。10份隔离存档复制后源/目标哈希一致，未预置完成或修改进度。

[本轮报告](../build/Verification/SDK-Engineering/daily-quest-loop-v1/REPORT.md) · [用户实机用例](../build/Verification/SDK-Engineering/daily-quest-loop-v1/TEST-CASES.md) · [启动](../build/Verification/SDK-Engineering/daily-quest-loop-v1/fusion/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/daily-quest-loop-v1/fusion/Rollback-Isolated.cmd) · [融合清单](../build/Verification/SDK-Engineering/daily-quest-loop-v1/fusion/receipt.json)。

L4刷新、接取、真实进度、自动奖励到账与冷重载均为PENDING；该模板沿原版达标自动结算，没有另加领取按钮。组合目标、其他事件、自定义图标/周期及Mod启停旧任务迁移仍待交付。独立SDK预览0.2.0的日常构建通过不代表正式分发或L5双作者黑箱通过，内部v11合包也不计四类内容公开自动融合通过。主Goal及用户最终验收保持开放。


### 2026-11-29 角色动作/队友状态与闪现候选

新增公开 actionProfile、initialState、blink skillModule，补齐已验证玩家动作及队友血甲/等级/HUD路由。A 闪现为5秒冷却、200m/s、最多100m、碰撞提前停止、临时无敌并在结束/中断清理。70成员单融合Pak已完成写回读回、精确VM校验和逐项提取哈希；保留60个日常v1成员。66项针对性测试、修正后6项闪现再测、扩大回归503项/73子测试，以及源模块原生编译/Cook和1项原生自动化分别计证。完整公开角色批次15类资产编译通过；新隔离目录校验/回滚/重装通过。初始护甲0合法，已有存档零HP不强制治疗。其余动画/AI策略等UNKNOWN，用户L4 PENDING，Work未启动游戏/PIE。报告与启动入口：build/Verification/SDK-Engineering/character-blink-v1/REPORT.md；候选SHA-256 5a97c4eca0c2a7350ffefb47b878ca3843498132f63eb8d27bb74511e4e87a0a。独立测试档复制已有剧情13完成档，原档不变。标准角色规范见docs/SDK-Standard-Character.md。


### 2026-11-29 用户实机反馈 v2

v1 开镜释放及闪现冷却/UI/动画反馈记 FAIL；v2 补瞄准Released _77、原版冷却/HUD/提示与独立存档缓存、纯蒙太奇启停及停止后恢复移动，并修正日志暴露的占位体外部属性赋值上下文。新增测试控制台 G2SDKRefreshDaily，独立Input.ini恢复Tilde。29项针对性测试、503项/73子测试扩大回归、完整15资产公开角色批次、源模块编译/Cook、四发行资产读回和70成员融合通过；64成员与v1一致。新隔离目录复制最近v1的10个存档。USER L4仍PENDING，不启动游戏/PIE、不关闭主Goal。报告：build/Verification/SDK-Engineering/character-blink-v2/REPORT.md，启动同目录fusion/Launch-Isolated.cmd，SHA256 75df22776893ee9c7e185681bbb3a3873f6660b693e3277e24859dcb5732b70c。


### 2026-11-29 标准角色全面注册 v3

用户反馈v2无法跳跃/倒地与控制台打不开记FAIL。v3完成Player28门禁/42比较组/58角色选择器及AI22门禁/26比较组/44选择器，补独立行为/UI、技能及终极/AI缓存、D/S衣柜、静态技能Map聚合、装备/绷带/被动缓存，并全量补齐58个剩余保存入口。最终99个Player/67个AI角色型GSS/SSS均覆盖6/7，遗漏0、1204次新增保存引用未解析0。新F8直接刷新日常，Saved Input.ini改为普通ConsoleKeys=Tilde。公开完整批次25类片段，缺依赖拒绝，选择UI合并避免覆盖；模板特性保留本地化键。80成员融合Pak及新隔离目录，SHA256 16d5e627e407960d2bc33b856b3c3728c8db25fb557861b36f0a257b8f250be6。报告与启动：build/Verification/SDK-Engineering/character-blink-v3/REPORT.md 和 fusion/Launch-Isolated.cmd。用户L4 PENDING，Work未启动游戏/PIE，不关闭Goal。


## 2026-11-29 平行世界存档策略修正（历史证据）

当时的策略是自动保存更新指定世界，保留显式备份与恢复和旧自动档。2026-12-02 主 Goal 取消多存档位自动存档及其压力用例。此前自动保存和 FIFO 的结果仅作为历史证据。

当轮离线 `SaveRepository.autosave` 已要求显式 `world_slot`，只更新已有世界，保留既有槽 ID 和 Mod 快照，恢复过程取消历史档裁剪。L1 静态 PASS，L2 离线逻辑 PASS（85 项、19 个子测试），L2 原生编译 NOT RUN，L3 融合 Pak NOT RUN。本轮证据限于离线框架。现行跨世界切换、退出重启及 Profile 组合实机仍为 PENDING。[本轮报告](../build/Verification/SDK-Engineering/world-save-policy-20261129/REPORT.md)


## 2026-11-29 对敌伤害 v4 反馈与修复

用户确认测试任务可接取（接取入口 USER_PASS；任务进度/领奖/重载仍待验收），报告测试角色仅能伤害队友。真实敌人公共基类 `set_DMG_rate_script` 只分派原版0–5，新编号绕过输出赋值，导致初始零倍率参与伤害乘法。v4增加敌方接收链的actionProfile注册，公开编译缺源拒绝；原角色/抗性/敌种加成和独立ID保留。L1精确VM、L2真实CFG/写回读回及公开26类批次、L3融合82成员/隔离校验通过；L2源原生编译NOT RUN，L4用户PENDING。详见[报告](../build/Verification/SDK-Engineering/character-blink-v4/REPORT.md)。


## 2026-11-29 跨蓝图角色闭合 v5

原版52,461个资产/地图头和v4融合41个资产头预筛，角色候选88个全部解码；覆盖仅是明确命名/类型可识别的引用，动态目标保持UNKNOWN。已修复15资产：AI技能伤害与通用数值查询、冷却特例、其它队友模板加成、脚步/近战通知、武器限制/准星、坐卧匹配、通用NPC对话、联机/成就姓名、调试特性范围、主菜单/标题衣装独立读档。公开37类片段完成，319个任务/存档函数保持，1,276处新保存引用闭合；104成员融合与新隔离校验通过。原版作弊面板AI六项下拉、固定场景/剧情展示及动态目标保留明确限制。

忍痛受击即僵直：用户症状FAIL，根因UNKNOWN。已验证基础计算正值与正常扣减阈值，并加入F7只读诊断；未以提升容量或强制无敌改变原版规则，未宣称修复。L4仍由用户执行。报告：[v5](../build/Verification/SDK-Engineering/character-blink-v5/REPORT.md)。


### 2026-11-29 v6 诊断导出与回血测试

v5用户F7显示过但日志未保留数值，仍不能精确判断忍痛异常。v6以独立诊断槽记录F7序号与最近两次状态，自动导出JSONL，并增加F6原版回血/起身入口。生命/倒地标记与忍痛事件计数一并记录；31项回归与104成员融合/隔离校验通过。真实游戏落盘/回血PENDING，忍痛未关闭。 详见build/Verification/SDK-Engineering/character-blink-v6/REPORT.md。


### 2026-11-29 v6 实机阈值复核

读取用户v6真实8条F6/F7记录。角色6忍痛余量333.25，成本333.626耗尽则僵直、330.774未耗尽则不增加僵直、残余2.476再受319.702则僵直，五次扣减均符合阈值。生命0时另行倒地，F6回至1010并起身但不回忍痛。真实F6、F7落盘、自动导出及本次角色6阈值流程计用户实机范围PASS；不扩展为整体签收。实际VIT2、VIT加成0、DEX加成2、护甲0，低配置与成本接近/超过容量解释此症状。修正v6 VIT位模式的导出解释，未改游戏数值。 报告：build/Verification/SDK-Engineering/character-probe-v6-runtime-review/REPORT.md。

### 2026-11-30 管理挂载与装备运行时 v3

L1 静态 PASS，L2 Cooked 和逻辑 PASS，源蓝图编译 NOT RUN，L3 融合及隔离安装 PASS。用真实声明包验证了缺前置、低于最低版本及重复 ID 拒绝行为。玩家、AI 与预览的冻结装备路线具有读回证据。14 号武器的开火、换弹和射程仍有缺口。L4 游戏内 PENDING，用户负责本轮验收。L5 独立作者 PENDING。[验收用例与成员清单](../build/Verification/SDK-Engineering/equipment-runtime-fusion-v3/REPORT.md)
