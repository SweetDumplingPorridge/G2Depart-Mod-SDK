# 02 · Mod 清单、模块契约与加载

> 本页回答：`mod.py` 到底要暴露什么？描述符有哪些硬约束？加载器按什么顺序取值？`OK/PARTIAL/BLOCKED/INVALID` 分别意味着什么？

## 1. 一个 Mod 目录长什么样

```text
mods/example/
  mod.py              # 必需：MOD_ID + register() + descriptor()
  asset_delta.json    # 可选：操作 JSON（没有 operations() 时读取）
  descriptor.json     # 可选：没有 descriptor()/DESCRIPTOR 时读取
```

加载器按目录递归查找 `mod.py`（[`discover_mod_paths`](../../sdk/weapon_extension_sdk.py)），会跳过路径中包含 `__pycache__`、`.git`、`trash` 的目录，并对真实路径去重。

## 2. 描述符（`descriptorVersion: 1`）

描述符是**离线元数据**，不是 `.g2mod` ZIP。字段全集（未知顶层字段直接拒绝，`extensions` 除外）：

| 字段 | 类型 | 必需 | 约束 |
| --- | --- | --- | --- |
| `descriptorVersion` | integer | 是 | 必须 `1` |
| `id` | string | 是 | `^[a-z0-9][a-z0-9._-]{2,127}$`，发布后不可变 |
| `name` | string | 是 | 展示名，1–200 字符 |
| `version` | string | 是 | SemVer 2.0.0 |
| `build` | string | 否 | ≤64 字符，仅人读标签，不参与比较 |
| `description` | string | 否 | ≤4000 字符 |
| `authors` | string[] | 否 | 每项 ≤128 字符 |
| `license` | string | 否 | 缺省表示未知，**不是**公共领域 |
| `target` | object | 是 | 四个子字段都必需，见下 |
| `artifact` | object | 是 | `sha256` 必需；`size` 可选非负整数 |
| `dependencies` | object[] | 否 | `{id, version, kind}`，`kind` 为 `required`/`optional` |
| `incompatibilities` | object[] | 否 | `{id, version, reason?}` |
| `loadAfter` | string[] | 否 | 只对已启用目标生效 |
| `loadBefore` | string[] | 否 | 不能与 `loadAfter` 引用同一 Mod |
| `registrations` | (string \| object)[] | 否 | 逻辑注册 ID；同 Mod 内大小写折叠不可重复 |
| `patches` | object[] | 否 | `set`/`add`/`multiply`/`replace` |
| `exclusiveGroups` | string[] | 否 | 互斥组名 |
| `requiredFeatures` | string[] | 否 | 未知 token 直接拒绝 |
| `extensions` | object | 否 | 必须是有限 JSON 对象 |

### 2.1 `target` 硬约束

```json
"target": {
  "gameId": "g2depart",
  "gameVersion": ">=1.0.52 <1.0.53",
  "engineVersion": "4.27",
  "pakVersion": "V11"
}
```

- `gameId` 必须是 `g2depart`。
- `engineVersion` 必须是 `4.27`，`pakVersion` 必须是 `V11`；其它值报 `TARGET_ENGINE_UNSUPPORTED` / `TARGET_PAK_UNSUPPORTED`。
- `gameVersion` 是受限范围，Profile 的实际版本必须命中，否则 `TARGET_UNSATISFIED`。

### 2.2 版本范围语法

只支持 `*` 或空格分隔的比较器：`==`、`>=`、`>`、`<=`、`<`。例如：

```json
"version": ">=1.2.0 <2.0.0"
```

拒绝 `^`、`~`、`||`、逗号、裸版本。稳定范围默认不包含 prerelease；要依赖 prerelease，范围里必须显式写同核心的 prerelease 比较器。

### 2.3 `artifact.sha256`

- 必须是 64 位小写十六进制。
- 全零占位符被拒绝（`ARTIFACT_HASH_PLACEHOLDER`）。
- 语义是**最终分发产物**的身份，不是描述符 JSON 自己的哈希。
- 本 SDK 不读取、不校验该产物是否存在；它只进入锁与 provenance。

### 2.4 物理容器字段会被拒绝

