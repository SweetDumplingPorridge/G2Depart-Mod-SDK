# 公开运行时 v1

适用 G2Depart 1.0.52 和 UE4.27.2。v1 的宿主是原版玩家或队友 Pawn 上的普通 Blueprint ActorComponent。组件以版本化的作者声明注册，融合时从作者自己的已 Cook 资源读取。常规 Mod 声明与资源可放进同一份 `.g2mod`，也可依赖其他启用的纯声明包。

## 声明与构建

公开 ZIP 提供 [Blueprint-only 作者工程](../examples/runtime-author/README.md)，包含开火与整数状态两个可编辑样例、构建脚本和完整声明。

先用 `sdk.asset_namespace.asset_namespace(mod_id)` 获取作者目录。在该 `unrealRoot` 下 Cook 一个直接继承 UE 原生 `ActorComponent` 的 Blueprint。组件使用原生 Pawn 接口获取挂载对象，引用原版被绑定 Pawn 的 Blueprint 会被拒绝，以避免循环加载。

在原有 `g2mod.source.json` 中加入 `extensions.g2runtime`。下面的类路径对应示例 Mod ID `clean.beta`。生成类名必须与包名一致。

```json
{
  "g2runtime": {
    "version": 1,
    "components": [
      {
        "attachTo": "player",
        "class": "/Game/G2SDK/m_mnwgkylofzrgk5db/BP_Ability.BP_Ability_C"
      }
    ]
  }
}
```

`attachTo` 可用 `player` 或 `companion`。同一个类若需要挂到两种 Pawn，分别登记。构建顺序使用管理器解析的 Mod 顺序，同一 Mod 内按挂载目标与类路径排序。组件包和 `.uexp` 必须存在于声明它的作者 Pak。

```powershell
python -B -m sdk.author_cli package <project> --pak <owned.pak> --repak <repak.exe> --output <author.g2mod>
python -B -m sdk.author_cli build-mixed <author.g2mod> <other.g2mod> --stock-pak <stock.pak> --repak <repak.exe> --uassetgui <UAssetGUI.exe> --output <new-directory>
```

反复融合时可传入 `--stock-cache <本机共用缓存目录>`。缓存与输出目录分开存放，只复用同一原版 Pak、repak、UAssetGUI 哈希及同一成员路径的原版解码。首次读取或缓存损坏时从通过指纹检查的原版 Pak 重新提取。只使用可信的本机缓存目录。作者资源、输出 Pak 及原版工具链仍按每次构建校验。

资源 Pak 必须是未加密 V11，挂载点为 `../../../`。只允许作者目录下的 Cooked 资产与同包 sidecar。构建检查容器及 Pak 成员、路径归属、与原版及生成成员的碰撞。融合回执的 `ownedAssets` 记录每个资源的作者和 SHA-256。`bindings.runtimeComponents` 记录挂入的组件。

## 事件与状态

通过 `sdk.runtime.component_event(node_id, "begin")` 及 `component_event(node_id, "end")` 生成 UE4.27 Blueprint 图中对应的事件，也可以直接在继承 ActorComponent 的 Blueprint 里添加同名原生事件。原版 Pawn 先进入它自己的 BeginPlay 路径，SDK 随后在权威端挂载组件。组件实例保存该 Pawn 生命周期内的状态，可使用引擎计时器与委托。EndPlay 清除组件自行注册的计时器、委托，以及应随 Pawn 离场的外部对象。角色换人或切图产生的新 Pawn 初始化新的组件实例。

组件实例状态以 Pawn 生命周期为界。需要随当前世界存档的整数属性可显式注册为 `world-state`。

## 开火输入订阅预览

`g2runtime` 版本 2 允许玩家组件声明 `"events": ["fire.pressed", "fire.released"]`。用 `sdk.runtime.gameplay_event(node_id, event)` 生成对应的无参 Blueprint 自定义事件 `G2SDK_OnFirePressed` 和 `G2SDK_OnFireReleased`。按解析后的 Mod 顺序派发，同一组件每个输入边沿只订阅一次。融合器核对原版 Shoot 绑定及作者 Cooked 函数签名。

回调在原版输入处理返回后运行，作用于本地处理该次输入并拥有权威的玩家 Pawn。该接口用于观察输入边沿。实际扣弹、实际发射、输入拦截、武器身份和远端客户端派发需要各自的契约。版本 1 保持原有挂载行为。

## 承伤前与确认击杀预览

