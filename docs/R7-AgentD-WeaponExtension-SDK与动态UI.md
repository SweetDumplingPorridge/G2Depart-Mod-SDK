# R7 Agent D — 武器/配件扩展 SDK、跨 Mod 合并与动态 UI 适配器

日期：2026-11-20。范围：只读原版提取资产、工作区构建产物与离线字节码手术；未部署 Pak、未启动游戏、未调用可变 Editor MCP、未写正式存档或原版 Pak。

## 1. 结论与状态（分开记录，不混写）

| 层次 | 状态 | 证据 |
| --- | --- | --- |
| OFFLINE_PLAN | **PASS** | 3 个独立 Mod 经 `sdk.platform_sdk` 解析（最终 hybrid：B 真实模块 + A/C fixture）；9 个原版资产各输出**唯一一份**合并结果；锁指纹 `36a3f28dd85af93e0948a165c602280198f7299ad36152bd5b101370f2239277` |
| COOKED_STATIC_PASS（中央 UI） | **PASS** | 5 个 UI 资产经 UAssetGUI `fromjson → tojson` 回读；imports、export 数、关键字段、函数字节码一致；2 个新武器行 + 弹鼓选择项 |
| PUBLISHED_GAME_PASS | **未执行** | 没有部署、没有启动 `G2_depart.exe`；本报告不声称任何发布版运行结果 |
| 跨 Agent 真实模块 | **部分并入** | B 的 `g2.large_heavy_pistol` 已可安全合并并进入最终 hybrid 产物；A/C 仍按 §7 的精确原因 BLOCKED，用同 ABI fixture 占位；未改他们任何文件 |

产物：

- 合并/锁/UI 计划/报告：`build/ReleaseProbe/R7/agent_d/merge/`
- 中央 UI JSON 与 Cooked 文件：`build/ReleaseProbe/R7/agent_d/ui/`
- 真实模块诊断：`build/ReleaseProbe/R7/agent_d/merge/module-diagnostics.json`
- 自动化测试：`tests/r7_weapon_framework/`，**70 passed**（`agent_d/r7-tests.log`）；平台回归 **238 passed + 71 subtests**（`agent_d/platform-regression.log`）

## 2. 交付文件

| 文件 | 作用 |
| --- | --- |
| `sdk/weapon_extension_sdk.py` | 插件加载、原版 SHA 基线、确定性合并、冲突拒绝、UI 容量分配、锁 |
| `frameworks/weapon_framework.py` | v0.2 扩展：`Origin`、`AssetOperation`、`UIExtension`、来源/校验/推断 UI 条目；保留 v0.1 全部行为 |
| `scripts/r7_sdk_merge.py` | 中央构建 CLI：发现 Mod → platform_sdk 解析 → 合并 → UI 计划 → 可选 Cook → 报告 |
| `scripts/r7_ui_adapter.py` | 只对“原版一次”做 UAssetAPI JSON 手术：switch case 复用、B6 行克隆、单活 HUD 分支；UAssetGUI 回读验证 |
| `tests/r7_weapon_framework/` | 70 条测试；fixture 三 Mod 与负面/确定性/真实模块诊断 |
| `build/ReleaseProbe/R7/agent_d/` | 全部本 Agent 产物 |

## 3. 插件契约（给 Agent A/B/C）

目录：`mods/<name>/mod.py`。加载器支持真实描述符、`asset_delta.json`、`operations()`，以及注册时直接调用新 API。