以下字段属于 `.g2mod` ZIP/Pak 层，离线 SDK 会抛 `PhysicalContainerError`（`PHYSICAL_CONTAINER_FIELD`）：

```text
formatVersion, files, payloads, payload, installScript, pakPath, zipEntries
```

离线描述符用 `artifact.sha256` 表达产物身份；`files[]`/`payloads[]` 的规范见 [G2mod 格式规范草案](../G2mod-格式规范草案.md)。

## 3. `mod.py` 契约

### 3.1 必需项

| 名称 | 必需 | 说明 |
| --- | --- | --- |
| `MOD_ID` | 是 | 字符串，符合稳定 ID 正则；必须等于描述符 `id` |
| `register(registry)` | 强烈建议 | 接收 `frameworks.weapon_framework.WeaponRegistry` |
| `descriptor()` | 建议 | 返回描述符 `dict`；也接受 `make_descriptor()` / `get_descriptor()` |

没有 `register` 不会立刻失败，但模块会被标记为 `PARTIAL`（只有描述符/操作）。

### 3.2 描述符来源优先级

加载器按以下顺序取值（[`load_module`](../../sdk/weapon_extension_sdk.py)）：

1. 可调用 `descriptor()` / `make_descriptor()` / `get_descriptor()`（先无参调用，`TypeError` 时再传 `registry`）；
2. 模块属性 `DESCRIPTOR`；
3. 同目录 `descriptor.json`，其次 `mod.json`；
4. **合成描述符**（仅当 `allow_synthetic_descriptor=True`，默认开启）：
   - `version = "0.0.0"`、`build = "synthetic"`；
   - `id = MOD_ID`；
   - `artifact.sha256 = sha256(mod.py 字节)`；
   - 只会用于离线计划，`descriptor_source = "synthetic"`，模块状态为 `PARTIAL`。

`--strict-descriptors` 会关闭合成描述符；真实发布请使用它。

### 3.3 操作来源优先级

1. `register(registry)` 里调用 `registry.register_asset_operation(...)`（推荐，也最精确）；
2. 可调用 `operations()` / `asset_operations()` / `deltas()` / `get_operations()`；
3. 模块属性 `ASSET_DELTA` 或 `ASSET_DELTA_JSON`；
4. 同目录 `asset_delta.json`，其次 `operations.json`。

返回值可以是列表，也可以是包含 `operations` / `deltas` / `ops` / `patch` 键的对象。`register` 中已经产生操作时，**不会**再调用 `operations()`，避免重复。

### 3.4 模块状态

| 状态 | 判定（代码事实） |
| --- | --- |
| `INVALID` | 文件缺失/导入失败、缺 `MOD_ID`、`register` 抛错、描述符非法、描述符 id 不匹配、操作契约失败、UI 注册失败、`Origin` 注册失败 |
| `BLOCKED` | 存在 `operation_blockers`（例如 `STALE_SOURCE_SHA`、`FULL_REPLACE_UNSUPPORTED`、`PTRS_KIT_RESERVED`、`OPERATION_UNSUPPORTED`） |
| `PARTIAL` | 使用合成描述符；或没有可调用 `register`；或既没有注册操作也没有 `operations()` 返回值 |
| `OK` | 以上都不是 |

`PARTIAL` 不是“通过”，只是“可以进入离线计划”。发布门禁应使用 `--strict-descriptors`；如果是自己调用 API，可再设置 `require_partial=True` 拒绝 PARTIAL（CLI 不暴露该参数）。

### 3.5 provenance

模块加载成功后会记录 `Origin`：

```python
Origin(
    mod=MOD_ID,
    version=descriptor.version.text,
    build=descriptor.build,
    artifact_sha256=descriptor.artifact_sha256,
    descriptor_sha256=descriptor.descriptor_sha256(),
    module_path=str(module_path),
    descriptor_source=descriptor_source,
)
```

锁与报告里的 `provenance` 就是这些字段；不要手工伪造。

## 4. 一个完整的模块骨架

