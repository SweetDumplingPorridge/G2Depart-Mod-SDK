# R7.2 Agent G — 研发政策 SDK 适配器与动态配件注册

记录：2026-11-21 · 范围：新增 `scripts/r72_research_policy_sdk.py`、
`scripts/r72_research_policy_validate.py`、`tests/r72_research_policy/*`、
`build/ReleaseProbe/R72/agent_g/*`、本文件。未修改任何 `r7*`、`r71*`、`sdk/`、
`mods/`、原版资源、Cooked Pak，也未启动游戏。

## 0. 结论摘要

| 项目 | 状态 | 依据 |
| --- | --- | --- |
| 冻结锁未被篡改 | **PASS（静态）** | 锁自身 `fingerprint` 重算一致；`sourceFingerprints` 与 staged 源表逐字节一致 |
| 注册表与锁一致 | **PASS（静态）** | `registry.lockFingerprint` = 锁文档哈希；武器 ordinal/dataRow/selectRow 与锁绑定逐项相等 |
| 所有已注册主武器免费、立即可用 | **PASS（静态）** | `unlockPolicy=default_available`、`researchRequired=false`、`weaponLicense=null` |
| 武器不再有研发存档/许可证/`[研发]` 标签 | **PASS（静态）** | `Player_BP_Child` 源码检查：无 `weapon_player_have` / `gun_owned` 等键；策略层面无相关字段 |
| 配件仍需真实研发 | **PASS（静态）** | 复用原版 `UI_attach_box_main` 事务（`use_ECO_tech` → `save_attach_player_have`），逐配件保留费用/门禁语义 |
| 大弹鼓 row 130 / 5000 | **PASS（静态）** | 与合并表逐字段核对：`attach_type=130`、`attach_need_point=5000`、SMG 弹匣选择器含 130 |
| 更大重手枪继承原版重手枪配件与解锁 | **PASS（静态）** | 复用同一批 `attach_type`（2/27–33），旧存档数组直接生效，不产生第二次购买 |
| PTRD 消音器 / 光学 / 红点 / 短枪管 | **BLOCKED（内容）** | 费用未指定、特效语义未验收、短枪管无引擎槽位；策略准确记录原因 |
| PTRS 独立计划武器（初始 1 发） | **BLOCKED（内容）** | 无冻结绑定；但已推导出可分配槽位（ordinal 12 / `NewEnumerator11` / scale-hand row 12） |
| 4 格选择器上限 | **PASS（静态）** | 逐槽校验 `entries <= 4`；溢出即要求动态扩容，未证明则阻断 |
| 满 4 格后仍可卸下 | **BLOCKED（UX）** | SMG 弹匣选择器 `[7,47,48,130]` 无 `-1` 卸载格；重手枪弹匣 `[2,29,30]` 同样无卸载格 |
| 实机/运行时 | **未运行** | 本 Agent 不启动游戏，不声明任何 gameplay PASS |

策略文档状态：`release.status = BLOCKED`，`releasableResearch = 1`（仅大弹鼓），
`blockedResearch = 7`。这是设计结果，不是实现缺陷。

## 1. 输入与证据链

`load_source_facts()` 只读以下文件，并记录路径与 SHA-256：

| 逻辑键 | 文件 | 优先级 |
| --- | --- | --- |
| `gunEnum` | `00_gun_type` | staged → patched → baseline |
| `gunData` | `Table_gun_data` | patched → baseline |
| `gunSelect` | `Table_gun_select_table` | patched → baseline |
| `gunScale` / `gunHand` | `Table_weapon_actor_3D_Scale` / `Table_weapon_hand_R_location` | staged → patched |
| `attachData` / `attachSelect` | `Table_attach_data` / `Table_attach_select_data` | patched → baseline |
| `player` | `Player_BP_Child` | patched → baseline |

校验内容：

1. 锁 `fingerprint = sha256(canonical(lock 去掉 fingerprint))`。
2. 锁 `sourceFingerprints` 与 `build/ReleaseProbe/R7/main/sources/*.json` 逐项一致
   （本轮实测 5/5 一致）。源文件任意一行被改即 `LOCK_SOURCE_DRIFT`。