在 `g2runtime` 版本 2 的组件 `events` 中登记 `damage.authorize`、`damage.before`、`damage.dot-authorize`、`damage.settlement-authorize` 或 `kill.confirmed`。这些事件在单机权威实例派发，可用于玩家或队友组件。融合器检查作者组件的 Cooked 回调签名。

| 订阅 | Blueprint 签名 | 派发时机 |
| --- | --- | --- |
| `damage.authorize` | 函数 `G2SDKCanReceiveDamage(BaseDamage: float, DamageCauser: Actor, DamageType: DamageType, Channel: byte, Health: float, MaxHealth: float) → ReturnValue: bool` | 原版接收器写入命中字段与开始护甲、护盾、生命结算之前 |
| `damage.before` | 函数 `G2SDKDamageBefore(BaseDamage: float, DamageCauser: Actor, DamageType: DamageType, Channel: byte) → ReturnValue: float` | 玩家或队友的原版伤害入口开始处理时，护甲与生命结算之前 |
| `damage.dot-authorize` | 函数 `G2SDKCanReceiveDot(TickDamage: float, DamageCauser: Actor, DamageType: DamageType, Health: float, MaxHealth: float) → ReturnValue: bool` | 原版分类为持续伤害且计算出此跳的请求伤害后，派发原版持续伤害结算之前 |
| `damage.settlement-authorize` | 函数 `G2SDKCanCommitDamage(HealthBefore: float, HealthAfter: float, ArmorBefore: float, ArmorAfter: float, ShieldBefore: float, ShieldAfter: float, DamageCauser: Actor, DamageType: DamageType) → ReturnValue: bool` | 常规命中通过原版闪避或护盾方向判定后、提交资源与受击表现前 |
| `kill.confirmed` | 自定义事件 `G2SDKKillConfirmed(Victim: Actor, EnemyRow: int, DamageAmount: float, DamageType: DamageType)` | 普通尸变体基类完成原版死亡标记与击杀归属派发后，发送给原版归属的击杀者 |

准入函数按 Mod 解析顺序接收原始请求伤害及当前生命。任意准入函数返回 `false`，本次接收器立即返回。其余准入回调、承伤前数值回调和本次原版结算均不运行。结果的范围为该原版接收器，攻击来源已执行的效果由其各自入口管理。

准入均通过后，承伤前函数按 Mod 解析顺序接收当前请求伤害值。有限且非负的返回值会传给下一个组件。原版仍会执行护甲计算和命中附加流程，返回 0 只修改请求伤害。特殊敌人的独立死亡实现仍需各自的接入点。

持续伤害回调只关注原版 `DMG_DOT_event` 路径。按 Mod 解析顺序返回 `false` 可跳过这一次原版持续伤害结算。已有状态、后续跳数及该状态的清理由状态生命周期负责。`TickDamage` 是结算入口的请求量，`Health` 和 `MaxHealth` 是此跳应用前的生命字段。

常规直扣、护甲分摊和纯护盾命中分别复用原版结算算式。`*After` 表示本次普通命中通过准入后拟提交的资源。可用 `HealthBefore > 0 && HealthAfter <= 0` 判断当前命中是否会使存活角色倒地。已倒地的生命和护甲分支继续使用原版流程，持续伤害使用专属入口。任一回调拒绝时跳过该分支的原版资源写入及表现。回调在放行时应保留参与本次结算的资源和防御状态，实际提交仍沿用原版处理。

## 消耗品效果事件预览

`g2runtime` 版本 2 的玩家或队友组件可订阅 `consumable.effect-applied`，实现 Blueprint 自定义事件 `G2SDKConsumableEffectApplied(Kind: byte)`。0 为绷带，1 为食物。事件在原版所覆盖的治疗分支通过控制与状态守卫、应用原版效果后按 Mod 顺序派发。满血时原版允许的有效使用仍可派发。事件只表示原版应用效果，库存扣除和物品唯一 ID 由各自的接口处理。作者可在此启动有限时长的自定义效果，并在组件退场时清理。

### 自有武器的开火准入与常规射线接管

玩家组件可订阅 `weapon.can-fire`，并在同一行的 `weaponIds` 列出本 Mod 注册的武器 ID。实现 Blueprint 公共函数 `G2SDKCanFireWeapon(WeaponSlot: int, GunDataRow: int, AmmoInMagazine: int) -> bool`。原版动作守卫和有弹检查通过后、进入常规射击的扣弹和表现路径之前调用。返回 `false` 取消这次射击尝试，返回 `true` 继续原版流程。武器未订阅、作者组件缺失或超出单机权威范围时沿用原版。原版特殊免扣弹路径和空仓路径使用各自的原生流程。

