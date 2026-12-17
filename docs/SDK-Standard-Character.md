# 标准角色运行时注册（2026-11-29）

## 原版角色模板与混合构建

`build-mixed` 的纯声明角色可以选用已经校验的原版角色模板。示例内容条目如下。

```json
{
  "id": "author.scout:character/scout",
  "kind": "character",
  "detail": {"displayName": "Scout", "actionProfile": "aya"}
}
```

当前模板名为 `aya` 与 `momiji`。角色获得自己的稳定 ID 和显示名，从本机原版 Pak 绑定模板的三套外观、肖像、动作和默认背包容量。此入口与武器、配件、独立技能树和日常任务共用一个内容锁。两份作者包可用以下命令组合。输出目录必须是新路径。

同一世界的可选玩家角色共享原版等级和经验。出征编成的左右数字分别显示各角色当前的属性点和技能点。

```powershell
python -B -m sdk.author_cli package <author-directory> --declarations-only --output <author.g2mod>
python -B -m sdk.author_cli build-mixed <author.g2mod> <other.g2mod> --stock-pak <stock.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <absolute-new-directory>
```

构建只读取原版底包、作者容器和明确传入的固定工具。它生成单一候选 Pak、回执和内容锁。使用 `--previous-lock` 继续同一档案的内容映射。自带角色素材和自定义技能仍由各自的资产及运行时契约接入。

### 在 1.0.54 混合构建绑定自有角色素材

在角色 `detail` 保留 `displayName` 和 `actionProfile`。可增加以下字段，给出作者包内完整且区分大小写的 UE 对象路径。

| 字段 | 资源与作用 |
| --- | --- |
| `meshVariants` | 三种原版外观档的数组，每项至少提供 `body` SkeletalMesh。可以为三项指定同一网格。可选 `hair1`、`hair2`、`groom1`、`groom2` 和 `hair1Transform`。 |
| `portrait` | 作者 Texture2D，应用到编成卡、编成摘要、背包头像和配置队伍页。 |
| `animationClass` | 作者 AnimBlueprintGeneratedClass，路径形如 `/Game/G2SDK/<命名空间>/Rig/ABP_Role.ABP_Role_C`。为所有自有外观使用对应骨架，并实现角色所需的状态机。 |
| `idleAnimation` | 作者 AnimSequence。玩家及队友采用单节点循环，用于确认网格和动画引用。完整战斗动作使用 `animationClass`。两项动画字段互斥。 |

在作者工程打包自有资源之后用 `package --pak` 和 `build-mixed`。融合器核验命名空间、资源归属及类型，回执的 `bindings.character.presentation` 给出已绑定对象。原版动作模板仍控制技能及输入。动画蓝图、角色骨骼和游戏内蒙太奇需要对应的兼容动作图。

### 动画图离线检查

把传给 `puerts_anim_blueprint_build` 的原生参数保存为 UTF-8 JSON，直接以请求对象为根。使用公开 CLI 检查状态、过渡和事件图引用。

```powershell
python -B -m sdk.author_cli check-animation .\animation.json
python -B -m sdk.author_cli check-animation .\animation.json --strict
```

结构错误返回 2。普通模式允许带警告通过，严格模式遇到警告也返回 2。检查结果只覆盖输入文件。自定义事件声明只能说明有接收端，调用方可能在另一个蓝图中。请在发送端确认目标实例、调用时机和参数，在接收端观察状态变化。一次性动画要分别测试正常结束、中途取消和紧接着再次触发，确认旧的结束通知不会清掉下一次请求。随后在 UE4.27 中编译、检查连接、Cook，并在隔离游戏中验证实际绑定。

`build-mixed` 对同时声明身体和动画的角色比对 Cooked 对象的骨架引用。可确认的路径冲突会终止构建。回执 `bindings.character.rigs` 按角色 ID 给出各字段的骨架路径，`MATCH` 表示引用一致，`UNKNOWN` 表示证据不足，例如 Cook 后缺少目标骨架属性。路径一致仍需检查蒙皮、姿态和运行时动画播放。

### 核对编辑器实际生成的事件图

编译后分别调用 `puerts_anim_blueprint_inspect` 和 `puerts_graph_inspect`，后者指定 `graph_name="EventGraph"`。将两次成功响应的 `data` 对象单独保存为 UTF-8 JSON，每份上限 16 MiB。沿用实际构建请求的路径。

```powershell
python -B -m sdk.author_cli check-animation .\animation.json --readback .\anim-data.json .\graph-data.json
```