3. 每个绑定：enum 成员存在、ordinal 等于 enum 值、select 行存在且 `gun_type` 相同、
   `gunDataRow` 若已合并则 `gun_type` 相同。
4. 注册表：`fingerprint` 可按 `{weapons, attachments}` 重算；`lockFingerprint` 为
   整份锁文档哈希（注意它不是 `lock["fingerprint"]`，两者不同）。
5. 表内 `attach_type == 行名`；`attach_select` 每个 `(gun, slot)` 唯一；
   选择器引用的行都存在。合并表里的空白填充行 104–107 被识别为 `paddingRows`，
   永不当作内容，也永不分配给新配件。
6. 研发入口证据来自 `build/ReleaseProbe/R7/agent_b71/report.json`：
   `attachBox.verify.status == PASS`、`loopEnd == 130`、`arrayLength == 131`。

## 2. 输出契约

`research-policy.json`（`g2.r72.research-policy.v1`）关键字段：

```
schema, policyVersion, generatedBy, claims
inputs{lock, registry, request, sources, uiPlan}
weaponPolicy{defaultUnlockPolicy, weaponResearch, weaponLicense:null, ...}
weapons[]        # 已注册武器 + 计划武器 + 原版宿主
attachments[]    # 新配件 + 继承的原版配件（同一列表便于审计）
compatibility[]  # gun ↔ attachment 的逐条链接与 picker 位置
ui{weaponPicker, attachmentPicker{capacityPerSlot:4, slots[], dynamicExpansion}, researchEntry}
persistence{ownedArray, stateArray, keyRule, weaponOwnedArray:null, ...}
release{status, releasableResearch[], blockedResearch[], uiBlockers[], blockedWeapons[]}
blockers[], warnings[], counts
integrationApi{entryPoint, inputs, outputs, failureMode, failureConditions}
fingerprint        # 内容指纹（不含 inputs / 两个 hash 字段）
artifactFingerprint
```

`fingerprint` 只覆盖策略内容，因此“同一内容、不同来源路径/声明顺序”得到同一指纹；
`artifactFingerprint` 覆盖整份文档，用于产物完整性。

## 3. 武器政策

| stableId | 状态 | 关键事实 |
| --- | --- | --- |
| `g2.large_heavy_pistol` | LOCK_BOUND | ordinal 11 / `NewEnumerator10`；gunDataRow 11 已合并；selectRow 12 |
| `g2.ptrd41` | LOCK_BOUND | ordinal 13 / `NewEnumerator13`；gunDataRow 10；selectRow 11 |
| `g2.ptrs41` | PLANNED_UNBOUND | 无锁绑定；`initialMagazine = 1`；候选槽位 ordinal 12 / `NewEnumerator11` / scale-hand row 12（推导值，不是冻结值） |
| `game.smg_light` | VANILLA_HOST | ordinal 5，仅用于弹鼓兼容性 |
| `game.vanilla.heavy_pistol` | VANILLA_HOST | ordinal 3，继承来源 |

所有武器记录统一带：

- `unlockPolicy = "default_available"`（宿主为 `vanilla_unchanged`）
- `researchRequired = false`
- `weaponLicense = null`、`weaponOwnedSaveArray = null`
- `picker.purchaseButton = false`、`picker.researchLabel = null`

旧注册表里的 `researchLabel: "研发"` 被**丢弃**，不会进入策略文档；
`weaponPolicy.supersededLegacyCode = R71_WEAPON_RESEARCH_UNSUPPORTED` 仅作历史说明。

## 4. 配件政策

### 4.1 大弹鼓（唯一可发布研发项）

- `attachRow = 130`（注册表声明，未重新分配），与合并表核对：
  `attach_type=130`、`attach_need_point=5000.0`、gun=5、slot=magazine。
- `attachRowState = MERGED_PRESENT`；`research.entryStatus = REGISTERED`（130 ≤ loopEnd 130）。
- 效果能力：弹容量 `NewEnumerator24`（+140）、换弹 `NewEnumerator25`（-1.2）。
  二者都是原版已验证的数据通道；`runtimeProven=false`，只声明“数据通道可用”。
- 选择器 `[7,47,48,130]` 恰好 4 项，无 `-1` 卸载格 → `UNEQUIP_CELL_MISSING`
  （仅阻断装备 UX，不阻断研发）。