一次拒绝会结束这一轮原版射击流程。全自动可在下一次按下开火时重新申请。本接口不提供延迟重放，回调应同步返回。每把武器可分别指定一个玩家准入回调和一个射线处理回调。

组件可以订阅 `weapon.trace`，并在同一行的 `weaponIds` 列出本 Mod 注册的武器 ID。实现 Blueprint 公共函数 `G2SDKHandleWeaponTrace(WeaponSlot: int, GunDataRow: int) -> bool`。每把武器每种 Pawn 只能声明一个处理函数。按当前原版武器行识别，`WeaponSlot` 为原版当前槽位。

1.0.52 单机的常规射击已经扣弹时调用该函数。返回 `true` 替代该次原版射线。返回 `false`、缺少组件或武器未声明时继续走原版射线。原版相邻的后坐力和动作仍照常执行。作者负责弹道和命中行为，并通过原版最终伤害节点提交命中结果。

### 自有半自动武器释放时开火

玩家组件可订阅 `weapon.fire-on-release`，并在 `weaponIds` 列出本 Mod 注册的半自动武器。实现公共 Blueprint 函数 `G2SDKShouldFireOnRelease(WeaponSlot: int, GunDataRow: int, AmmoInMagazine: int) -> bool`。单机本地玩家持有该武器、有弹且动作允许时，按下开火键会记录一次请求，原版射击留到释放时提交。空仓、其他射击模式或未匹配组件的按下输入沿用原版路径。

松开后先核对武器、槽位、组件和原版射击冷却，再同步询问作者是否开火。返回 `true` 可提交一次原版开火，仍受 `weapon.can-fire` 和原版动作守卫约束。开始装填、切换武器、倒地和持枪状态变更会清除请求。回调内只决定是否开火。蓄力时间可从 `fire.pressed` 记录，弹道应在扣弹后的 `weapon.trace` 中生成。原版释放清理和 `fire.released` 在释放请求处理后执行。

### 自有武器开始装填

玩家组件可订阅 `weapon.reload-started`，并在 `weaponIds` 中列出本 Mod 注册的武器 ID。实现公共 Blueprint 自定义事件 `G2SDKWeaponReloadStarted(WeaponSlot: int, GunDataRow: int, AmmoInMagazine: int)`。原版普通装填和逐发装填把状态从未装填改为装填中后，同步派发一次。被原版拦下的输入和同一装填过程的后续填弹不会重复派发。事件适合取消作者自己的蓄力、拉栓或其他待执行动作。参数里的弹匣余弹是装填开始时的值。

### 原版装填实际入弹

单机玩家组件可订阅 `weapon.reload-committed`，并在 `weaponIds` 列出本 Mod 注册的武器。实现公共 Blueprint 自定义事件 `G2SDKWeaponReloadCommitted(WeaponSlot: int, GunDataRow: int, AmmoBefore: int, AmmoInMagazine: int, AmmoInReserve: int)`。

原版武器成功增加弹匣余弹，并完成弹药写回和 HUD 更新后才通知。普通装填在整批子弹入弹后通知。逐发装填可在同一装填动作内产生多次通知，每次对应一次实际入弹。结束动作、空放装填和取消时如果没有增加弹匣余弹，就没有入弹通知。弹匣和备弹值均以原版当次结算为准。

### 自定义栓动或泵动武器

给同一个作者组件绑定 `weapon.can-fire`、`weapon.trace` 和 `weapon.reload-committed`。以当前武器槽和数据行为键保存本次循环状态。首次开火由原版准入和扣弹。进入 `G2SDKHandleWeaponTrace` 时启动作者的拉栓动作，并记录本次循环。需要保留原版射线时让该函数返回 `false`。

在循环完成之前，让 `G2SDKCanFireWeapon` 返回 `false`。由作者动画通知或计时器在栓动作完成后恢复开火。延迟回调只处理它启动时记录的那次循环。作者可以在 `G2SDKWeaponReloadCommitted` 中把实际入弹视作上膛，并解除该武器的锁定。若装填需要先取消正在播放的栓动画，可订阅 `weapon.reload-started`。仅触发装填开始时，应保留上膛限制，直到收到入弹通知或完成新的栓动作。