```python
MOD_ID = "g2.example"

def descriptor():
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Example",
        "version": "1.0.0",
        "target": {"gameId": "g2depart", "gameVersion": ">=1.0.52 <1.0.53",
                   "engineVersion": "4.27", "pakVersion": "V11"},
        "artifact": {"sha256": "<64 hex>"},
    }

def register(registry):
    # 1) 稳定武器/配件身份（v0.1 兼容）
    registry.register_weapon(Weapon("example.gun", MOD_ID, {...}))
    registry.register_attachment(Attachment("example.att", MOD_ID, "magazine", ("smg",), properties={...}))

    # 2) 原版资产的可合并增量（唯一推荐方式）
    registry.register_asset_operation(AssetOperation(
        mod=MOD_ID, asset="gun_data", op="clone-row", row="11",
        value={"from": "2", "overrides": {"gun_type": {"enum": "00_gun_type::NewEnumerator14"}},
               "enumReplaces": {}},
        source_sha256=registry.source_sha("gun_data"),   # 原版基线，不是产物 SHA
        precondition={"rowAbsent": True},
    ))

    # 3) UI 身份；ID 由中央分配器校验/补齐
    registry.register_ui_extension(UIExtension(
        mod=MOD_ID, kind="weapon", registration_id="ui.example.gun",
        weapon_id="example.gun", display_cn="示例", display_en="Example",
    ))
```

### 3.1 操作词汇（仅这些可合并）

| op | 语义 | 必需 |
| --- | --- | --- |
| `clone-row` | 从原版 donor 行深拷贝并覆盖字段，插入新行 | `row`, `value.from`; `value.overrides` |
| `insert-row` | 插入完整行对象 | `row`, `value` 含 `Name`/`Value` |
| `set-field` | 单字段绝对值 | `row`, `field`, `value` |
| `add-field` / `multiply-field` | 数值相对变更（确定性） | `row`, `field`, 数值 `value`, `merge` |
| `append-array` | 向数组追加元素，保留原顺序 | `row`, `field`, `value`, `merge="append"` |
| `enum-insert` | 在枚举 `_MAX` 前插入并抬升哨兵 | `value.member`, `value.value` |
| `replace-asset` | **禁止用于原版资产** | 仅新内容，当前阶段直接拒绝 |

覆盖值支持：`{"enum": "..."}`、`{"text": "...", "key": "...", "namespace": "..."}`、软类路径字符串（`weapon_class_path`/`attach_actor_class_path`）、`attach_gain_typevalue` 的 `[[枚举, 数值], ...]`。

### 3.2 基线与冲突

- 每个操作必须匹配 `source_sha256 == sha256(原版提取 JSON 原始字节)`；不匹配 → `STALE_SOURCE_SHA`。
- 同一资产、同一行、同一字段：
  - 相同绝对 Set → 去重并保留双方 provenance；
  - 不同绝对 Set → `FIELD_CONFLICT`；
  - 全部 Add/Multiply → 允许，顺序固定为 `base + Σadds, 再 × Πmultiplies`；贡献者按 Mod ID/规范化值排序，结果与输入顺序无关；
  - 绝对 Set 与相对变更混用 → `FIELD_MERGE_CONFLICT`。
- 不同 Mod 插入同一行 → `DUPLICATE_ROW_INSERT`；不做“后 Pak 覆盖”。
- 原版整资产替换 → `FULL_REPLACE_FORBIDDEN`。
- 输出前排序、规范化、补 `NameMap`；每个原版路径只产生一份结果。

## 4. 动态 UI：原版真实约束（不是“无限扩展”）

探测自 `research/PTRD/json` 的实际字节码/控件：

| 资产/函数 | 实际形态 | 可用余量 |
| --- | --- | --- |
| `00_gun_type` | 成员 0–12，哨兵 `00_gun_MAX=13` | 新武器从 13 起；PTRD 固定占用 13 |
| `UI_*get_weapon_number_by_gun_type` | 显式 case 0–12；case 10/11/12 结果为 0 | 3 个空位；PTRD 用 10，剩 11/12 |
| `get_weapon_LOCO_number_by_gun_type` | 显式 case 0–12；10/11/12 为 0 | 同上 |
| `get_gun_type_by_weapon_LOCO_number` | 显式 case 0–10；case 0/1 结果为 0 | **仅 2 个空位**；PTRD 用 0，剩余 1 |
| `UI_weapon_box_child_gun_slot.update_weapon_image/name` | 狙击 case 6、备用 case 12 | **仅 1 个**；PTRD 用 12 |
| 选择行控件 `CanvasPanel_B6` | 6 行（B1–B6），`VerticalBox_88` 6 slot | 克隆可增行；本次计划新增 2 行 |
| 配件分派 `get_attach_enable_info_all_slot` / `get_weapon_attach_map_by_slot_number_and_weapon` | 显式 gun_type 0–12 | **13+ 新枪没有配件 UI 分支** |
| PTRS kit | 行 108；`PTRS_KIT_ENABLED=False`（r28 崩溃） | 永久保留，不启用 |

