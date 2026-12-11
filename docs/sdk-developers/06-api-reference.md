# 06 · API 参考

> 只列本目录实际依赖的公开/稳定接口。所有路径相对于仓库根。
> 签名以源码为准；本页不重复实现细节，只给字段、参数、返回与错误。

## 1. `sdk.platform_sdk`

文件：[`sdk/platform_sdk.py`](../../sdk/platform_sdk.py)

### 1.1 常量

| 名称 | 值 |
| --- | --- |
| `DESCRIPTOR_VERSION` | `1` |
| `LOCK_VERSION` | `1` |
| `LOCK_FINGERPRINT_ALGORITHM` | `"sha256-canonical-json-v1"` |
| `SUPPORTED_ENGINE_VERSION` | `"4.27"` |
| `SUPPORTED_PAK_VERSION` | `"V11"` |
| `SUPPORTED_GAME_ID` | `"g2depart"` |
| `MAX_DESCRIPTOR_BYTES` | `1_000_000` |
| `MAX_JSON_DEPTH` | `32` |
| `SUPPORTED_FEATURES` | `offline-descriptor.v1`, `semver-ranges`, `dependencies`, `exclusive-groups`, `registrations`, `patches` |
| `DESCRIPTOR_FIELDS` | 见 [02](02-mod-manifest-and-loading.md) §2 |
| `PHYSICAL_CONTAINER_FIELDS` | `formatVersion`, `files`, `payloads`, `payload`, `installScript`, `pakPath`, `zipEntries` |

### 1.2 值对象

```text
Profile(
    profile_id: str = "default",
    game_id: str = "g2depart",
    game_version: str = "1.0.52",
    preferred_order: tuple[str, ...] = (),
    exclusive_groups: tuple[ExclusiveGroupRule, ...] = (),
    patch_base_values: Mapping[str, float] = {},
    acknowledge_optional: bool = False,
)

ExclusiveGroupRule(
    group_id: str,
    winner: str,
    reason: str | None = None,
    members: tuple[str, ...] = (),
)
```

`ModDescriptor`（由 `validate_descriptor` 返回）主要属性：

```text
mod_id / id, name, version (SemVer), version_text, build, description,
authors, license, target, artifact_sha256, artifact_size,
dependencies, incompatibilities, load_after, load_before,
registrations, patches, exclusive_groups, required_features, extensions
方法: canonical_payload(), descriptor_sha256()
```

`ResolutionPlan`：

```text
profile_id, game_id, game_version,
selected: tuple[SelectedMod, ...],
order: tuple[str, ...],
edges: tuple[(before, after), ...],
exclusive_decisions, registrations, patches, warnings,
requires_acknowledgement, lock: dict,
属性: fingerprint, selected_ids
```

`SelectedMod.as_dict()`：

```json
{"id": "...", "version": "...", "build": "...", "artifactSha256": "...", "descriptorSha256": "..."}
```

### 1.3 函数

```text
load_descriptor_json(data: str | bytes) -> ModDescriptor
load_descriptor_file(path: str | Path) -> ModDescriptor
validate_descriptor(raw: Mapping[str, Any]) -> ModDescriptor
load_descriptor(raw: ModDescriptor | Mapping | str | bytes) -> ModDescriptor

resolve_profile(
    descriptors: Iterable[ModDescriptor | Mapping],
    profile: Profile | None = None,
    **profile_kwargs,
) -> ResolutionPlan

canonical_json(value: Any) -> str
sha256_text(text: str) -> str
sha256_bytes(data: bytes) -> str
verify_lock_fingerprint(lock: Mapping[str, Any]) -> bool
validate_mod_id(value: Any, *, field_name: str = "id") -> str
```

`resolve_profile` 的 `**profile_kwargs` 会直接构造 `Profile(...)`；不能同时传 `profile` 和关键字参数。

### 1.4 异常

所有异常继承 `SdkError(ValueError)`，提供：

