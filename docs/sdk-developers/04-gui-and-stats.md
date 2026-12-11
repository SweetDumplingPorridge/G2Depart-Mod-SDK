# 04 · GUI、数值与研发政策

> 结论先行：**内容 Mod 只声明，SDK/中央编译器负责构建与校验。**
> 当前 GUI 展示契约仍是 v1（`UIExtension` 的几个字段）；完整 GUI v2 仍在 Agent J 手中，状态是 **proposed / experimental**，不能当作已实现能力。

## 1. 职责边界

| 角色 | 负责 | 不负责 |
| --- | --- | --- |
| 内容 Mod | 稳定 ID、图标/预览资源路径、中英文文案、类别、数值来源、配件兼容性、显示规则 | 覆盖原版通用 UI、抢最终行号、自己算信息条 |
| SDK | 注册、动态控件构建、从表读取属性、事件绑定、图标/悬停/装备态/HUD、存档兼容、验证 | 发明数值、伪造运行时来源 |
| 中央编译器 | 唯一合并资产、UI 分配、Cooked 回读、失败关闭 | 部署、启动游戏 |

## 2. 当前 v1 能声明什么

`UIExtension` 的实际字段（见 [03](03-weapons-and-attachments.md) §1.3）：

- `display_cn` / `display_en`
- `gun_type` / `data_row` / `select_row`（建议留 `None`）
- `slot` / `target_gun_type` / `attach_row`（配件）
- `priority`
- `status`
- `detail`（自由字典）

`Weapon.properties` 会被 `inferred_ui_extensions()` 读取，用于推断展示名、`gun_type`、`data_row`、`select_row`、`slot_index`、`target_gun_type`、`attach_row` 等。它**不是**一个已经验证过的完整 GUI 属性模型。

## 3. GUI v2 展示契约（proposed，未最终）

[R7.2 武器 GUI 一致性契约](../R72-Weapon-GUI-Parity-Contract.md) 建议了 `g2.weapon.gui.v2` 的字段。以下内容**尚未定稿**，只用于说明方向，不要在发布文档里声称已支持：

- 身份：`weaponId` / `modId` / 冻结锁 / `gunDataRow` / `gunInfoRow` / `gunSelectRow`；初始 `alwaysAvailable`，但资源/编译坏时失败关闭。
- 多语言：`display_cn` / `display_en` / `description_cn` / `description_en` / `category`。
- 媒体：`weaponIcon` / `slotIcon` / `infoIllustration` / `previewActor` / `previewTransform` / `fallback`；每条路径都要能在 cooked 引用中解析。
- 属性：`primaryStats` 来自 `Table_gun_data`，`visualStats` 来自 `Table_gun_info_table`，`attachmentEffects` 与运行时状态分开。
- 交互：hover info、打开信息、选择、确认/取消、装备标记、槽位图标、预览、HUD、存档/重载，**都由 SDK 统一绑定**到原版等效逻辑。
- 溯源：每个显示字段带 `dataSource`（游戏表 / Mod 资源 / 引擎 runtime / 推导）与验证状态；没有运行时来源时明确 `BLOCKED_RUNTIME_STAT_SOURCE`。

在 Agent J 完成并通过主控验收前，任何“GUI v2 已可用”的说法都不成立。

## 4. 数值从哪里来，哪些不能编

### 4.1 `Table_gun_data`：原始玩法数值

已查实的字段（[R7.2 GUI 契约](../R72-Weapon-GUI-Parity-Contract.md)）：

```text
damage, shooting_delay, shooting_spread,
shooting_recoil_up / shooting_recoil_left / shooting_recoil_right,
shooting_range（厘米）, reload_time,
ammo_max / ammo_current / ammo_pack,
gun_image, gun_name, gun_text, weapon_class_path, 装备槽
```

这些是**绝对玩法值**。修改时用 `set-field` / `add-field` / `multiply-field`，并保留原版基线 SHA。

### 4.2 `Table_gun_info_table`：可视化通道，不是伤害

该表是 8 个 `MP_weapon_info_table_Enum` 的可视化值（`NewEnumerator0..7`）。例如原版重型手枪行约为：