结论：原版 UI 在不重算 Kismet 跳转偏移的前提下，**最多容纳 2 个新武器**（PTRD + 1），且只有 1 个新武器能进活 HUD。第三个新武器需要重写 `EX_SwitchValue` 的 case/跳转偏移，本阶段不做，按 `UI_SWITCH_CAPACITY_EXHAUSTED` 失败关闭。

### 4.0 配件“研究/选择”链的真实形态

- 四个武器 UI 资产中**没有**独立的“配件研究树”控件；解锁/研究成本由数据字段 `Table_attach_data.attach_need_point` 驱动，选择列表由 `Table_attach_select_data` 的 `weapon_type + attach_type -> attach_number_array` 行驱动。
- `creat_attach_select_child_UI` **没有** gun_type switch：它按当前枪的 8 个槽位循环读取选择行。因此给**已有 gun_type（0–12）**追加配件行 + 在对应选择行数组追加新 ID 是可行的；给 13+ 新枪加配件则会被 `get_attach_enable_info_all_slot` / `get_weapon_attach_map_by_slot_number_and_weapon` 的 0–12 显式 case 挡住。
- 弹鼓的真实 donor 不是 `Table_attach_data` 行 94；它是行 47（gun_type `NewEnumerator4`，attach class `NewEnumerator4`，+35 发、换弹 -30%、成本 1250）。C 的 `attach_data` 行 130 与 `append 130 → 行 29` 可被本合并器适配（测试 `test_real_drum_data_rows_are_adaptable`），其剩余阻塞是**新 BP 资产**与 grip 行缩放。

### 4.1 本次中央 UI 分配（fixture，与真实规则一致）

| Mod | gun_type | gun_data 行 | 选择行 | 前向 case | 反向 case | 控件行 | 活 HUD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `g2.ptrd41` | 13 | 10 | 11 | 10 | 0 | B7 | case 12 |
| `g2.large_heavy_pistol` | 14 | 11 | 12 | 11 | 1 | B8 | **BLOCKED**（无空位） |
| `g2.huge_smg_drum`（fixture） | 目标 5（SMG） | — | — | — | — | — | 配件行 109 → 选择行 29 |

PTRD 的 gun_type 13、选择行 11、配件行 108、case 10/0/12 在分配器中硬保留；任何其他 Mod 复用 → `UI_ID_CONFLICT` / `RESERVED_UI_ID_MISMATCH`。

fixture 弹鼓与真实 C 使用同一个 donor 行 47，推出“目标 5 / 槽 4 / 选择行 29”；最终 hybrid 产物中的 `attach_select` 行 29 追加 109 属于 Drum，行 73–80 属于 B 的新枪。

### 4.2 字节码手术与验证

`scripts/r7_ui_adapter.py` 仅从原版 JSON 出发，每类资产只写一份：

1. 复用已映射为 0 的 case，断言赋值常量为 0，避免重算偏移；
2. 克隆 `CanvasPanel_B6` 子树（对象引用、Slot、Parent、依赖表全部重映射），增加 `Button_B7/B8`、点击处理器、委托绑定、垂直容器高度、`NameMap`；
3. 活 HUD 仅按 PTRD 已验证的 `code[13]/code[25]/code[26]/code[27]` 模式改 1 个分支；
4. 结构校验：`DependsMap` 长度、对象/import 索引范围、`FuncMap`、`Children`、原版 export 名保留；
5. `--cook`：UAssetGUI `fromjson` 生成 `.uasset/.uexp`，再 `tojson` 回读，逐项比较 imports、export 数、关键字段和函数 `ScriptBytecode`。

