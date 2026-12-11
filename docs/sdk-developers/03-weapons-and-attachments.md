# 03 · 武器、配件与资产操作

> 本页只讲**构建期声明**：你注册什么、中央合并器如何验证、为什么某些“看起来能写”的操作会被失败关闭。
> 运行期装配（生成 Pak、让游戏加载）不在这里，也不在本 SDK 内。

## 1. 四个真实数据结构

全部来自 [`frameworks/weapon_framework.py`](../../frameworks/weapon_framework.py)。字段名就是构造参数名，没有别名魔法。

### 1.1 `Weapon`

```python
Weapon(
    id="example.weapon",
    owner="example.mod",
    properties={"display_cn": "示例", "display_en": "Example", "status": "OFFLINE_PLAN"},
    category="pistol",
    tags=("pistol", "demo"),
)
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | str | 稳定 ID，必须符合 `^[a-z0-9][a-z0-9._-]{2,127}$` |
| `owner` | str | 拥有者 Mod ID，同样受稳定 ID 正则约束 |
| `properties` | dict | 自由键值；`slots` 用于配件兼容性；`display_cn/en`、`gun_type`、`data_row`、`select_row` 等会被 UI 推断读取 |
| `category` | str | 默认 `"unknown"` |
| `tags` | tuple[str, ...] | 默认空；配件 `supports/excludes` 与它做集合交集 |

### 1.2 `Attachment`

```python
Attachment(
    id="example.attach.mag",
    owner="example.mod",
    slot="magazine",
    supports=("smg",),
    excludes=(),
    properties={"attachRow": 130},
)
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` / `owner` | str | 稳定 ID |
| `slot` | str | 语义槽位，例如 `magazine`、`muzzle`、`optic` |
| `supports` | tuple[str, ...] | 必须与武器 `tags` 有交集（空元组表示不限制） |
| `excludes` | tuple[str, ...] | 与武器 `tags` 有交集则不兼容 |
| `properties` | dict | 自由键值 |

兼容性判断由 `registry.compatible(weapon_id, attachment_id)` 完成：

- 配件 `slot` 必须出现在武器 `properties["slots"]`；
- `supports` 非空时，必须与武器 `tags` 有交集；
- `excludes` 不能与武器 `tags` 有交集。

### 1.3 `UIExtension`

```python
UIExtension(
    mod="example.mod",
    kind="weapon",                     # 或 "attachment"
    registration_id="ui.weapon.example",
    weapon_id="example.weapon",        # kind="weapon" 时必需
    attachment_id=None,                # kind="attachment" 时必需
    display_cn="示例",
    display_en="Example",
    gun_type=None,                     # 不要硬编码；见 §6
    data_row=None,
    select_row=None,
    slot=None,
    target_gun_type=None,
    attach_row=None,
    priority=0,
    status="OFFLINE_PLAN",
    detail={},
)
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `mod` / `registration_id` | str | 稳定 ID |
| `kind` | str | `weapon` 或 `attachment` |
| `weapon_id` / `attachment_id` | str \| None | 按 `kind` 必需 |
| `display_cn` / `display_en` | str | 展示文案 |
| `gun_type` / `data_row` / `select_row` / `slot` / `target_gun_type` / `attach_row` | int \| None | 非负整数；`None` 表示交给中央分配器 |
| `priority` | int | 分配排序用；越小越先 |
| `status` | str | `OFFLINE_PLAN` / `COOKED_STATIC_PASS` / `PUBLISHED_GAME_PASS` / `BLOCKED` |
| `detail` | dict | 自由附加信息；`widget_row`、`category` 等会被读取 |

同一 `kind` 下同一 `weapon_id`/`attachment_id` 重复，或同一 Mod 内同一 `registration_id` 重复，都会抛 `WeaponError`。

### 1.4 `AssetOperation`