即使蓝图状态为 `UpToDate`，构建器也可能因部分连接无法解析而丢弃事件图。检查器比对资产、生成类、骨架、编译状态、状态和过渡数量，并核对事件图节点类型数量下限、自定义事件名和连接数量下限。允许编辑器保留默认节点。命令只读取已有证据，`compilation=NOT_RUN` 表示本次命令未启动编译。仍需检查具体引脚、默认值和发送端，并在运行时验证动作退出。

### 作者主动技能

在版本 2 的 `g2runtime` 玩家组件中订阅 `character.skill`，并在 `characterIds` 列出本作者已注册的角色稳定 ID。每个角色绑定一个组件。组件实现公共 Blueprint 函数 `G2SDKActivateCharacterSkill(CharacterId: string, Slot: byte) → ReturnValue: float`。`Slot` 为 `0` 基础技能、`1` 必杀。单机玩家通过原版动作、剧情、解锁与冷却条件后，使用当前角色对应的组件。

作者在函数中执行或启动技能。返回正的有限秒数时，SDK 用原版接口开始冷却，使用原版计时、HUD 和保存。返回 `0` 可由作者自行维护组内充能，最后一次使用时返回总冷却。返回负值可拒绝本次输入，拒绝分支应在执行效果前返回。未订阅角色沿用现有分派。本接口覆盖玩家主动按键，队友 AI、输入释放、技能专精数值和充能 HUD 仍需各自的公开接口。


## 自带素材的角色运行时契约

角色模型与菜单注册不足以形成可操作角色。`meshVariants` 只提供外观；`skillSpecialties` 是属性加成配对，不会注册主动技能。新角色必须显式声明动作模板，中央编译器保留角色独立 ID 和存档字段，再扩展已验证的动作分支。以下是加入现有有效角色 detail 的字段片段：

```json
{
  "displayName": "测试角色 A",
  "actionProfile": "aya",
  "initialState": {"level": 2, "experience": 0, "health": 1000, "armor": 0},
  "skillModule": {
    "type": "blink",
    "cooldownSeconds": 5,
    "maxDistanceMeters": 100,
    "speedMetersPerSecond": 200
  }
}
```

完整角色仍需 `meshVariants` 的三个有效对象，结构沿用 `sdk/character_data_adapter.py`。完整可机器读取的本批声明和冻结绑定见 `build/Verification/SDK-Engineering/character-blink-v1/registration.json`。

`actionProfile` 可选 `aya / momiji / nue / yuuka / tenshi / reisen`，对应原版 0–5。动作模板必须匹配模型骨架和动画。当前适配覆盖玩家开镜、主攻击、普通技能、终极技能、近战的角色分支，以及七个翻滚/滑铲动画选择器。不能据此宣布所有动画、AI 战斗策略或任意第三方骨架已兼容。

`initialState` 必须包含 level、experience、health、armor 四项。等级范围 1–200，经验非负，生命大于零，护甲非负；不指定时为 1/0/1000/0。初始护甲 0 合法，实际最大护甲仍受原版装备与状态系统控制。本次不修改已有存档的受伤值或凭空发放护甲。动态存档增加独立护甲及 AI 血甲缓存，玩家与队友的读写分别注册，不能把 AI 缓存和角色生命字段混作同一个值。

`skillModule` v1 仅支持上述四字段的 blink。距离与速度使用米、米/秒，编译器换算成 UE 厘米。普通技能按下时进入模块；释放事件保留原版行为。角色 A 本批使用 aya，角色 B 使用 momiji；B 继续使用模板原技能。

闪现模块以当前角色朝向发射不可见胶囊占位体，使用 swept movement 检测阻挡，最多 100 米；角色暂时无敌并暂停移动，完成后传送到占位体位置。阻挡、距离耗尽和 EndPlay 清理路径都进入单次结束保护，恢复原碰撞、可受伤、移动模式及游戏翻滚无敌标记，销毁占位体。剧情技能锁、倒地和死亡仍会阻止施放。

v2 修正瞄准释放分支、占位体参数的外部属性赋值，并将冷却接回原版 `AOI_skill_CD` / `update_skill_CD` / `SK_show_skill_CD_text`。最大/当前冷却缓存为各角色独立字段，使用原版计时、UI、保存和重载；闪现固定5秒不应用原版冷却减免。A 复用 AYA 的纯蒙太奇播放，完成回调在恢复移动之前停止指定蒙太奇，避免 root motion 延续。当前只验证 `aya` 模板的闪现动画，其它模板的 blink 表现编译会明确拒绝，不能据此宣布任意骨架兼容。旧 v1 候选的动作和表现验收失败记录保留，v2 仍须实机验证。