### 4.2 更大重手枪的继承

- 继承来源：`game.vanilla.heavy_pistol`（ordinal 3）。
- 复用**同一批 attach_type**：2、27、28、29、30、31、32、33（9 行中 8 行在
  原版选择器内；101“标准瞄准器”原本不在选择器，记录 `VANILLA_ROW_NOT_IN_PICKER` 警告后不继承）。
- 每条继承记录：`unlockState = ORIGINAL_STATE_UNCHANGED`、
  `research.newPurchaseRecord = false`、`persistenceKey = attach_type:<row>`。
- 因为行号不变，`weapon_attach_player_have` 中已有的购买记录直接生效，不会二次扣费。
- 合并表的枪 11 选择器行 81–88 与 donor 行 9–16 的数组逐项相同（含 `-1`），
  本适配器只校验，不重写。

### 4.3 PTRD 可选配件

| 类别 | 引擎槽位 | 结果 |
| --- | --- | --- |
| 枪口抑制器 | 6（muzzle） | 分配行 131；噪音=运行时 hook，未验收 → BLOCKED |
| 光学瞄准镜 | 5（optic） | 分配行 132；倍率值未指定 → BLOCKED |
| 红点瞄准镜 | 5（optic） | 分配行 133；散布/后坐力数值未指定 → BLOCKED |
| 削短枪管 | **无** | `engineSlot=null`、`attachRow=null` → `NO_ENGINE_SLOT` |

两个瞄具同属 optic（引擎槽位 5），选择器天然互斥；策略显式记录
`exclusiveGroups.optic = {engineSlot:5, maxEquipped:1}` 并由校验器复核。

> 并行工作中的 Agent I 独立得到同一结论（无原版 barrel 槽位、barrel 变体阻断），
> 并把消音器拆成“音效音量 / AI 侦测”两个能力；本策略更严格，整体按运行时
> hook 处理。两份声明的 stable ID 命名不同（本文件为
> `g2.ptrd41.attach.*`），整合时应以 `build_research_policy(..., request=...)`
> 为接缝做一次显式映射，不要直接混用 ID。

**削短枪管的重要结论**：原版 `MP_weapon_attach_type_Enum` 只有 8 个槽位
（laser/grip/knife/butt/magazine/scope/muzzle/tripod），没有 barrel。把“枪管”
塞进 muzzle 会与消音器互斥，违背需求；塞进 tripod 是语义污染。因此本策略
fail-closed：不分配行、不猜槽位，明确要求“新增 attach_type 枚举成员 + 新选择器列”，
并阻断发布。这是当前引擎数据的真实限制，不是本适配器偷懒。

### 4.4 PTRS 计划武器

- 武器：初始弹容 1 发（`initialMagazine=1`，尚未有 gun_data 行）。
- 配件：弹匣（槽 4）、瞄具（槽 5）、枪托（槽 3）、枪管（无槽位）。
- 全部 `costTech=null`、`entryStatus=DYNAMIC_UI_REGISTRATION_REQUIRED`、目标武器未绑定
  → 每条都 BLOCKED，且不发明价格或增益倍率。
- 阻断项：`WEAPON_NOT_BOUND_TO_LOCK`、`INDEPENDENT_ASSET_RUNTIME_PROOF_MISSING`
  （独立网格/骨架/枪型/子弹事件，见 `docs/R71-Ravenfield-PTRS-Asset-Port.md`）。

## 5. 效果能力模型（为什么不会“用数据行冒充降噪”）

能力记录字段：`mechanism`、`channel`/`dataFields`、`valuesSpecified`、
`requiresRuntimeSemanticProof`、`runtimeProof`、`runtimeProven`、`status`、`releaseBlocking`。

机制只有三种：`data_table`、`runtime_hook`、`unimplemented`。

| 条件 | 结果 |
| --- | --- |
| `mechanism=unimplemented` | `NOT_IMPLEMENTED`，必然阻断 |
| `mechanism=runtime_hook` 且无运行时证据 | `RUNTIME_HOOK_UNPROVEN`，必然阻断 |
| `noise` / `movement_spread` 被声明为 `data_table` | 直接抛 `NOISE_DATA_ROW_REJECTED` / `MOVEMENT_SPREAD_DATA_ROW_REJECTED` |
| 数据通道不在证据表内 | 抛 `CHANNEL_UNKNOWN` |
| 数值未指定 | `VALUES_UNSPECIFIED`，阻断 |
| 通道存在、数值已定、语义不依赖运行时 | `DATA_CHANNEL_STATIC_ONLY`，不阻断但仍 `runtimeProven=false` |