```text
error.code: str
error.message: str
error.details: dict
error.as_dict() -> {"code", "message", "details"}
```

| 类 | 默认 `code` |
| --- | --- |
| `DescriptorError` | `DESCRIPTOR_INVALID` |
| `PhysicalContainerError` | `PHYSICAL_CONTAINER_FIELD` |
| `SemVerError` | `SEMVER_INVALID` |
| `RangeError` | `VERSION_RANGE_INVALID` |
| `DependencyResolutionError` | `DEPENDENCY_RESOLUTION_FAILED` |
| `IncompatibilityError` | `INCOMPATIBLE_MODS` |
| `TargetError` | `TARGET_UNSATISFIED` |
| `CycleError` | `ORDER_CYCLE` |
| `ExclusiveGroupError` | `EXCLUSIVE_GROUP_ERROR` |
| `RegistrationConflictError` | `REGISTRATION_CONFLICT` |
| `PatchConflictError` | `PATCH_CONFLICT` |
| `LockError` | `LOCK_INVALID` |

## 2. `frameworks.weapon_framework`

文件：[`frameworks/weapon_framework.py`](../../frameworks/weapon_framework.py)

### 2.1 常量

```python
ASSET_OPERATIONS = {
  "insert-row", "clone-row", "set-field", "add-field",
  "multiply-field", "append-array", "enum-insert", "replace-asset",
}
MERGE_SEMANTICS = {"exclusive", "identical", "add", "multiply", "append"}
EXTENSION_STATUSES = {"OFFLINE_PLAN", "COOKED_STATIC_PASS", "PUBLISHED_GAME_PASS", "BLOCKED"}
UI_KINDS = {"weapon", "attachment"}
```

### 2.2 数据类字段

```python
Weapon(id, owner, properties, category="unknown", tags=())
Attachment(id, owner, slot, supports, excludes=(), properties={})
Change(mod, weapon, field, operation, value, conflict_group=None)
Origin(mod, version="0.0.0", build=None, artifact_sha256=None,
       descriptor_sha256=None, module_path=None, descriptor_source="module")
AssetOperation(mod, asset, op, row=None, field=None, value=None,
               source_sha256=None, merge="exclusive", precondition={},
               origin="module", status="OFFLINE_PLAN", detail={})
UIExtension(mod, kind, registration_id, weapon_id=None, attachment_id=None,
            display_cn="", display_en="", gun_type=None, data_row=None,
            select_row=None, slot=None, target_gun_type=None, attach_row=None,
            priority=0, status="OFFLINE_PLAN", detail={})
```

注意：可变默认值在源码里用 `field(default_factory=...)`；上面是语义签名。

### 2.3 `WeaponRegistry`

```text
register_weapon(weapon: Weapon) -> None
register_attachment(attachment: Attachment) -> None
register_origin(origin: Origin) -> None
set_source_sha_resolver(resolver: Callable[[str], str] | None) -> None
source_sha(asset: str) -> str
register_asset_operation(operation: AssetOperation) -> None
register_ui_extension(extension: UIExtension) -> None
inferred_ui_extensions() -> list[UIExtension]
compatible(weapon_id: str, attachment_id: str) -> tuple[bool, str]
register_change(change: Change) -> None
register_behavior(mod: str, weapon: str, behavior_id: str, *, adapter: str, status: str) -> None
plan(*, enabled: set[str], owners: dict[str, str] | None = None) -> dict
```

`register_behavior.status` 只接受 `static-verified` / `runtime-verified` / `blocked` / `hypothesis`。

`plan()` 返回的键：

```text
schema, activeMods, disabledMods, owners,
effectiveProperties, propertyOwners, behaviors, blocked,
origins, assetOperations, uiExtensions,
statuses, runtimeRegistrationAvailable=False,
cookedAssetOutputAvailable=False, fingerprint
```

### 2.4 注册校验要点