## 接管角色翻滚输入

在玩家组件订阅 `character.roll-request`，并在 `characterIds` 列出本 Mod 已注册的角色。实现公共 Blueprint 函数 `G2SDKHandleRollRequest(CharacterId: string, MoveForward: float, MoveRight: float, IsSprinting: bool) -> bool`。每个角色可绑定一个处理函数。

原版翻滚按键通过耐力与动作条件后，SDK 在普通翻滚与冲刺翻滚分支之前询问作者。移动方向采用原版当前前后与左右输入。返回 `true` 表示作者接管本次请求，作者组件负责替代动作及其后续状态。返回 `false`、未绑定角色或组件不可用时，按原版继续执行。接口适用于单机本地玩家发起的主动翻滚。

### 接管跳跃或冲刺按下

在玩家组件订阅 `character.locomotion-input`，并在 `characterIds` 列出本 Mod 的已注册角色。实现公共 Blueprint 函数 `G2SDKHandleLocomotionInput(CharacterId: string, Action: string, MoveForward: float, MoveRight: float, IsSprinting: bool) -> bool`。每个角色可绑定一个处理函数。

单机本地角色按下跳跃或冲刺时，`Action` 分别为 `jump` 或 `sprint`。回调发生在原版耐力检查和冲刺按住或切换逻辑之前。倒地、死亡、起身动画、移动禁用、对应剧情动作锁、坐卧、交谈或物品展示时沿用原版处理。作者可以使用回调退出自定义姿态，再返回 `false` 让原版判断是否跳跃或冲刺。返回 `true` 会消费这次按下，仅执行作者动作。松开仍由原版处理。

### 调整角色移动速度

在玩家组件订阅 `character.movement-speed`，并在 `characterIds` 列出本 Mod 的已注册角色。实现公共 Blueprint 函数 `G2SDKGetMovementSpeedMultiplier(CharacterId: string) -> float`。例如，返回 `0.45` 会将步行、瞄准步行、冲刺、蹲行和瞄准蹲行的原版计算结果乘以 `0.45`。返回 `1` 沿用原版结果。负数、非有限结果和乘法溢出沿用原版值。每个角色可绑定一个无副作用的查询函数。

原版每次重算常规移动速度时查询倍率。原版强制停止、强制慢速、固定技能速度和动作专用速度沿用各自的处理。该角色的 `character.roll-request` 或 `character.locomotion-input` 回调返回后，如果角色当前可以刷新移动速度，SDK 会立即调用原版刷新。因此，作者可以在这两个回调中更新姿态并在倍率查询中读取它。其他时机的状态变化在下一次原版刷新时应用。

### 观察角色行动状态变化

在玩家组件订阅 `character.action-state`，并在 `characterIds` 列出本 Mod 的已注册角色。实现公共 Blueprint 事件或无返回值函数 `G2SDKOnCharacterActionState(CharacterId: string, State: int)`。每个角色可绑定一个监听器。

单机本地 Pawn 在原版 Tick 后发布首次观察到的状态，之后仅在观察到变化时发布。`0` 表示倒地、死亡与倒地或起身动画标记均未设置，`1` 为倒地，`2` 为倒地或起身动画过渡，`3` 为死亡。死亡优先于倒地，倒地优先于动画过渡。同一次 Tick 内已恢复的短暂标记不单独通知。

作者可在收到 `1`、`2` 或 `3` 时清理短效姿态和待提交请求，并用组件原生 `ReceiveEndPlay` 处理退出、切图与销毁。如果角色也订阅了 `character.movement-speed`，由受限状态恢复为 `0` 后，SDK 会在安全时调用一次原版移速刷新，使清理后的倍率即时生效。

### 请求清除原版持续伤害

在玩家组件订阅 `character.dot-cleanse-request`，并在 `characterIds` 列出本 Mod 的已注册角色。实现公共 Blueprint 函数 `G2SDKRequestDotCleanse(CharacterId: string) -> bool`。作者可以在技能或动作成功时保存一次待处理请求，并在查询时读取并消费它。每次返回 `true` 请求执行一次原版清理事务，返回 `false` 则继续原版流程。

查询在单机本地玩家的原版 Tick 之后执行，角色存活且无倒地或起身标记时才会询问。原版清理覆盖燃烧、中毒和附着怪物持续伤害，包括各自计时器与原版表现。组件可以在 `character.action-state` 和 `ReceiveEndPlay` 中丢弃失效的请求。作者组件自行结束其实现的自定义效果。