数据通道证据不是硬编码断言：每次构建都在源表里复核这些行仍在使用该通道。

| 通道 | 语义 | 证据行 |
| --- | --- | --- |
| `NewEnumerator0` | spread | 27, 31, 32, 33 |
| `NewEnumerator18` | recoil | 31, 68, 103 |
| `NewEnumerator19` | melee damage | 28 |
| `NewEnumerator24` | magazine capacity | 29, 47 |
| `NewEnumerator25` | reload timer | 29, 30 |
| `NewEnumerator26` | noise | **75（原版狙击消音器，文本写 -80%）** |
| `NewEnumerator27` | effective range | 41, 75 |
| `NewEnumerator28` | damage | 75 |
| `NewEnumerator33` | crit rate | 33 |
| `NewEnumerator35` | crit damage | 66 |

关键判断：原版 75 行确实使用通道 26，但这只证明“数据里有一个噪音通道”，
**不能证明它降低的是音效音量还是 AI 侦测**。因此 PTRD 消音器仍标记
`RUNTIME_HOOK_UNPROVEN`；短枪管也绝不使用全局 spread 通道 0，而要求
`WEAPON_SPREAD_STANCE_MOVEMENT` 运行时入口。

## 6. 动态行分配与确定性

`plan_attachment_rows()`：

1. 已占用的行 = 合并表真实行 ∪ 空白填充行 ∪ 注册表声明的行。
2. 注册表声明的行不重排，只校验：`attach_type`、gun、slot、费用必须与合并表一致。
3. 其余按 stableId 排序，从 `max(已占用)+1` 连续分配。内容声明顺序、Mod 加载顺序、
   表行顺序都不影响结果；测试用固定种子打乱三类顺序后指纹仍相等。
4. 本轮结果：131 抑制器、132 光学、133 红点、134 PTRS 弹匣、135 PTRS 瞄具、
   136 PTRS 枪托；短枪管不分配。
5. 选择器行：PTRD 槽 5 → 行 89、槽 6 → 行 90（新建）；重手枪沿用已合并的 81–88。

约束：代码里没有任何“每个内容固定编号”的常量；唯一被硬校验的现存编号是
弹鼓 130（因为它已在合并表/UI 中存在）。

## 7. 研发 UI 与动态注册

当前证据：`UI_attach_box_main.update_buttom` 循环上界 130、按钮数组 131 项
（R7.1 Agent B Cooked 读回）。据此：

- 行 ≤ 130 → `entryStatus = REGISTERED`（弹鼓）。
- 行 > 130 → `entryStatus = DYNAMIC_UI_REGISTRATION_REQUIRED` +
  `RESEARCH_ENTRY_NOT_REGISTERED` 阻断。也就是说，即使给 PTRD 配件填了价格，
  基础 Mod 也必须先把它注册进研发按钮数组/循环，否则“可研发”是假的。
- 4 格选择器：每槽 `entries <= 4`；超过即 `PICKER_CAPACITY_EXCEEDS_VANILLA_LIMIT`，
  `dynamicExpansion.status = NOT_PROVEN`，阻断。策略不会无证据扩容。
- 满 4 格导致没有 `-1`（卸载格）→ `UNEQUIP_CELL_MISSING`。目前命中两处：
  SMG 弹匣（弹鼓所在）与重手枪弹匣（原版数组本就没有卸载格）。
- 武器选择器：无购买按钮、无研发标签、无拥有状态数组。

## 8. 持久化语义（复用原版，不新增）

`inspect_persistence()` 从 `Player_BP_Child` 字节码复核：

- `weapon_attach_player_have = Array_AddUnique(...)`
- `weapon_attach_state_data = Array_AddUnique(...)`
- 两者都写 `save_s_slot_loco_end`
- `load_attach_player_have` 从 `weapon_attach_state_data` 恢复
- `ECO_tech` 扣费后持久化
- 全文不存在 `weapon_player_have`、`gun_player_have`、`weapon_owned`、`gun_owned`
  （发现即 `WEAPON_SAVE_ARRAY_PRESENT`）