```python
AssetOperation(
    mod="example.mod",
    asset="gun_data",                  # 逻辑键或完整 cooked 包路径
    op="clone-row",
    row="21",
    field=None,
    value={"from": "6", "overrides": {"gun_damage": 600.0}},
    source_sha256=None,                # 原版 JSON 基线 SHA；见 §3
    merge="exclusive",
    precondition={"rowAbsent": True},
    origin="module",
    status="OFFLINE_PLAN",
    detail={},
)
```

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `mod` | str | 拥有者；不允许操作他人 Mod |
| `asset` | str | 逻辑键（`gun_data`、`attach_data`…）或完整路径 |
| `op` | str | 见 §2 词汇表 |
| `row` / `field` | str \| None | 行/字段目标 |
| `value` | Any | 操作载荷 |
| `source_sha256` | str \| None | 必须是**原版提取 JSON** 的 SHA-256 |
| `merge` | str | `exclusive` / `identical` / `add` / `multiply` / `append` |
| `precondition` | dict | `rowAbsent` / `rowPresent` / `absent` / `equals` / `notEquals` |
| `origin` | str | 默认 `"module"`；中央分配器用 `"ui-allocator"` |
| `status` | str | 生命周期状态 |
| `detail` | dict | 备注、`after`（插入锚点）等 |

`register_asset_operation` 会立即做结构校验：`op` 必须在 `ASSET_OPERATIONS` 中，`merge` 必须在 `MERGE_SEMANTICS` 中，`insert-row`/`clone-row` 必须有 `row`，字段操作必须有 `row + field`，`add-field` 必须 `merge="add"`，`multiply-field` 必须 `merge="multiply"`，`append-array` 必须 `merge="append"`，`clone-row.value` 必须是含 `from` 的对象，`enum-insert.value` 必须是含 `member/value` 的对象。同一 Mod 对同一 `(asset, row, field, op)` 重复注册：完全相同则去重，不同则抛冲突。

## 2. 可合并操作词汇

| op | 语义 | 必需 | 备注 |
| --- | --- | --- | --- |
| `clone-row` | 深拷贝原版 donor 行，覆盖字段后插入新行 | `row`、`value.from` | 最安全的新增行方式 |
| `insert-row` | 插入完整行对象 | `row`、`value` 含 `Name`/`Value` | 载荷不完整会 `INSERT_PAYLOAD_MISSING` |
| `set-field` | 单字段绝对值 | `row`、`field`、`value` | 多个不同 Set → `FIELD_CONFLICT` |
| `add-field` | 数值增量 | `row`、`field`、数值 `value`、`merge="add"` | 原值必须可加 |
| `multiply-field` | 数值倍率 | `row`、`field`、数值 `value`、`merge="multiply"` | 原值必须可乘 |
| `append-array` | 向数组追加元素 | `row`、`field`、`value`、`merge="append"` | 不能与其它语义混用 |
| `enum-insert` | 在枚举哨兵前插入成员并抬升哨兵 | `value.member`、`value.value` | 值必须 ≥ 当前哨兵，不能重复 |
| `replace-asset` | 整资产替换 | — | **对原版资产一律拒绝**（`FULL_REPLACE_FORBIDDEN`）；新资产通道本阶段也不开放 |

加载器还接受一批别名（`set` → `set-field`、`add` → `add-field`、`clone` → `clone-row`、`add_table_row` → `clone-row`、`append_attach_number_array` → `append-array` 等）。以下操作**不在**可合并词汇内，会被 `OPERATION_UNSUPPORTED` 拒绝：

```text
replace-row, set-vector3, add-grip-row, add-cooked-asset
```

## 3. `source_sha256` 到底是什么

它必须是**原版提取 JSON 文件字节**的 SHA-256：

```text
research/PTRD/json/Table_gun_data.json
```

不是：

- 不是 `.uasset` / `.uexp` 的 SHA；
- 不是最终 Pak 成员的 SHA；
- 不是合并后产物的 SHA。

加载器在 `load_module` 时会自动给 registry 挂上 resolver，因此模块内部可以写：