## 角色恢复请求

在 `g2runtime` 版本 2 的玩家或队友组件中订阅 `character.recovery-request`，实现公共 Blueprint 函数 `G2SDKRequestCharacterRecovery(Resource: byte, Current: float, Maximum: float) → ReturnValue: float`。SDK 在原版 Pawn Tick 后询问已挂载组件，按融合解析顺序逐个提交。`Current` 和 `Maximum` 是该次询问时的原版数值，后询问的组件能看到先前已提交的结果。

| `Resource` | 宿主 | 正数返回值的含义 |
| --- | --- | --- |
| 0，生命 | 玩家、队友 | 通过原版治疗事务增加指定点数，并由原版限制到生命上限 |
| 1，耐力 | 玩家 | 回满耐力并沿原版流程更新 HUD 与恢复计时器 |
| 2，忍痛 | 玩家、队友 | 将剩余忍痛容量回满，并沿原版流程更新 HUD |

只提交正的有限返回值。返回零表示无请求。该回调可能在资源全满时运行，作者可以消费一次性请求，此时宿主跳过原版写入。实现周期性治疗时，由作者用时长或计时器决定哪些 Tick 返回正数。回调运行在单机、本地控制、存活且未倒地或起身的 Pawn 上，组件退场后停止询问。作者应在自己的动作取消、过期和退场路径清除待提交请求。耐力回调只向玩家组件派发。

### 调整耐力恢复等待时间

在 `g2runtime` 版本 2 的玩家组件中订阅 `character.stamina-recovery-delay`，并在同一行用 `characterIds` 声明该作者拥有的角色。每个角色可声明一个等待时间回调。实现公共 Blueprint 函数 `G2SDKModifyStaminaRecoveryDelay(CharacterId: string, Seconds: float, Current: float, Maximum: float) → ReturnValue: float`。

原版同意开始恢复并算完装备、技能和耗尽修正后，SDK 将当前角色、原版等待秒数、当前及最大耐力交给回调。返回正有限值会同时更新原版 HUD 的倒计时及实际可重触发等待。返回零、负数或非有限值时使用原版结果。恢复开始后的每跳速度、扣减、恢复计时器的中断及停止继续走原版。回调应同步完成，处理本次等待时间。

### 调整玩家耐力消耗

在 `g2runtime` 版本 2 的玩家组件订阅 `stamina.cost`，实现公共 Blueprint 函数 `G2SDKModifyStaminaCost(Kind: byte, Cost: float, Current: float, Maximum: float, Continuous: bool) → ReturnValue: float`。`Kind` 是原版扣减类型，例如持续冲刺传入 `0`。`Continuous` 来自原版循环消耗标记。该函数在单机权威端的原版扣减事务内同步运行。

首个组件接收已计入原版倍率的 `Cost`。后续组件按 Mod 解析顺序接收上一个有效结果。同一 Mod 的组件按类路径顺序执行。返回原 `Cost` 可透传，返回 `0` 可免除本次扣减；负数或非有限值会保留传入的 `Cost`。最终结果使用原版减法、上下限约束、HUD 和恢复逻辑。

### 冲刺耐力不足时折算生命

在 `g2runtime` 版本 2 的玩家组件订阅 `stamina.sprint-health-ratio`，实现公共 Blueprint 函数 `G2SDKGetSprintHealthRatio(Current: float, Maximum: float, Health: float, MaxHealth: float) → ReturnValue: float`。函数返回每点冲刺耐力缺口消耗的生命，例如 `0.5` 为每缺 1 点耐力消耗 0.5 生命。返回零、负数或非有限值表示放弃处理。按 Mod 解析顺序取首个有效结果，同一 Mod 的组件按类路径顺序执行。作者可以结合自身状态决定是否生效。

单机原版冲刺动作在按键、恢复移动、进入冲刺和持续扣减时查询这个比例。查询应同步且无副作用。实际扣减时再次查询，以 `stamina.cost` 调整后的最终消耗计算缺口。SDK 把折算后的生命扣减提交给原版有符号生命调整入口并检查倒地。生命消耗上限为当前生命。跳跃、翻滚和其他非冲刺消耗继续按原版各自的事务执行。

### 读取当前角色的天赋等级