- 所有 ID 走 `^[a-z0-9][a-z0-9._-]{2,127}$`；非法抛 `WeaponError`。
- `register_origin` 的 SHA 若提供必须是 64 位小写十六进制；同一 Mod 重复注册 `Origin` 抛错。
- `register_change` 的 `operation` 只接受 `Set/Add/Multiply/Replace`；`Add/Multiply` 值必须有限数值。
- `plan()` 中“冲突 loser 仍注册新武器/资产操作/UI”会直接抛错（整 Mod 粒度裁决）。

## 3. `sdk.weapon_extension_sdk`

文件：[`sdk/weapon_extension_sdk.py`](../../sdk/weapon_extension_sdk.py)

### 3.1 常量

```text
SDK_VERSION = "weapon-extension-sdk-v1"
UI_PLAN_VERSION = 1
LOCK_VERSION = 1
STATUS_OFFLINE_PLAN = "OFFLINE_PLAN"
STATUS_COOKED_STATIC_PASS = "COOKED_STATIC_PASS"
STATUS_PUBLISHED_GAME_PASS = "PUBLISHED_GAME_PASS"
STATUS_BLOCKED = "BLOCKED"
PTRS_KIT_ENABLED = False
RESERVED = {
  mod: "g2.ptrd41", gun_type: 13, data_row: 10, select_row: 11,
  forward_case: 10, inverse_case: 0, widget_row: 7, live_case: 12,
  attach_row: 108, attach_select_rows: 73..80,
}
```

`ASSET_INDEX` 的逻辑键：

```text
gun_enum, gun_data, gun_select, gun_info, hand_location, actor_scale,
bullet_make, attach_grip, attach_data, attach_select,
ui_weapon_select, ui_change_gun_child, ui_weapon_box, ui_box_gun_child,
ui_box_child_gun_slot, ui_weapon_child_gun_slot
```

每个键都可解析为固定的 cooked 路径与提取 JSON 文件名；别名（如 `Table_gun_data`、`gundata`）会映射到逻辑键。

### 3.2 `OriginalAssets`

```python
class OriginalAssets:
    def __init__(self, original_dir: str | Path, index: Mapping[str, AssetSpec] | None = None) -> None: ...
    def key(self, asset: str) -> str: ...
    def spec(self, asset: str) -> AssetSpec: ...
    def path(self, asset: str) -> Path: ...
    def exists(self, asset: str) -> bool: ...
    def sha256(self, asset: str) -> str: ...
    def raw_json(self, asset: str, *, validate: bool = True) -> dict: ...
    def read_json(self, asset: str, *, validate: bool = True) -> dict: ...
    def baselines(self) -> dict[str, dict]: ...
    def sha_resolver(self, asset: str) -> str: ...
```

`sha256()` 是**提取 JSON 文件字节**的 SHA，不是 `.uasset`。`baselines()` 只包含磁盘上实际存在的文件。

### 3.3 加载与计划

```text
discover_mod_paths(roots: Iterable[str | Path]) -> list[Path]
load_module(path: str | Path, provider: OriginalAssets,
            *, allow_synthetic_descriptor: bool = True) -> ModuleLoad
probe_ui(provider: OriginalAssets) -> dict
plan_ui(entries: Sequence[UIExtension], probe: Mapping[str, Any],
        *, allow_blocked: bool = False) -> dict
merge_asset_operations(provider: OriginalAssets,
                       operations: Sequence[AssetOperation],
                       *, allowed_assets: set[str] | None = None) -> list[MergedAsset]
build_extension_plan(
    mod_paths: Sequence[str | Path],
    original_dir: str | Path,
    *, profile: platform_sdk.Profile | None = None,
    allow_synthetic_descriptors: bool = True,
    allow_partial_modules: bool = False,
    allow_blocked_ui: bool = False,
    require_partial: bool = False,
) -> ExtensionPlan
build_lock(modules, profile, provider, merged, ui_plan, *,
           statuses, blockers, warnings) -> dict
verify_lock(lock: Mapping[str, Any]) -> bool
write_plan_artifacts(plan: ExtensionPlan, output_dir: str | Path) -> dict[str, str]
```