键规则：`attach_type:<row>`。绝不使用 picker 下标、UI 顺序或声明顺序。
继承配件复用同一 row，所以旧存档天然兼容；`newPurchaseRecord=false`。
武器侧没有任何许可证记录（`weaponLicenseRecords = []`）。

## 9. 独立校验器

`scripts/r72_research_policy_validate.py` 只读文件，额外复核：

- 锁指纹、staged 源指纹、产物 manifest 的逐文件 SHA、report 指纹；
- 重复 stableId、重复 attachRow、跨枪行、槽位不符；
- optic 槽位必须为 5、同组最多 1 件、每组只有一个 picker；
- picker 容量、`overflow` 标志、`unEquipCell` 标志、未证明扩容；
- 每个能力 `runtimeProven=false`；`noise`/`movement_spread` 不得是 data row；
- 武器不得有 research/licence/`[研发]`；
- 继承必须来自声明的 donor 且不产生新购买记录。

退出码：`0` PASS，`2` BLOCKED（写 `validation-failed.json`）。

## 10. 集成 API

```python
from scripts.r72_research_policy_sdk import (
    load_lock, load_registrations, load_source_facts,
    default_policy_request, build_research_policy, validate_policy,
    write_policy_artifacts,
)

lock = load_lock()
sources = load_source_facts()
registrations = load_registrations(lock)          # 复用 r7_research_registry
policy = build_research_policy(lock, registrations, sources,
                               default_policy_request())
validate_policy(policy, sources=sources, lock=lock)
write_policy_artifacts(policy, "build/ReleaseProbe/R72/agent_g",
                       request=default_policy_request(), sources=sources)
```

基础 Mod 消费方应读取：

- `policy["weapons"][*]`：解锁策略、ID、picker 标签（不得有购买/研发）。
- `policy["attachments"][*]`：stableId → row、slot、cost、research、能力状态、阻断原因。
- `policy["compatibility"][*]` 与 `policy["ui"]["attachmentPicker"]["slots"]`：
  逐枪逐槽的选择器行与数组，用于生成/校验 `Table_attach_select_data`。
- `policy["persistence"]`：写入/读取必须使用 `attach_type:<row>`。
- `policy["release"]`：未通过时禁止发布内容。

命令行：

```
python scripts/r72_research_policy_sdk.py --out build/ReleaseProbe/R72/agent_g
python scripts/r72_research_policy_validate.py \
  --policy build/ReleaseProbe/R72/agent_g/research-policy.json
```

### 精确失败条件（节选，完整表在 `integrationApi.failureConditions`）

| code | 触发条件 |
| --- | --- |
| `LOCK_FINGERPRINT_MISMATCH` | 锁内容与指纹不一致 |
| `LOCK_SOURCE_DRIFT` | staged 源表与锁的 sourceFingerprints 不一致 |
| `LOCK_BINDING_INCOHERENT` | 绑定 ordinal/成员/选择行互相矛盾 |
| `REGISTRY_LOCK_MISMATCH` | 注册表来自另一份锁 |
| `REGISTRY_LOCK_DRIFT` | 注册武器 ID 与锁绑定不一致 |
| `REGISTERED_ATTACHMENT_UNDECLARED` | 注册配件未出现在政策请求中 |
| `ATTACH_ROW_COLLISION` | 两个配件占用同一行 |
| `ATTACH_ROW_NOT_IN_MERGED_TABLE` | 显式声明的行在合并表中不存在 |
| `CROSS_GUN_ROW` | 配件行属于另一把枪 |
| `ATTACH_SLOT_MISMATCH` | 行槽位与声明/类别不一致 |
| `ATTACH_COST_MISMATCH` | 声明费用与 `attach_need_point` 不同 |
| `NOISE_DATA_ROW_REJECTED` | 试图用数据行实现降噪 |
| `MOVEMENT_SPREAD_DATA_ROW_REJECTED` | 试图用全局 spread 冒充运动散布 |
| `CHANNEL_UNKNOWN` / `FIELD_UNPROVEN` | 引用了未证明的通道/字段 |
| `OPTIC_SLOT_MISMATCH` | 瞄具不在引擎槽位 5 |
| `PICKER_OVERFLOW_UNPROVEN` | 可发布内容需要 >4 项且无扩容证据 |
| `WEAPON_RESEARCH_PRESENT` / `WEAPON_LICENSE_PRESENT` | 武器仍有研发或许可证 |
| `WEAPON_PICKER_RESEARCH_LABEL` | 武器选择器带研发标签 |
| `CAPABILITY_RUNTIME_CLAIM` | 任何能力声称运行时已生效 |
| `POLICY_FINGERPRINT_MISMATCH` | 策略正文被改动 |