```text
[1, 0.40, 0.22, 0.14, 1, 0.5, 0.71, 0.5]
```

这些值是 **GUI 显示比例/通道**，不能直接当作伤害、射程或后坐力。具体标签与归一化公式必须从 UI 运行链验证；**不要自行线性推断**。未知时状态是 `BLOCKED_STAT_SOURCE`，宁可不显示，也不要填虚构数字。

### 4.3 图标与预览

- `gun_image` 在 Cooked 内可能是 `ImportIndex`，不是可随意改写的普通数值。
- Mod 应声明可解析的 SoftObjectPath；SDK 负责解析 Import/Dependency。
- 图标缺失不能“假装成功”：必须失败关闭。
- `NewEnumeratorN` 末尾的 `N` 不一定是真实 gun_type ordinal；以实际枚举与锁为准。

### 4.4 多语言与介绍

- 枪械显示名在 `Table_gun_select_table`（中英文）。
- 介绍/信息在 `Table_gun_info_table` 与 `gun_text`。
- 新武器必须自己提供文案；不要复用原版狙击枪的介绍来冒充 PTRD。

## 5. 研发与解锁政策（当前用户约束）

这些是**设计约束**，不是“已经在游戏里验证”：

1. **所有正常注册的主武器初始解锁、立即可用。** 没有武器研发入口、没有购买许可证、没有 `weapon-own` 存档数组。
2. **只有配件需要真实研发**：费用确认、技术点扣除、重复购买禁止、获得标记、存档恢复、研发前禁止装备、研发后可装备、可卸载。
3. 失败/缺资源的武器仍须构建器拒绝，不能显示为可玩。
4. 行号/ordinal/picker/控件由 SDK 程序化分配并加锁；内容 Mod 不得硬编码最终编号。
5. 未实现的特效**绝不能**在 UI 显示为正常生效。

策略层输出字段（[`r72_research_policy_sdk.py`](../../scripts/r72_research_policy_sdk.py)）：

```text
unlockPolicy = "default_available"
researchRequired = false
weaponLicense = null
weaponOwnedSaveArray = null
picker.purchaseButton = false
picker.researchLabel = null
```

旧注册表里的 `researchLabel: "研发"` 会被丢弃，不进入策略文档。

## 6. 研发 UI 的真实容量

| 项 | 原版事实 | 当前证据 |
| --- | --- | --- |
| 研发按钮数组 | 104 项（`VANILLA_ATTACH_ARRAY_LEN = 104`），循环上界 103 | `r72_research_ui_schema.py` |
| R7.1 已合并读回 | 循环上界 130、数组 131 | [R7.2 政策 SDK 报告](../R72-AgentG-PolicySDK.md) §7 |
| 配件选择器 | 每槽 **4** 格（`PICKER_CAPACITY = 4`） | 同上 |
| 卸载格 | 原版 SMG 弹匣 `[7,47,48,130]` 与重手枪弹匣 `[2,29,30]` 满格且**没有 `-1`** | 同上 §4.1 |
| 动态扩容 | 未证明（`dynamicExpansion.status = NOT_PROVEN`） | 同上 §7 |

因此：

- 新配件行超出当前已注册的按钮数组上界 → `RESEARCH_ENTRY_NOT_REGISTERED` + `DYNAMIC_UI_REGISTRATION_REQUIRED`，即使填了价格也不能发布。
- 选择器超过 4 项且没有扩容证据 → `PICKER_CAPACITY_EXCEEDS_VANILLA_LIMIT`。
- 满 4 格没有卸载格 → `UNEQUIP_CELL_MISSING`（阻断装备 UX，不阻断研发本身）。

UI Schema 的 `plan_selector_options()` 会**始终为每页保留一个 eject 格**；但原版数组本身没有 `-1` 时，模型会如实报告缺口，而不是假装能卸载。

## 7. 槽位与配件能力

内容类别 → 原版引擎槽位（[`CATEGORY_ENGINE_SLOT`](../../scripts/r72_research_policy_sdk.py)）：

| 类别 | 引擎槽位 |
| --- | --- |
| `laser` | 0 |
| `grip` | 1 |
| `knife` | 2 |
| `butt` / `stock` | 3 |
| `magazine` | 4 |
| `optic` / `scope` | 5 |
| `muzzle` | 6 |
| `tripod` | 7 |
| `barrel` | **无**（`None`） |