`ModuleLoad` 关键字段：

```text
path, mod_id, status, registry, descriptor, descriptor_raw,
descriptor_source, operations, ui_extensions, error, error_code,
module_sha256, warnings, operation_blockers, disabled
provenance() -> dict
```

`MergedAsset` 字段：

```text
key, path, source_sha256, output_sha256, operations, contributors,
original_rows, output_rows, original_exports, output_exports, json
```

`ExtensionPlan` 字段：

```text
modules, profile, merged_assets, ui_plan, lock, warnings, blockers, statuses
report() -> dict
```

### 3.4 模块契约查找顺序

| 内容 | 顺序 |
| --- | --- |
| 描述符 | `descriptor()`/`make_descriptor()`/`get_descriptor()` → `DESCRIPTOR` → `descriptor.json`/`mod.json` → synthetic |
| 操作 | registry 操作 → `operations()`/`asset_operations()`/`deltas()`/`get_operations()` → `ASSET_DELTA`/`ASSET_DELTA_JSON` → `asset_delta.json`/`operations.json` |

### 3.5 异常

| 类 | code |
| --- | --- |
| `ExtensionError` | `EXTENSION_ERROR` |
| `ModuleContractError` | `EXTENSION_ERROR`（子类，常带具体 code） |
| `AssetBaselineError` | `EXTENSION_ERROR`（子类） |
| `AssetMergeError` | `EXTENSION_ERROR`（子类） |
| `UIAllocationError` | `UI_ALLOCATION_BLOCKED` |
| `LockVerifyError` | `LOCK_INVALID` |

具体 code 通过 `error.code` 读取，例如 `STALE_SOURCE_SHA`、`FULL_REPLACE_FORBIDDEN`、`DUPLICATE_ROW_INSERT`。

## 4. 中央 CLI

完整参数见 [05](05-build-test-and-publish.md) §1。最小常用：

```text
python scripts/r7_sdk_merge.py --mods mods --original research/PTRD/json --dry-run
python scripts/r7_sdk_merge.py --mods mods --original research/PTRD/json --use-fixtures never --strict-descriptors
python scripts/r7_sdk_merge.py --use-fixtures always --apply-ui --cook
```

## 5. 研发政策 SDK

文件：[`scripts/r72_research_policy_sdk.py`](../../scripts/r72_research_policy_sdk.py)

```text
load_lock(path: str | Path = LOCK_PATH) -> dict
load_registrations(lock: Mapping | None = None,
                   ui_plan: Mapping | None = None) -> dict
load_source_facts(*, patched=PATCHED_JSON, baseline=BASELINE_JSON,
                  staged=STAGED_JSON) -> dict
default_policy_request() -> dict
normalize_request(request: Mapping | None) -> dict
build_research_policy(lock, registrations, sources,
                      request: Mapping | None = None,
                      *, verify_sources: bool = True) -> dict
validate_policy(policy, *, sources=None, lock=None) -> dict
build_source_inspection(policy, sources) -> dict
build_acceptance(policy) -> dict
build_report(policy) -> dict
write_policy_artifacts(policy, out_dir, *, request=None,
                       report=None, sources=None) -> dict[str, str]
```

常量：

```text
POLICY_SCHEMA = "g2.r72.research-policy.v1"
POLICY_VERSION = 1
REQUEST_SCHEMA = "g2.r72.research-policy-request.v1"
LOCK_SCHEMA = "g2.weapon-id-lock.v1"
WEAPON_UNLOCK_POLICY = "default_available"
PICKER_CAPACITY = 4
EXCLUSIVE_GROUPS = {"optic": {"engineSlot": 5, "maxEquipped": 1}}
CATEGORY_ENGINE_SLOT = {laser:0, grip:1, knife:2, butt:3, stock:3,
                        magazine:4, optic:5, scope:5, muzzle:6,
                        tripod:7, barrel:None}
```