中央编译入口 `scripts/sdk_compile_character_batch.py` 接收 `vitals_hud` 与 `progression_save`。带动作模板的注册缺少依赖或初始状态与进度默认值不一致时拒绝编译。返回的 `requiredCookedPackages` 必须与生成资产一起融合，blink 占位体由 UE4.27.2 源编译/Cook 提供。Cooked 绑定脚本为 `scripts/sdk_cooked_blink_module.py`，源占位体为 `/Game/MCPGenerated/SDK/Skills/BP_G2SDK_BlinkProxy`。该模块与原版角色 ID 保持独立，不能通过把角色 ID 改成原版角色来解决分支缺失。

验证要求：L1 精确 VM 转移与注册；L2 源模块原生编译、Cook、发行资产写回和二次读回分别记录；L3 单一融合 Pak、覆盖成员和隔离安装；L4 实机检查按键、碰撞、动画、无敌恢复、切人、任务刷新/进度/奖励/重载。本批 L4 由用户执行，源模块编译和 Cook 不算实机通过。

v3 把动作注册扩展到整组角色分派，包括跳跃、濒死倒地、恢复和 AI 生命周期。保存注册覆盖当前、目标、AI、装备、绷带及被动状态；衣柜 style 1–3 使用独立 D/S 字段，静态技能状态 Map 独立聚合。原版身份仍作为独立 ID，动作模板只用于行为和表现；不能以替换存储 ID 实现复用。

中央编译器现在要求 `runtime_ui_sources` 提供完整外围 UI、衣柜及原始特性表/特性页/悬停资产。默认特性复制模板对应的八行及其原生本地化键，显式 traits 继续使用原作者文本；生成的 `runtimeUIAssetPaths` 必须与其它片段一起融合。同一 UI 的主体和增量先合并，不能让后写片段覆盖角色列表。缺依赖明确失败。衣柜允许多个新增角色复用同一模板，缓存按当前角色 ID 独立分派；布局仍复用原版视觉列。

本地切人已追到 GameMode 销毁旧 Pawn 再生成新 Pawn；冷却保存采用原版一秒缓存精度。联网时序、冷却中切人/重载、AI 实际技能和即时衣装更新、任意第三方骨架仍须 L4。v3 完整报告位于 `build/Verification/SDK-Engineering/character-blink-v3/REPORT.md`；本次不因此关闭整个 SDK 验收。


v4 增加敌人接收伤害侧注册。原版敌人公共基类 `MG_AI_enemy_slasher_main.set_DMG_rate_script` 对未知角色会直接返回而没有设置输出倍率，使首次命中的倍率保持零；只扩展玩家动作不足以修复这条路径。中央编译器带 `actionProfile` 时必须提供 `enemy_damage_source`，返回 `enemyDamage` 片段及 `runtimeAssetPaths` 对应包路径，必须一起融合。该适配器仅在敌人倍率比较操作数中映射行为模板，保留攻击者自身 ID、存档归属、敌人抗性和 NUE 对部分敌种的原版加成；玩家与 AI 队友共用接口查找，均由这条链覆盖。原版六角色与未注册 ID 的分支不变。v4 回归执行真实 Cooked CFG 并分别核对写回读回；实际伤害、击杀与任务累计仍由用户 L4 验收。


v5 将完整标准角色的跨蓝图依赖归为 `behavior_sources`（路径→Cooked JSON），缺少 `REQUIRED_EXTERNAL` 中任一来源会拒绝编译。中央输出的 `runtimeAssetPaths` 包含这些片段，需与角色/敌人/UI和技能包一起融合。通用角色数值查询、其它队友模板加成、AI技能专长与冷却特例、脚步/近战通知、武器限制、移动准星、NPC通用对话、联机及成就姓名、调试特性范围和主菜单独立衣装读取均单独接线。保存、装备所有权与角色专属剧情判等保留原始ID；通用行为映射不等同于修改角色身份。

用户报告的受击直接僵直仍未关闭。离线执行原生忍痛计算可得到无加成时300的上限，正常扣减先消耗余量、到0再僵直；实际初始化时序、成本与强制受击分支需要实机数据。测试候选提供F7/`G2SDKCharacterState`诊断，显示当前余量/上限及最近扣减前值/成本/上限；不更改忍痛容量、伤害和僵直规则，也不把诊断通过记作问题修复。


### 2026-11-29 v6 诊断导出与回血测试