实测（`build/ReleaseProbe/R7/agent_d/ui/ui-apply-report.json`）：

| UI 资产 | exports | Cooked 大小 | 结果 |
| --- | --- | --- | --- |
| `UI_weapon_box_gun_child_1` | 161 → 195 | 42,152 B | COOKED_STATIC_PASS |
| `UI_weapon_change_gun_child_1` | 161 → 195 | 41,939 B | COOKED_STATIC_PASS |
| `UI_weapon_box_child_gun_slot` | 250 → 250 | 68,474 B | COOKED_STATIC_PASS |
| `UI_main_weapon_box` | 303 → 303 | 83,038 B | COOKED_STATIC_PASS |
| `UI_main_weapon_select` | 527 → 527 | 111,453 B | COOKED_STATIC_PASS |

两个 picker 各 +34 export（2 行 × 17 个克隆对象）；原版 B1–B6 名字与对象均保留；`ComponentDelegateBinding_0` 由 30 → 32 条绑定。

设置/存档菜单未被触碰：本阶段只输出上述 5 条 UI 路径（`ui-apply-report.json` 的 `touchedAssets`），没有 `UI_setting_*`、SaveGame 或菜单地图成员；`UI_main_weapon_select/box` 只改两个映射函数，export 数不变（527/303）。

## 5. 合并结果（hybrid 三 Mod：B 真实 + A/C fixture）

| 资产 | 行 | contributor | 输出 SHA256 前缀 |
| --- | --- | --- | --- |
| `gun_enum` | 枚举 13/14，MAX 15 | PTRD + Heavy | `5d20fc896ac9…` |
| `gun_data` | 9 → 11 | PTRD + Heavy | `e34b592d167c…` |
| `gun_info` | 9 → 11 | PTRD + Heavy | `4f70b701acac…` |
| `gun_select` | 10 → 12 | PTRD + Heavy | `beb3b5e052c9…` |
| `hand_location` | 12 → 14 | PTRD + Heavy | `760295f350d4…` |
| `actor_scale` | 12 → 14 | PTRD + Heavy | `a59e29cb44c7…` |
| `bullet_make` | 9 → 11 | PTRD + Heavy | `035d91165599…` |
| `attach_data` | 107 → 108（行 109） | Drum | `2e878bdd02dc…` |
| `attach_select` | 72 → 80；Drum 行 29 `[7,47,48] → [7,47,48,109]`；Heavy 新增 73–80 | Drum + Heavy | `761000cd2064…` |

原版行逐字段比较保持不变；上述原始 JSON 文件在合并前后 SHA 不变。

## 6. 可复现命令

```powershell
cd D:\G2Depart_ModVersion

# 测试
python -m pytest tests/r7_weapon_framework -q
python -m pytest tests/platform -q

# 中央合并 + UI Cook（fixture ABI 演示）
python scripts\r7_sdk_merge.py --use-fixtures always --apply-ui --cook

# 只读诊断真实跨 Agent 模块（不合并、不写入 Mod 目录）
python scripts\r7_sdk_merge.py --dry-run --use-fixtures never
```

`--apply-ui` 输出只在 `build/ReleaseProbe/R7/agent_d/`；不生成 Pak、不复制到 `tests/PTRDGame` 或正式安装。

## 7. 跨 Agent 真实模块诊断与阻塞（不改他们的文件）

2026-11-20 晚（并发 Agent 仍在写入）读取到的真实模块快照状态：