在 `g2runtime` 版本 2 的玩家组件订阅 `talent.level`，同一组件声明 `talentIds`，填入当前 Mod 已注册的稳定天赋 ID。实现公共 Blueprint 事件 `G2SDKOnTalentLevel(TalentId: string, Level: int)`。请按 `TalentId` 缓存收到的 `Level`，在冲刺、用药和击杀等回调中直接读取；收到 `0` 时关闭对应效果。

单机原版载入当前角色的天赋表后会发布所有订阅的等级，当前角色购买保存后只发布该次购买对应的天赋。开始播放时天赋表可能尚未载入，建议作者变量默认使用 0。重复载入可能再次发布相同等级。队友及其他角色的天赋使用各自的原版表。

### 发放科研点

在 `g2runtime` 版本 2 的玩家组件订阅 `economy.research-request`，实现公共 Blueprint 函数 `G2SDKRequestResearchPoints() → ReturnValue: float`。作者可以在 `kill.confirmed` 等事件中累加待发科研点。查询时返回待发金额并清空作者队列，队列为空时返回 0。请在组件退场或切换世界时清除过期请求。

当前存档就绪后，单机玩家的 Tick 会查询已订阅且仍有效的组件。SDK 忽略负数、零和非有限返回值。同一帧的正数请求合并为一次 `get_ECO_tech` 原版固定金额事务，沿用当前存档、持久化以及余额上下限。该入口按请求金额发放，原版拾取类科研增益倍率适用于游戏自身的拾取事务。

## 随世界保存的整数状态预览

给自己的玩家 ActorComponent 声明一个普通 Blueprint Integer 属性，在 `registrations` 列表登记。

```json
{
  "kind": "world-state",
  "id": "clean.beta:world-state/counter",
  "detail": {
    "component": "/Game/G2SDK/m_mnwgkylofzrgk5db/BP_Ability.BP_Ability_C",
    "property": "SavedCounter",
    "version": 1,
    "default": 100
  }
}
```

作者使用 Blueprint 的属性读取和赋值。原版选中世界的动态档绑定后，宿主回填字段，缺值或版本不匹配时使用声明的默认值。依赖恢复后数据的组件可订阅 `world-state.loaded`，并实现自定义事件 `G2SDKWorldStateLoaded(WorldSlot: int)`。事件在该组件本轮所有持久字段可用后发出。组件 BeginPlay 可能更早执行，同一组件保持绑定时的常规保存不会重复触发。订阅方必须是登记了世界状态的玩家组件。已回填的字段会在原版常规动态保存 `save_D_slot_loco_end` 写盘前同步。当前实现覆盖玩家组件的 int32 字段。增添或停用 Mod 时使用 `build-mixed --previous-lock` 保留同一状态 ID 的分配。

需要合并存档管理菜单和世界 Profile 时，使用 `build-mixed --save-infrastructure`，并由对应的托管隔离启动器运行。融合仍产出一份 Pak。存档标签记录 Mod ID、版本、容器哈希、解析后的加载顺序和冻结槽号。活动世界的新档生成及受支持的动态保存均写入标签。启动器从已验证的激活记录建立当前 Profile。选择存档时可查看缺包或槽号变化提示，继续游戏需要该槽位的托管授权。没有 Profile 标签的旧档可以按原版流程进入，下一次触发受支持的原版写盘才会获得标签。

## 原版最终点伤害

`sdk.runtime.final_point_damage(node_id, execute=..., **inputs)` 生成原版接收链使用的 UE `GameplayStatics.ApplyPointDamage` 节点及数据连线。在可信作者构建端生成 Blueprint 后随资源 Cook。作者逻辑在权威端决定何时结算，逐目标提交实际命中，提供这七项输入。

| 输入 | 含义 |
| --- | --- |
| `DamagedActor` | 此次命中的目标，应与 HitInfo 对应 |
| `BaseDamage` | 本段待提交的正数伤害 |
| `HitFromDirection`、`HitInfo` | 实际方向与原生 FHitResult，保留命中部位 |
| `EventInstigator` | 造成伤害的 Pawn 的 Controller |
| `DamageCauser` | 这次伤害的实际来源 Actor |
| `DamageTypeClass` | 与所选原版结算类别兼容的 DamageType 类 |

节点的 `ReturnValue` 是引擎报告的伤害结果，实扣生命以游戏记录为准。作者在求轨迹、蓄力和命中分段时决定目标集合及友伤规则。原版接收链的护甲抗性、友伤、击杀归属和任务计数须以真实命中逐项验收。