```python
registry.register_asset_operation(
    AssetOperation(
        mod=MOD_ID,
        asset="gun_data",
        op="clone-row",
        row="21",
        value={"from": "6", "overrides": {"gun_damage": 600.0}},
        source_sha256=registry.source_sha("gun_data"),
        precondition={"rowAbsent": True},
    )
)
```

`registry.source_sha(asset)` 只在**已挂 resolver** 时可用；独立单元测试里要先：

```python
from sdk.weapon_extension_sdk import OriginalAssets

provider = OriginalAssets("research/PTRD/json")
registry.set_source_sha_resolver(provider.sha_resolver)
```

如果省略 `source_sha256`，加载器会用原版基线补齐并记一条警告；但显式声明更可审计。

> 现场反例：`mods/ptrd_sdk/mod.py` 的 `asset_operations()` 使用的是 r29 **Pak 产物** manifest 的 SHA，因此被诊断为 `STALE_SOURCE_SHA`（见 [R7 Agent D 报告](../R7-AgentD-WeaponExtension-SDK与动态UI.md) §7）。正确做法是改用 `registry.source_sha(...)` 或省略让中央填基线。

## 4. 合并规则与失败关闭

- 每个操作先比对 `source_sha256 == sha256(原版 JSON 字节)`；不一致 → `STALE_SOURCE_SHA`。
- 同一资产、同一行、同一字段：
  - 相同绝对 Set → 去重并保留全部 contributor；
  - 不同绝对 Set → `FIELD_CONFLICT`；
  - 全 Add / 全 Multiply → 允许；混合时固定 `base + Σadds`，再 `× Πmultiplies`，与输入顺序无关；
  - 绝对与相对混用 → `FIELD_MERGE_CONFLICT`；
  - `append` 不能与其它语义混用；重复数组元素 → `DUPLICATE_ARRAY_ITEM`。
- 两个 Mod 插入同一行 → `DUPLICATE_ROW_INSERT`；不做“后 Pak 覆盖”。
- 原版整资产替换 → `FULL_REPLACE_FORBIDDEN`。
- 最终每个原版资产路径只产生**一份**合并结果；输出前排序、规范化、补 `NameMap`。
- 前置条件在写入前检查：`rowAbsent`、`rowPresent`、`absent`、`equals`、`notEquals`；不满足 → `PRECONDITION_FAILED`。

## 5. clone-row 可复现证明

下面这段代码不依赖游戏、不依赖 Pak，只用一个最小 DataTable JSON 证明“深拷贝 donor + 覆盖字段 + 插入新行”确实发生：

```python
import hashlib
import json
import tempfile
from pathlib import Path

from frameworks.weapon_framework import AssetOperation
from sdk.weapon_extension_sdk import OriginalAssets, merge_asset_operations

table = {
    "Exports": [{
        "ObjectName": "Table_gun_data",
        "Table": {"Data": [
            {"Name": "6", "Value": [
                {"Name": "gun_damage", "Value": 100.0},
                {"Name": "gun_name", "Value": "Donor"},
            ]},
        ]},
    }],
    "NameMap": [],
}

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "Table_gun_data.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    baseline = hashlib.sha256(path.read_bytes()).hexdigest()

    provider = OriginalAssets(tmp)
    merged = merge_asset_operations(provider, [AssetOperation(
        mod="sdk.demo.rowproof",
        asset="gun_data",
        op="clone-row",
        row="21",
        value={"from": "6", "overrides": {"gun_damage": 600.0}},
        source_sha256=baseline,
        merge="exclusive",
    )])

    rows = merged[0].json["Exports"][0]["Table"]["Data"]
    assert [row["Name"] for row in rows] == ["6", "21"]
    damage = next(prop for prop in rows[1]["Value"] if prop["Name"] == "gun_damage")
    assert damage["Value"] == 600.0
```

证明点：

1. 原行 `6` 保留；
2. 新行 `21` 是 donor 的深拷贝；
3. 只覆盖声明字段 `gun_damage`；
4. 未被覆盖的字段（如 `gun_name`）保持 donor 值；
5. `output_sha256` 由合并后的规范 JSON 决定。