| Mod | 状态 | 阻塞码 | 具体问题 / 建议 |
| --- | --- | --- | --- |
| `g2.ptrd41`（A） | BLOCKED | `STALE_SOURCE_SHA`, `INSERT_PAYLOAD_MISSING`, `FULL_REPLACE_UNSUPPORTED`, `SOURCE_UNKNOWN` | `asset_operations()` 的 `source_sha256` 取自 r29 **产物** manifest，非原版 JSON 基线；`insert-row` 无完整行 payload；二进制 BP 补丁以 `replace-asset` 声明。建议：改报原版基线 SHA（或省略由中央填入）、选择行/信息行用 `clone-row`、二进制补丁走独立“新资产/变换”通道 |
| `g2.large_heavy_pistol`（B） | **OK（已并入最终 hybrid）** | — | 14 条操作均可合并；gun_type 14、data row 11、select row 12 与分配器一致；行 11 的 damage/range/recoil/delay 已按数据落盘。 |
| `g2.huge_smg_drum`（C） | BLOCKED | `OPERATION_UNSUPPORTED` | `add_cooked_asset`（新 BP 4x 模型）与 `add_grip_row` 不在可合并词汇内；其 `attach_data` 行 130 与 `append 130 → 行 29` 本身可被适配。建议：提供新 BP 的“新资产添加 + 变换”承载通道，或复用 donor BP 并把 4x 模型标为 BLOCKED；grip 行缩放需证明运行时语义 |

这些模块的 UI 条目可作为分配输入，但因为其数据/资产未完整合并，中央器会把它们整体排除（默认 fail-closed），不会生成“半套 UI”。

## 8. 明确 Blockers（本 Agent 不可单方面解决）

1. **二进制/新资产通道**：PTRD 的 `Player_BP_Child`、`Player_BP_AI_friend`、`MP_bp_Weapon_main`、若干 UI 资产与 PTRD/弹鼓新 BP 需要字节级变换。本合并器只接受可校验的行/字段增量；`replace-asset` 被拒绝。需要中央“新资产/变换执行器”并记录输入/输出 SHA。
2. **第三个新武器**：反向 `get_gun_type_by_weapon_LOCO_number` 只有 2 个空位，PTRD 占 1；第三个需重算 Kismet case/跳转偏移，未实现。
3. **活 HUD**：`update_weapon_image/name` 只有 1 个备用 case，PTRD 已占；第二个新武器（更大重型手枪）选择可用、活 HUD 标记 BLOCKED。
4. **新 gun_type 的配件 UI**：原版配件分派只覆盖 0–12；13+ 新枪的配件研究/选择不会出现，除非重写对应 switch（高风险，未做）。
5. **发布版运行**：没有部署/启动；任何“游戏内可选/可开火”的断言必须由主控做真实运行回归，不能由本报告替代。

## 9. 下一步（可执行）

- A：把 `asset_operations()` 的 `source_sha256` 改为原版基线（`registry.source_sha(...)`），行插入改用 `clone-row`，二进制补丁提供独立 transform 入口。
- B：已完成并通过 hybrid 合并（14/11/12）；后续只需补做真实游戏回归，不建议再改 ID。
- C：将新 BP 作为“新资产 op”接入中央器；若暂不能，先只提交 `attach_data` 行 + 选择数组追加，并把 4x 模型、grip 缩放标为 BLOCKED。
- 中央：如需 >2 新武器，单独实现 Kismet `EX_SwitchValue` 偏移重算并用 UAssetGUI 回读/真机验证；不要放宽 `UI_SWITCH_CAPACITY_EXHAUSTED`。
- 主控：用 `agent_d/ui/cooked` 的 5 个 UI 资产与 `agent_d/merge/merged` 的 9 个数据资产，在隔离游戏做一次真实菜单/选择/进入对局回归，之后才可改状态为 `PUBLISHED_GAME_PASS`。

## 10. 非目标/不声称

- 不声称运行时注册表、热加载、AssetRegistry 扩展可用。
- 不声称原版 15 GB Pak 被修改或重打包。
- 不声称三个真实 Mod 已同时可用；fixture 只证明 SDK/合并/UI 手术管线。
- 不声称 `COOKED_STATIC_PASS` 等于发布版功能通过。