- 两个瞄具同属 optic（槽 5），天然互斥：`EXCLUSIVE_GROUPS = {"optic": {"engineSlot": 5, "maxEquipped": 1}}`。
- 原版 `MP_weapon_attach_type_Enum` 只有 8 个槽位，**没有 barrel**。把“短枪管”塞进 muzzle 会与消音器互斥，塞进 tripod 是语义污染；因此策略失败关闭，要求新增枚举成员与选择器列。
- 降噪（noise）与运动散布（movement_spread）只能通过 **runtime hook**：
  - `WEAPON_NOISE_AI_PERCEPTION`
  - `WEAPON_SPREAD_STANCE_MOVEMENT`
  - 把它们声明为 `data_table` 会直接抛 `NOISE_DATA_ROW_REJECTED` / `MOVEMENT_SPREAD_DATA_ROW_REJECTED`。
- 原版狙击消音器行 75 确实使用了 noise 通道 26，但这只证明“数据里有一个噪音通道”，**不能证明**它降低的是音效音量还是 AI 侦测。因此 PTRD 消音器仍是 `RUNTIME_HOOK_UNPROVEN`。

## 8. 当前内容的具体状态

| 内容 | 状态 | 事实 |
| --- | --- | --- |
| 更大重型手枪 `g2.large_heavy_pistol` | 数据/缩放已 Cooked；运行 BLOCKED | 继承原版重手枪配件行 2、27–33（101 不在选择器，警告不继承）；无每武器无限备弹字段，备弹上限钳制在 10000 |
| PTRD-41 `g2.ptrd41` | 基础完整（按设计）；中央合并路径未运行 | 单发、弹药、伤害、换弹行为来自独立 Pak 支线；四个选配（消音器/光学/红点/短枪管）费用未指定 → 阻断 |
| PTRS-41 `g2.ptrs41` | `PLANNED_UNBOUND` | 初始 1 发；弹匣/瞄具/枪托/枪管全部未绑定，费用未指定；需要独立模型/骨骼/枪型/子弹事件 |
| 超大弹鼓 `g2.huge_smg_drum` | 研发可发布项（唯一） | attach row 130、费用 5000、容量 +140、换弹 -1.20；选择器满 4 格无卸载格 |

**不要发明**：配件费用、倍率、信息条公式、AI 噪音支持。缺省就是缺省，状态写 `BLOCKED`，不要用 0 或 1 占位。

## 9. 持久化语义（复用原版）

策略适配器从 `Player_BP_Child` 字节码复核到：

```text
weapon_attach_player_have = Array_AddUnique(...)
weapon_attach_state_data   = Array_AddUnique(...)
两者都写 save_s_slot_loco_end
load_attach_player_have 从 weapon_attach_state_data 恢复
ECO_tech 扣费后持久化
```

- 键规则：`attach_type:<row>`；绝不使用 picker 下标或 UI 顺序。
- 全文不存在 `weapon_player_have`、`gun_player_have`、`weapon_owned`、`gun_owned`；发现即 `WEAPON_SAVE_ARRAY_PRESENT`。
- 继承配件复用同一 row，旧存档天然兼容，`newPurchaseRecord = false`。

## 10. 已知 GUI 缺陷（静态证据）

[R7.2 GUI 契约](../R72-Weapon-GUI-Parity-Contract.md) 的复核结论：

- `UI_weapon_box_gun_child_1` 与 `UI_weapon_change_gun_child_1`：原版 161 exports、6 个 `Button_info_1..6`、12 条悬停处理器；R7 补丁 195 exports、8 个 `Button_info_1..8`，但悬停处理器**仍只有 12 条**。
- 新增 `Button_info_7/8` 的 `Visibility` 为 `Collapsed`。
- `UI_weapon_child_gun_slot` 在补丁输出中缺失同名文件。
- export 数不变（303/527/250）**不等于**新增武器分支正确；必须逐函数验证。

这些是可复现的静态缺陷，不是主观观感。修复后仍需人工 GUI 验收，不能只靠 Cooked 回读。