本地v6测试候选提供F6/G2SDKTestHeal回血、F7/G2SDKCharacterState持久采样、F8刷新日常任务。诊断日志自动写入隔离diagnostics目录；这些是测试候选的可选开发工具，不加入普通作者角色的默认按键。忍痛容量/消耗/恢复规则保持，真实根因待实机数据。 详见build/Verification/SDK-Engineering/character-blink-v6/REPORT.md。

## 战斗短名和第一人称相机

`detail.hudName` 可选，去除两端空格后为 1 到 12 个可打印字符。战斗 HUD 优先使用短名，菜单仍使用 `displayName`。先用目标字体支持的字符检查显示。未提供时使用原显示名。

自有身体可选填 `detail.firstPersonAnchor`。填写三套身体共用的骨骼或挂点名称，以英文字母或下划线开头，其余为英文字母、数字或下划线，最长 64 位，不能是 None。融合会检查各身体或其骨架的 Cooked 名称表。名称存在不保证它是有效挂点。请在骨架预览中确认挂点存在，逐姿势检查世界位置。自定义挂点的原点就是第一人称镜头位置，建议放在双眼之间。融合器清零相机臂局部位移，避免父骨累计缩放放大原版偏移，换回原版网格时恢复模板位移。请在室内、贴墙和连续转向时反复切换视角，检查墙面、门框和地面的位置是否连贯。

启用后，切换身体时重新绑定第一人称弹簧臂。进入第一人称时隐藏拥有者看到的身体，退出时还原。这个字段不创建独立的双臂或手部动画。验收时检查第一与第三人称来回切换、切换角色、蹲伏、头饰及其他本地附属组件。

### 独立第一人称双臂

需要在第一人称看见手时，在同一个角色的 `detail` 中同时声明三套 `meshVariants`、`firstPersonAnchor` 和 `firstPersonArms`。以下片段中将 `<root>` 替换为该 Mod 的 Unreal 资产根路径（含 `/Game/`）。

```json
{
  "firstPersonAnchor": "EyeSocket",
  "firstPersonArms": {
    "mesh": "<root>/View/SK_Arms.SK_Arms",
    "idleAnimation": "<root>/View/A_Ready.A_Ready"
  }
}
```

- 准备只包含手和手臂的 SkeletalMesh，以及一段可循环的 AnimSequence 或一个 AnimBlueprint。二者需要引用相同的 Skeleton，可以与全身骨架不同。相关对象均需由本 Mod 提供，随材质和其他依赖一起 Cook 并打包。
- 以第一人称摄像机为原点，UE 局部正 X 朝前，正 Y 向右，正 Z 向上，使用厘米。把双臂在镜头前的位置制作在姿势中。检查近裁剪、视野中心以及不同视场角下的手腕位置。双臂组件不继承相机缩放。
- 组件仅供本地拥有者观看。进入第一人称显示双臂，回到第三人称隐藏，换到未配置双臂的身体时清除网格。省略整个 `firstPersonArms` 时仍可使用仅相机模式。
- 双臂的 `idleAnimation` 与 `animationClass` 二选一。后者填写生成类路径（如 `<root>/View/ABP_View.ABP_View_C`），由该蓝图自行驱动状态。全身动作不会自动重定向。单节点循环适合检查姿势，无法验证动作事件。
- 可选的 `firstPersonArms.equipmentSocket` 指向双臂网格上的骨骼或插槽。进入第一人称或在该视角生成主装备时，装备 Actor 跟随此挂点，保留世界缩放。回到第三人称恢复全身 `S_gun_01`。仅适用于全身使用这一标准挂点的主装备。省略时保留原有父组件。检查骨架中的实际名称与局部朝向，缺少挂点可能造成装备落在组件原点。
- 实测时分别检查静止、水平转向、俯仰、重复切换和换人。若身体可见而手臂缺失，先核对当前视角与角色注册，再检查骨架、材质、动画根变换和相机裁剪。

### 为自有网格指定融合后默认材质

UE 的组件材质覆盖只保存在使用该组件的蓝图中。另一个组件直接引用同一网格时，会从网格的默认材质槽取值。如果已在网格的 Asset Details 中保存正确的材质，可直接使用它。若只在预览组件中设置过材质，请在对应注册的 `detail.meshMaterials` 中列出需要继承的材质。下面是局部示例，使用前把 `<root>` 换成该 Mod 以 `/Game/` 开头的资产根路径。