CLI：

```text
python scripts/r72_research_policy_sdk.py --out build/ReleaseProbe/R72/agent_g
python scripts/r72_research_policy_sdk.py --lock <lock.json> --request <request.json>
python scripts/r72_research_policy_sdk.py --no-source-proof
```

退出码：`0` = `READY`；`3` = 策略可生成但 `release.status = BLOCKED`；`2` = `PolicyError`（并写 `blocked.json`）。

## 6. 研发 UI Schema

文件：[`scripts/r72_research_ui_schema.py`](../../scripts/r72_research_ui_schema.py)

```text
plan_selector_options(options: Sequence[Any], *,
                      min_capacity: int = 4,
                      max_inline_cells: int = 8) -> dict
build_model(registrations: Mapping[str, Any], *,
            attach_data: Mapping | None = None,
            attach_select: Mapping | None = None,
            owned_rows: Iterable[int] = (),
            max_inline_cells: int = 8,
            min_capacity: int = 4) -> dict
validate_model(model: Mapping[str, Any]) -> dict
schema_report(model: Mapping[str, Any]) -> dict
```

常量：

```text
VANILLA_SELECTOR_CELLS = 4
VANILLA_SELECTOR_LOOP_BOUND = 4
VANILLA_ATTACH_LOOP_END = 103
VANILLA_ATTACH_ARRAY_LEN = 104
VANILLA_RESEARCH_ROWS_START = 20
DEFAULT_MAX_INLINE_CELLS = 8
OWNED_ARRAY = "weapon_attach_player_have"
STATE_ARRAY = "weapon_attach_state_data"
CURRENCY = "ECO_tech"
```

`plan_selector_options()` 的返回键：

```text
optionCount, capacity, pageCount, realPerPage, ejectPerPage,
alwaysHasEject, pages[{real, eject}], requiresCapacityExtension, paged
```

它**始终**为每页保留一个 eject 格；原版数组没有 `-1` 时，模型会通过 `UNEQUIP_CELL_MISSING` 暴露缺口。

## 7. UI 适配器

文件：[`scripts/r7_ui_adapter.py`](../../scripts/r7_ui_adapter.py)

```text
apply_ui_plan(plan: dict, original_dir, out_dir, *,
              cook: bool = False,
              uasset_gui: str | Path | None = None,
              allow_blocked: bool = False) -> dict

weapon_extension_ui = apply_ui_plan   # 稳定别名
```

返回报告键：

```text
uiApplyVersion, planFingerprint, touchedAssets, results,
status, statuses, blockedPatches, deployment="none", fingerprint
```

CLI：

```text
python scripts/r7_ui_adapter.py --plan <ui-plan.json> [--original ...] [--out ...] [--cook] [--uasset-gui ...] [--allow-blocked]
```

## 8. 错误码总表（按出现层次）