## 11. 测试

```
python -m pytest tests/r72_research_policy -q     # 44 passed
python scripts/r72_research_policy_sdk.py --out build/ReleaseProbe/R72/agent_g
python scripts/r72_research_policy_validate.py \
  --policy build/ReleaseProbe/R72/agent_g/research-policy.json
```

覆盖点：

1. 两次构建指纹相同；打乱注册表/请求/表行顺序后内容指纹不变。
2. 武器免费、无许可证、无研发标签、无拥有数组。
3. 重手枪继承 8 行原版配件，`attach_type` 不变、无新购买记录。
4. PTRD 双瞄具同槽互斥；消音器为未验收运行时 hook；短枪管无引擎槽。
5. 降噪/运动散布声明为数据行 → 抛错；未知通道 → 抛错。
6. 弹鼓 130/5000 保持；满 4 格无卸载格 → 阻断装备 UX；研发仍 READY。
7. PTRS 初始 1 发、候选 ordinal 12、全部配件被费用/绑定/UI 入口阻断。
8. 行重复、跨枪、错槽、非法 owner 全部 fail-closed；短枪管不得借用 muzzle 槽位；
   staged 源缺失时拒绝构建（`LOCK_SOURCE_PROOF_UNAVAILABLE`）。
9. 锁篡改、指纹篡改、源表漂移、注册表跨锁全部被捕获。
10. 校验器：manifest 漂移、能力运行时声明、武器研发标签、CLI 退出码。

## 12. 产物

```
build/ReleaseProbe/R72/agent_g/
  research-policy.json      # 策略正文（含 fingerprint / artifactFingerprint）
  policy-request.json       # 本轮内容意图（可替换、可审计）
  report.json               # 摘要、验收表、失败条件、集成 API
  blocked.json              # 逐项阻断与警告
  manifest.json             # 逐文件 SHA
  source-inspection.json    # 锁/源表/分配/继承/选择器/持久化证据
  validation.json           # 独立校验器结果（PASS）
```

## 13. 剩余阻断（发布前必须解决）

1. **PTRD 配件费用**：用户未给数值。填入 `costTech` 前不得发布；当前 `null`。
2. **PTRD 噪音语义**：需在武器枪声/AI 感知代码中找到入口，区分音效音量与 AI 侦测；
   当前 `RUNTIME_HOOK_UNPROVEN`。
3. **PTRD 运动散布**：需在姿态/移动的散布计算入口实现 hook；不得用全局 spread 通道。
4. **短枪管槽位**：需要新增 attach_type 枚举成员与选择器列；当前无引擎槽位。
5. **研发按钮动态注册**：行 131+ 尚无研发按钮；基础 Mod 必须扩展循环/数组并通过
   Cooked 读回证明。
6. **卸载动作**：SMG 弹匣与重手枪弹匣的满 4 格数组没有 `-1`；需要显式卸载动作或
   已证明的动态扩容。
7. **PTRS**：需要锁绑定（候选 ordinal 12 仍须 SDK 分配并冻结）、独立网格/骨架/
   枪型/子弹事件、以及全部配件费用。
8. **实机验收**：本 Agent 未运行游戏。所有结论仅到“构建期静态一致”。

## 14. 明确不声明的事

- 不声明任何武器/配件在游戏中生效。
- 不声明降噪、运动散布、倍率、弹容量增益已实机验证。
- 不声明 Cooked 读回或 Pak 已由本 Agent 生成。
- 不修改、不覆盖 R7 失败构建，不生成新 Pak。