```python
from frameworks.weapon_framework import (
    AssetOperation,
    Weapon,
    UIExtension,
)

MOD_ID = "example.weapon.demo"


def descriptor() -> dict:
    return {
        "descriptorVersion": 1,
        "id": MOD_ID,
        "name": "Example Weapon Demo",
        "version": "0.1.0",
        "build": "demo-1",
        "authors": ["you"],
        "license": "MIT",
        "target": {
            "gameId": "g2depart",
            "gameVersion": ">=1.0.52 <1.0.53",
            "engineVersion": "4.27",
            "pakVersion": "V11",
        },
        "artifact": {"sha256": "a" * 64},  # 换成真实产物 SHA
        "requiredFeatures": ["offline-descriptor.v1", "registrations"],
    }


def register(registry) -> None:
    # Origin 由加载器自动注册；这里不要重复 register_origin。
    registry.register_weapon(
        Weapon(
            id=MOD_ID + ".weapon",
            owner=MOD_ID,
            properties={
                "display_cn": "示例武器",
                "display_en": "Example Weapon",
                "status": "OFFLINE_PLAN",
            },
            category="pistol",
            tags=("pistol", "demo"),
        )
    )

    registry.register_ui_extension(
        UIExtension(
            mod=MOD_ID,
            kind="weapon",
            registration_id="ui.weapon." + MOD_ID,
            weapon_id=MOD_ID + ".weapon",
            display_cn="示例武器",
            display_en="Example Weapon",
            priority=100,
            status="OFFLINE_PLAN",
            detail={"note": "registry-only demo; not playable"},
        )
    )
```

> 这个骨架能通过加载，但**没有**资产操作、网格、动画、分发逻辑或 GUI，因此不是可玩武器。完整可玩武器需要的资产见 [03](03-weapons-and-attachments.md) §7。

## 5. Profile 与解析锁

`resolve_profile(descriptors, profile)` 的行为（[`sdk/platform_sdk.py`](../../sdk/platform_sdk.py)）：

1. 同一 `id` 在同一 Profile 中出现多次 → `DUPLICATE_ACTIVE_ID`；
2. 校验 `target` → `TARGET_UNSATISFIED`；
3. required 依赖缺失/被互斥排除/版本不满足 → `DEPENDENCY_RESOLUTION_FAILED`，并列出全部下游受影响 Mod；
4. 已启用 Mod 命中不兼容声明 → `INCOMPATIBLE_MODS`；
5. 互斥组多成员但没有显式 winner → `EXCLUSIVE_WINNER_REQUIRED`；
6. 依赖/顺序成环 → `ORDER_CYCLE`（`details.cycle` 给出路径）；
7. 注册 ID 跨 Mod 冲突（大小写折叠）→ `REGISTRATION_CONFLICT`；
8. 补丁冲突 → `PATCH_CONFLICT`；
9. 成功时输出确定性 `order`、`edges`、`registrations`、`patches`、`warnings`、`lock`。

锁不变量：

```python
from sdk.platform_sdk import verify_lock_fingerprint
assert verify_lock_fingerprint(plan.lock)
```

指纹算法 `sha256-canonical-json-v1`：UTF-8、键排序、无多余空白、拒绝 NaN/Infinity，覆盖除 `fingerprint` 自身外的全部字段。手改任何字段都会触发 `LOCK_FINGERPRINT_MISMATCH`。

## 6. 常见加载错误速查

| 错误码 | 触发条件 |
| --- | --- |
| `MODULE_MISSING` / `MODULE_IMPORT_FAILED` | 文件不存在或导入异常 |
| `MODULE_MISSING_MOD_ID` / `MODULE_INVALID_MOD_ID` | 缺 `MOD_ID` 或不符合正则 |
| `MODULE_REGISTER_FAILED` | `register()` 抛异常 |
| `MODULE_DESCRIPTOR_ID_MISMATCH` | 描述符 `id` 与 `MOD_ID` 不同 |
| `MODULE_INVALID_DESCRIPTOR` | 描述符校验失败（含物理字段） |
| `MODULE_INVALID_OPERATIONS` | 操作 JSON/返回值非法 |
| `MODULE_INVALID_UI` | `UIExtension` 注册失败 |
| `DUPLICATE_ACTIVE_ID` | Profile 中同一 ID 多个版本 |
| `PROFILE_EMPTY` | 没有描述符 |

详细修复见 [07-troubleshooting.md](07-troubleshooting.md)。