| code | 层 | 含义 |
| --- | --- | --- |
| `DESCRIPTOR_INVALID` / `DESCRIPTOR_MISSING_FIELD` | platform | 字段/类型错误 |
| `DESCRIPTOR_DUPLICATE_KEY` / `DESCRIPTOR_INVALID_JSON` / `DESCRIPTOR_INVALID_UTF8` | platform | JSON 解析 |
| `PHYSICAL_CONTAINER_FIELD` | platform | 混入 ZIP/Pak 字段 |
| `ARTIFACT_HASH_PLACEHOLDER` | platform | 全零产物 SHA |
| `UNSUPPORTED_FEATURE` | platform | 未知 `requiredFeatures` |
| `SEMVER_INVALID` / `VERSION_RANGE_INVALID` | platform | 版本/范围非法 |
| `TARGET_UNSATISFIED` | platform | 目标不匹配 |
| `DEPENDENCY_RESOLUTION_FAILED` | platform | required 依赖失败 |
| `INCOMPATIBLE_MODS` | platform | 命中不兼容声明 |
| `ORDER_CYCLE` | platform | 依赖/顺序成环 |
| `EXCLUSIVE_GROUP_ERROR` | platform | winner 缺失/非成员/被排除 |
| `REGISTRATION_CONFLICT` | platform | 注册 ID 冲突 |
| `PATCH_CONFLICT` | platform | 补丁冲突 |
| `LOCK_FINGERPRINT_MISMATCH` / `LOCK_INVALID` | platform | 锁损坏 |
| `MODULE_MISSING` / `MODULE_IMPORT_FAILED` | extension | 模块文件/导入 |
| `MODULE_MISSING_MOD_ID` / `MODULE_INVALID_MOD_ID` | extension | `MOD_ID` |
| `MODULE_REGISTER_FAILED` | extension | `register()` 抛错 |
| `MODULE_DESCRIPTOR_ID_MISMATCH` | extension | 描述符 id ≠ MOD_ID |
| `MODULE_INVALID_DESCRIPTOR` / `MODULE_INVALID_OPERATIONS` / `MODULE_INVALID_UI` | extension | 契约失败 |
| `STALE_SOURCE_SHA` | extension | 原版基线不匹配 |
| `FULL_REPLACE_UNSUPPORTED` / `FULL_REPLACE_FORBIDDEN` | extension | 整资产替换 |
| `INSERT_PAYLOAD_MISSING` / `ENUM_PAYLOAD_MISSING` | extension | 载荷不完整 |
| `PTRS_KIT_RESERVED` / `PTRS_KIT_ENABLED` | extension | 触碰被禁 kit |
| `OPERATION_UNSUPPORTED` | extension | 不可合并操作 |
| `DUPLICATE_ROW_INSERT` / `DUPLICATE_ARRAY_ITEM` / `DUPLICATE_ENUM_MEMBER` | extension | 重复插入 |
| `FIELD_CONFLICT` / `FIELD_MERGE_CONFLICT` | extension | 字段语义冲突 |
| `PRECONDITION_FAILED` | extension | 前置条件不满足 |
| `UI_ALLOCATION_BLOCKED` | extension | UI 分配失败 |
| `UI_ID_CONFLICT` / `ORIGINAL_UI_ID` / `RESERVED_UI_ID_MISMATCH` | extension | UI 编号冲突 |
| `UI_SWITCH_CAPACITY_EXHAUSTED` | extension | switch 无空位 |
| `LIVE_HUD_PATTERN_MISMATCH` | extension | 活 HUD 模式不符 |
| `ATTACHMENT_TARGET_GUN_NOT_IN_TABLE` / `ATTACHMENT_UI_CHAIN_MISSING` | extension | 新枪无配件 UI |
| `LOCK_SOURCE_DRIFT` / `LOCK_BINDING_INCOHERENT` | policy | 源表/绑定漂移 |
| `REGISTRY_LOCK_DRIFT` / `REGISTRY_LOCK_MISMATCH` | policy | 注册表与锁不一致 |
| `NOISE_DATA_ROW_REJECTED` / `MOVEMENT_SPREAD_DATA_ROW_REJECTED` | policy | 用数据行冒充 runtime 效果 |
| `CHANNEL_UNKNOWN` / `VALUES_UNSPECIFIED` | policy | 未证明通道/数值缺失 |
| `PICKER_OVERFLOW_UNPROVEN` | policy | >4 项且无扩容证据 |
| `WEAPON_RESEARCH_PRESENT` / `WEAPON_LICENSE_PRESENT` / `WEAPON_PICKER_RESEARCH_LABEL` | policy | 武器仍有研发/许可 |
| `CAPABILITY_RUNTIME_CLAIM` | policy | 声称运行时已生效 |
| `POLICY_FINGERPRINT_MISMATCH` | policy | 策略正文被改 |