真实资产里的字段名可能带后缀，例如 `shooting_mode_auto?` 或 `gun_damage_12_AB12CD…`；合并器先精确匹配，再按 `^字段名_\d+_` 匹配唯一后缀。匹配到 0 个或多个都会报 `SOURCE_FIELD_MISSING`。

## 6. UI 分配：只声明，不抢号

- `UIExtension` 里 `gun_type`/`data_row`/`select_row`/`attach_row` 留 `None`，由中央分配器根据原版字节码与已占用集合分配。
- 硬编码编号会触发 `UI_ID_CONFLICT`、`ORIGINAL_UI_ID`、`RESERVED_UI_ID_MISMATCH`。
- 当前 SDK 保留表（[`RESERVED`](../../sdk/weapon_extension_sdk.py)）：

```text
mod=g2.ptrd41, gun_type=13, data_row=10, select_row=11,
forward_case=10, inverse_case=0, widget_row=7, live_case=12,
attach_row=108, attach_select_rows=73..80
```

- 原版容量（见 [R7 Agent D 报告](../R7-AgentD-WeaponExtension-SDK与动态UI.md) §4）：
  - 正向 switch 空格 10/11/12 → 最多 3 个，PTRD 占 10；
  - 反向 switch 空格 0/1 → 最多 2 个，PTRD 占 0；
  - 活 HUD 只有 1 个备用 case 12，PTRD 已占；
  - 因此不重算 Kismet 偏移的前提下，**最多 2 个新武器**，且只有 **1 个**能进活 HUD。
- 13+ 新枪没有原版配件 UI 分支（`get_attach_enable_info_all_slot` 等只覆盖 0–12）。给新 gun_type 加配件 UI 需要重写 switch，本阶段不做。

## 7. 注册不能造出“完整武器”

注册只能声明**身份、数据与 UI 意图**。一个真正可玩的武器至少还需要：

- cooked 网格/材质/骨骼/动画；
- 武器 Actor 蓝图与开火/换弹/分发逻辑；
- 枪型枚举、`Table_gun_data`/`Table_gun_select_table` 行、图标、HUD 分支；
- 菜单选择与装备链路。

其中二进制蓝图与新资产在当前合并器里是**失败关闭**的：`replace-asset` 对原版资产被拒绝，`add-cooked-asset` 不在可合并词汇内。中央“新资产/变换执行器”仍是一个明确 blocker（见 [R7 Agent D 报告](../R7-AgentD-WeaponExtension-SDK与动态UI.md) §8）。

因此：

- 示例 Mod 只做**离线注册演示**，状态止于 `OFFLINE_PLAN`。
- PTRD-41 的“完整强度”来自其**独立 Pak 支线** r4–r29 的历史证据；迁移到中央 SDK 合并路径后**没有**运行证据，`RUNTIME_STATUS = "blocked"`。
- 更大重型手枪继承原版重型手枪的配件行（2、27–33；101 不在原版选择器内，记录警告），不重复购买；其“无限默认备弹”在数据层仍是 `BLOCKED`（没有每武器无限备弹字段，备弹上限被钳制在 10000）。
- PTRS-41 是 `PLANNED_UNBOUND`，初始弹容 1 发；没有冻结绑定与独立资产，不能当可玩武器。

## 8. 一个 Mod 的推荐结构

```text
mods/example/
  mod.py              # MOD_ID / register() / descriptor()
  asset_delta.json    # 可选：与 operations() 二选一
```

`register()` 里建议顺序：

1. `register_weapon` / `register_attachment`（身份与属性）；
2. `register_asset_operation`（每项都带 `source_sha256` 与 `precondition`）；
3. `register_ui_extension`（不要硬编码最终编号）；
4. `register_behavior`（如实标注 `static-verified` / `runtime-verified` / `blocked` / `hypothesis`）；
5. `register_change`（仅用于旧 v0.1 的字段补丁模型；新 Mod 优先用 `AssetOperation`）。

`Origin` 由加载器自动注册；不要在模块里重复 `register_origin`，否则会 `Duplicate Origin`。