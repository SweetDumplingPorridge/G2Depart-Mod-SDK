# SDK 被动天赋实机验收

本批验证同一角色的天赋显示、前置、扣点、属性效果和存档重载，以及切换到另一角色时的状态隔离。用现有 v6 融合包覆盖角色修复后的实际组合。

| 天赋 | 位置 | 学习条件 | 预期效果 |
| --- | --- | --- | --- |
| SDK Battle Training（124） | 战斗类第一层，横向滚动到新增项 | 1 技能点 | 角色移动速度增益 +10% |
| SDK Reinforcement（125） | 与 124 同层 | 124 已学 1 级，另需 1 技能点 | 角色最大生命增益 +10% |

两个天赋最高 1 级。增益是原版属性计算的输入，有其他加成时最终面板不一定正好乘 1.10。

1. 从 v6 隔离入口继续，选择测试角色 A。先确认至少有两点可用技能点，记录最大生命、移动条件、技能点和两项天赋等级。当前 v6 测试档的角色 A 实际可用点为 0，可通过正常升级取得点数。
2. 先试学 **SDK Reinforcement**，应被前置条件拒绝，点数不变。
3. 依次学习两项，每次应扣 1 点并显示 1 级。重试已满级项目不得再次扣点。在装备、姿态和临时效果相同的条件下检查步行速度，再核对最大生命变化。
4. 切换到测试角色 B，检查 A 的天赋等级没有带到 B，B 的可用点也没有被 A 消耗。切回 A，核对两项等级与扣点。
5. 正常保存，退出进程后重新启动并继续。复核 A 的等级、剩余点数和效果，B 的状态仍独立。用同一界面查看一项原版天赋作为对照。

快速检查前置与扣点时，可另用 v11 天赋候选和其独立存档。该档未序列化两个 SDK 角色的技能点字段，候选类默认值各为 2。进游戏先看界面是否确实显示两点。v11 的结果只覆盖 v11，最终组合以 v6 为准。

- v6 [隔离启动](../build/Verification/SDK-Engineering/character-blink-v6/fusion/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-blink-v6/fusion/Rollback-Isolated.cmd) · [包清单](../build/Verification/SDK-Engineering/character-blink-v6/fusion/receipt.json)
- v11 [隔离启动](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/Launch-Isolated.cmd) · [回滚](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/Rollback-Isolated.cmd) · [包清单](../build/Verification/SDK-Engineering/character-stock/character-talent-tree-candidate-v11/receipt.json)

v6 安装核验通过，Pak SHA-256 为 `4c8eb2f394aca8554e32fdae00b32397baeedad0e6d2e4aa69b21e4d83621d3e`。v6 天赋数据表和技能树界面共 4 个成员与 v11 哈希一致。对 v6 的有效 Cooked 资产核对了角色 6、7 的 20 个独立字段、86 处读写路由引用和 4 处升级发放技能点引用。v11 安装核验也通过，Pak SHA-256 为 `0cb189216b8aca3e0b3d963dd0bed5bd9e8e33bab801661e8531ca577e185e88`。实机验收由用户执行，当前为 PENDING。

天赋及日常任务离线回归共通过 95 项测试和 17 个子测试。源蓝图编译本轮为 NOT RUN，融合校验使用现有 Pak。

```powershell
python -B -m pytest -q -p no:cacheprovider tests/r72_main_regression/test_talent_tree_widget.py tests/platform/test_character_talent.py tests/r72_main_regression/test_sdk_daily_quest_runtime.py
```