```json
{
  "meshMaterials": {
    "<root>/View/SK_Arms.SK_Arms": {
      "Cloth": "<root>/Materials/MI_Cloth.MI_Cloth",
      "Trim": "<root>/Materials/M_Trim.M_Trim"
    }
  }
}
```

- 外层键必须与同一注册已引用的网格对象路径一致。支持角色的 `meshVariants[].body`、`firstPersonArms.mesh`、武器的 `appearance.mesh` 和配件的 `displayMesh`、`equippedMesh`。
- 内层键用 Cook 后的 `MaterialSlotName`，保留大小写和空格。值为本 Mod 公开的 `Material` 或 `MaterialInstanceConstant` 对象路径。网格、材质、父材质和贴图等依赖需一并 Cook 并随包提供。UE4.27 骨骼网格仅支持经识别的 Cooked 槽布局，遇到带编号的 FName 或不支持的记录会拒绝构建。
- 该设置改变融合包内这一份网格的默认值。所有引用共享结果，未列出的槽保留原值。共享网格的同名槽不能指定不同材质。需要不同外观时使用独立网格资产。运行时主动调用 SetMaterial 仍能覆盖默认值。
- `build-mixed` 在构建回执的 `bindings.meshMaterials` 中记录绑定。在 `ownedAssets` 中核对重写成员的 `inputSha256` 和输出 `sha256`。作者输入包保持不变。
- 依次核对网格尺寸与朝向、UV 通道及寻址方式、底色 sRGB、法线压缩和遮罩通道。然后在目标游戏中分别检查切换视角、展示页与实际装配。纹理数据图的通道含义由素材制作方决定。

### 在角色上验证装备挂点

先从所选原版样板确认实际使用的骨骼或插槽。原版角色中的 `Weapon` 组件和常规主装备生成时查找的 `S_gun_01` 是两处独立引用。特定装备还可能走其他分支。请在自有角色骨架中制作匹配的挂点，检查静止、转向和动作中的世界变换。名称表中有同名记录只能说明名称存在。独立第一人称双臂不会自动把全身骨架的挂点移到手掌。先用同一装备和原版角色作对照，再检查自有角色的手部动画和挂点。

### 在自定义骨架上播放战斗 Montage

若角色使用自己的骨架，在全身动画蓝图中将对应 Slot 接入最终姿势。用同一骨架制作 Montage，检查片段长度、混入混出与自动退出。只在角色的 `detail` 内声明需要替换的事件。下面的 `<root>` 表示本 Mod 的 Unreal 资产根目录。

```json
{
  "animationClass": "<root>/Anim/ABP_Hero.ABP_Hero_C",
  "actionMontages": {
    "fire": "<root>/Anim/AM_Fire.AM_Fire",
    "equipPrimary": "<root>/Anim/AM_Primary.AM_Primary",
    "equipSecondary": "<root>/Anim/AM_Secondary.AM_Secondary"
  }
}
```

同时提供三套 `meshVariants`，将所用网格、蓝图、骨架、Montage 和依赖动画一并 Cook。单节点 `idleAnimation` 无法驱动 Slot。融合器会核对全身网格、蓝图和动作的骨架引用。用生成类的 `_C` 路径引用动画蓝图，普通 Montage 直接填写对象路径。

当前支持玩家主事件图中以下原版 Montage 的播放参数。事件按原资源身份匹配，同一操作在其他姿态或武器上可能选择其他资源。

| 事件 | 原资源 |
| --- | --- |
| fire | W2_Stand_Fire_Single_IP_Montage_AR_01 |
| fireHip | W2_Stand_Fire_Single_IP_hip_Montage |
| fireSMG | W2_Stand_Fire_Single_IP_Montage_SMG_02 |
| firePistol | MIL2_M3_W1_Stand_Fire_Single_Montage_handgun_light |
| firePistolN | MIL2_M3_W1_Stand_Fire_Single_Montage_N_handgun_light |
| firePistolHip | MIL2_M3_W1_Stand_Fire_Single_hip_Montage_handgun_light |
| equipPrimary | W2_Stand_Relaxed_Unholster_IP_Montage |
| equipSecondary | MIL2_M3_W1_Stand_Relaxed_Unholster_Montage |

未声明的动作沿用原路径。此接口不自动转换原版动画数据，不覆盖 AI、独立双臂、换弹、动作停止查询或其他技能。若原动作依赖通知和段落，请在新动作中保留相应时序并验证中断与恢复。读回回执 `bindings.character.actionMontages` 可核对静态调用点和资产依赖，实际播放还需在游戏中检查起始、退出、连续触发、切换角色及原版角色回归。
