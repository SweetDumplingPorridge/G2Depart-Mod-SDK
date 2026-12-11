# G2Depart Mod SDK 接口规范（离线描述符 v1）

> 状态：**离线静态 SDK 规范**，已实现并通过单元测试。  
> 日期：2026-11-20  
> 实现：`sdk/platform_sdk.py`  
> JSON Schema：`sdk/manifest.schema.json`  
> 测试：`tests/platform/test_sdk.py`  
> 上游事实：[G2mod 分发格式规范草案](G2mod-格式规范草案.md)、[国际版运行时与存档证据](research-round1/国际版-运行时与存档证据.md)

## 1. 定位：离线解析，不是运行时

本 SDK 只做**离线静态解析**：

- 输入是 JSON **描述符**（descriptor），不是 `.g2mod` ZIP，不是 Pak。
- 不读取游戏目录、存档、基础 Pak、cooked 资产或 UE 编辑器资产。
- 不调用 UE、PIE、UE4SS、Puerts、MCPBridge，也不部署任何文件。
- 输出是**内存中的解析计划**与**确定性锁文档**，供管理器后续构建、展示或持久化。

特别区分两个层次：

| 层次 | 内容 | 归属 |
| --- | --- | --- |
| 物理分发容器 | `.g2mod` ZIP、`g2mod.json`、`files[]`、`payloads[]`、Pak 字节、ZIP 安全限制 | 见 G2mod 格式规范草案；**不在本 SDK 实现范围内** |
| 离线描述符 | 稳定 ID、SemVer、依赖、冲突组、注册 ID、补丁、artifact SHA256、锁指纹 | 本 SDK |

因此本 SDK 明确拒绝 `formatVersion`、`files`、`payloads`、`payload`、`installScript`、`pakPath`、`zipEntries` 等物理容器字段，并抛出 `PhysicalContainerError`。离线描述符用 `artifact.sha256` 表达产物身份，而不是 ZIP 条目清单。

**本 SDK 不提供也不暗示任何游戏内 Mod 加载、运行时挂载、AssetRegistry 扩展、UI 注入或热更新能力。** 发布版的真实运行时边界见《国际版-运行时与存档证据》§12：启动期 Pak 覆盖可行，运行期注入/热加载/新增可枚举资产在现有证据下不可行。

## 2. 术语

- **Mod ID**：发布后稳定、不可变的小写逻辑标识。
- **Artifact SHA256**：一次精确产物内容的 SHA256；锁文件与 provenance 的最终身份。
- **Descriptor SHA256**：描述符规范化后的 SHA256，用于记录“这个 Mod 的声明本身”的版本来源。
- **Profile**：一次激活集合，同一 Mod ID 只能激活一个版本。
- **Exclusive Group**：互斥组，例如相机 A/B；必须显式指定 winner。
- **Registration**：Mod 声明的逻辑注册 ID，例如资产组、UI 项、配置键。
- **Patch**：对某个逻辑 target 的 `set` / `add` / `multiply` / `replace` 变更。
- **Lock**：记录选中版本、解析顺序、互斥裁决、注册/补丁/警告与指纹的不可隐式改写文档。

## 3. 描述符字段

顶层字段固定如下，未知字段直接拒绝（`extensions` 除外）：

| 字段 | 类型 | 必需 | 说明 |
| --- | --- | --- | --- |
| `descriptorVersion` | integer | 是 | 离线描述符版本，v1 固定为 `1`；与物理 `formatVersion` 不同 |
| `id` | string | 是 | `^[a-z0-9][a-z0-9._-]{2,127}$` |
| `name` | string | 是 | 展示名，非依赖键 |
| `version` | string | 是 | SemVer 2.0.0 |
| `build` | string | 否 | 人类可读构建号，不参与范围比较 |
| `description` | string | 否 | 简介 |
| `authors` | string[] | 否 | 发布者 |
| `license` | string | 否 | 授权；缺省表示未知 |
| `target` | object | 是 | `gameId`、`gameVersion`、`engineVersion`、`pakVersion` |
| `artifact` | object | 是 | `{ "sha256": "<64 lowercase hex>", "size"?: int }` |
| `dependencies` | object[] | 否 | required/optional 依赖 |
| `incompatibilities` | object[] | 否 | 作者声明的不兼容 |
| `loadAfter` | string[] | 否 | 若对方已启用，本 Mod 在其后 |
| `loadBefore` | string[] | 否 | 若对方已启用，本 Mod 在其前 |
| `registrations` | (string\|object)[] | 否 | 逻辑注册 ID |
| `patches` | object[] | 否 | Set/Add/Multiply/Replace 变更 |
| `exclusiveGroups` | string[] | 否 | 本 Mod 参与的互斥组 |
| `requiredFeatures` | string[] | 否 | 不支持的 token 直接拒绝 |
| `extensions` | object | 否 | 不改变 v1 核心语义的扩展 |

### 3.1 target

```json
"target": {
  "gameId": "g2depart",
  "gameVersion": ">=1.0.52 <1.0.53",
  "engineVersion": "4.27",
  "pakVersion": "V11"
}
```

v1 离线 SDK 只支持 `g2depart` / `4.27` / `V11`。`profile.game_version` 是实际游戏版本，必须命中描述符的 `target.gameVersion` 范围；否则 `TargetError`。

### 3.2 dependencies

```json
"dependencies": [
  { "id": "community.shared.lib", "version": ">=1.2.0 <2.0.0", "kind": "required" },
  { "id": "community.optional.ui", "version": ">=0.3.0", "kind": "optional" }
]
```

- `required`：缺失、被互斥组排除或版本不满足均阻断；错误会列出直接依赖者及全部下游受影响 Mod。
- `optional`：缺失仅警告；存在但版本不满足会产生警告并要求确认（`requiresAcknowledgement`）。
- 必需依赖暗含“依赖者晚于依赖项”的拓扑边；可选依赖不产生硬边。

### 3.3 registrations

```json
"registrations": [
  "weapon.camera",
  { "id": "ui.camera.panel", "kind": "panel", "detail": { "slot": 1 } }
]
```

- 同一 Mod 内大小写折叠后重复 → 描述符错误。
- 不同 Mod 注册同一 ID（大小写折叠）→ `RegistrationConflictError`。
- 解析计划为每个注册 ID 记录 provenance：`modId`、`version`、`build`、`artifactSha256`、`descriptorSha256`。

### 3.4 patches

```json
"patches": [
  { "target": "table.gun.row8.damage", "op": "set", "value": 4500 },
  { "target": "player.speed", "op": "add", "value": 0.25 },
  { "target": "player.armor", "op": "multiply", "value": 1.25 },
  { "target": "camera.struct", "op": "replace", "value": { "fov": 90 } }
]
```

`behavior` 可省略；若提供，必须与 op 的规范行为一致：

| op | 规范 behavior | 语义 |
| --- | --- | --- |
| `set` | `absolute-set` | 绝对值；多个 Set 值必须相同 |
| `add` | `cumulative-add` | 数值增量；可交换求和 |
| `multiply` | `cumulative-multiply` | 数值倍率；可交换求积 |
| `replace` | `structural-replace` | 结构整体替换；独占 |

冲突规则见《Mod依赖与冲突解析》第 6 节。

## 4. 公共 API

```python
from sdk.platform_sdk import (
    Profile, ExclusiveGroupRule,
    load_descriptor_json, load_descriptor_file, validate_descriptor,
    resolve_profile, canonical_json, verify_lock_fingerprint,
)
```

### 4.1 加载描述符

```python
desc = load_descriptor_json(text)        # str | bytes；拒绝 BOM、非法 UTF-8、重复键、过深 JSON
desc = load_descriptor_file(path)        # 本地只读；上限 1,000,000 字节
desc = validate_descriptor(raw_mapping)  # 已解析对象
```

失败抛出 `DescriptorError` 或 `PhysicalContainerError`，带稳定 `code` 与 `details`。

### 4.2 解析配置档

```python
profile = Profile(
    profile_id="default",
    game_id="g2depart",
    game_version="1.0.52",
    preferred_order=("mod.camera-b",),
    exclusive_groups=(
        ExclusiveGroupRule("camera", "mod.camera-b", "用户显式选择 B"),
    ),
    patch_base_values={"player.speed": 5.0},
    acknowledge_optional=False,
)
plan = resolve_profile(descriptors, profile)
```

参数：

- `descriptors`：当前激活集合；同一 `id` 多版本 → `DUPLICATE_ACTIVE_ID`。
- `preferred_order`：只用于并列节点排序；不改变依赖/互斥语义。
- `exclusive_groups`：互斥组显式 winner；缺失且组内多成员 → `EXCLUSIVE_WINNER_REQUIRED`。`ExclusiveGroupRule` 可带 `members` 显式声明成员（适合 Profile 级 A/B 配对），该列表必须包含 winner，并与描述符里的 `exclusiveGroups` 声明取并集。
- `patch_base_values`：可选；仅用于把 add/multiply 求值成具体数字。缺失时相对补丁保持未解析（`resolved=false`），但仍进入锁与指纹。
- `acknowledge_optional`：可选项版本不满足时的显式确认。

返回 `ResolutionPlan`：

| 属性 | 含义 |
| --- | --- |
| `selected` | 按最终顺序排列的 `SelectedMod`（含 artifact/descriptor SHA） |
| `order` | 确定性拓扑序 |
| `edges` | `(before, after)` 硬边集合 |
| `exclusive_decisions` | 每组 winner、members、被整体排除的 loser、理由 |
| `registrations` | 注册 ID + provenance |
| `patches` | 每个 target 的 behavior、贡献者、值/未解析状态 |
| `warnings` | 可选依赖、未知偏好等结构化警告 |
| `requires_acknowledgement` | 是否需要用户确认 |
| `lock` | 可持久化锁文档（含 fingerprint） |
| `fingerprint` | `lock["fingerprint"]` |

### 4.3 锁校验

```python
assert verify_lock_fingerprint(plan.lock)
```

- 算法：`sha256-canonical-json-v1`。
- 规范化：UTF-8、键排序、无多余空白、拒绝 NaN/Infinity。
- 指纹覆盖除 `fingerprint` 自身外的全部锁字段。
- 篡改任一字段 → `LockError(code="LOCK_FINGERPRINT_MISMATCH")`。

### 4.4 锁示例

```json
{
  "lockVersion": 1,
  "profileId": "default",
  "gameId": "g2depart",
  "gameVersion": "1.0.52",
  "preferredOrder": ["mod.camera-b", "mod.pistol"],
  "selected": [
    {
      "id": "mod.camera-b",
      "version": "1.0.0",
      "build": "r2",
      "artifactSha256": "<64 hex>",
      "descriptorSha256": "<64 hex>"
    }
  ],
  "resolvedOrder": ["mod.camera-b", "mod.pistol"],
  "exclusiveGroups": [
    {
      "groupId": "camera",
      "winner": "mod.camera-b",
      "members": ["mod.camera-a", "mod.camera-b"],
      "excluded": ["mod.camera-a"],
      "excludedProvenance": [
        {
          "modId": "mod.camera-a",
          "version": "1.0.0",
          "build": "r1",
          "artifactSha256": "<64 hex>",
          "descriptorSha256": "<64 hex>"
        }
      ],
      "reason": "用户显式选择 B"
    }
  ],
  "registrations": [],
  "patches": [],
  "warnings": [],
  "requiresAcknowledgement": false,
  "patchBaseValues": {},
  "fingerprintAlgorithm": "sha256-canonical-json-v1",
  "fingerprint": "<64 hex>"
}
```

## 5. 稳定错误码

| code | 含义 |
| --- | --- |
| `DESCRIPTOR_INVALID` | 描述符字段/类型错误 |
| `DESCRIPTOR_MISSING_FIELD` | 缺少必需字段 |
| `DESCRIPTOR_DUPLICATE_KEY` | JSON 重复键 |
| `DESCRIPTOR_INVALID_JSON` / `DESCRIPTOR_INVALID_UTF8` | 解析失败 |
| `PHYSICAL_CONTAINER_FIELD` | 误把 `.g2mod` ZIP 字段传给离线 SDK |
| `UNSUPPORTED_FEATURE` | 未知 `requiredFeatures` |
| `SEMVER_INVALID` / `VERSION_RANGE_INVALID` | 版本或范围非法 |
| `TARGET_UNSATISFIED` | 游戏版本/引擎/Pak/游戏 ID 不匹配 |
| `DEPENDENCY_RESOLUTION_FAILED` | 必需依赖缺失/被排除/版本不满足 |
| `INCOMPATIBLE_MODS` | 已启用 Mod 命中不兼容声明 |
| `ORDER_CYCLE` | 依赖/顺序成环；`details.cycle` 给出具体路径 |
| `EXCLUSIVE_GROUP_ERROR` | 缺 winner、winner 非成员、winner 又被其他组排除 |
| `REGISTRATION_CONFLICT` | 注册 ID 冲突；含全部所有者 provenance |
| `PATCH_CONFLICT` | 补丁冲突；含 target、冲突码与贡献者 |
| `LOCK_INVALID` / `LOCK_FINGERPRINT_MISMATCH` | 锁版本或指纹无效 |

所有错误均提供 `as_dict()`：`{"code", "message", "details"}`。

## 6. 确定性与兼容性

1. 输入描述符列表顺序不影响结果；所有集合在输出前排序。
2. 拓扑并列节点按 `preferred_order` 排名，再按 Mod ID 字典序。
3. 相对补丁按 `(modId, op, canonical(value))` 固定顺序求和/求积。
4. 描述符 SHA 与锁指纹均基于规范 JSON；不得包含时间戳、随机数、绝对路径或占位哈希。
5. 未知顶层字段/未知必需功能直接拒绝，不“忽略后继续”。
6. v1 只接受 `descriptorVersion=1`；未来不兼容变更必须升版本并显式迁移。

## 7. 验收证据

### 7.1 自动化测试

```text
python -m pytest tests/platform/test_sdk.py -q
70 passed, 35 subtests passed
```

覆盖：SemVer/范围、稳定 ID、描述符物理字段隔离、依赖 required/optional、下游影响列表、确定性拓扑、成环报告、A/B 显式 winner 与整 Mod 排除、注册 ID/provenance、四种补丁与 behavior 描述符、锁指纹确定性与篡改检测、Schema 与代码字段一致性。

### 7.2 unreal-bridge 只读诊断

2026-11-20 通过 MCP 只读调用 `puerts_diagnostic`：

- `success=true`，`transport=named_pipe`，`execution_context=puerts_node_v8_in_process`，`is_game_thread=true`。
- 会话：`editor_pid=86660`，`project_path=D:/G2Depart_ModVersion/ModSDK/G2ModSDK`，`uproject_path=.../G2ModSDK.uproject`。
- `actor_count_total=12`，`native_actor_query_ms≈0.0132`。
- `bridge_command_status` 返回 `status_record_absent`：编辑器启动时未设置 `MCP_PUERTS_STATUS=1`，因此没有状态记录；这不影响诊断所证明的“编辑器与 PuerTS 通道在线”。

该诊断只证明编辑器在线，**不作为本 SDK 具备游戏内运行能力的证据**。本 SDK 未调用任何会修改 UE 资产/关卡/蓝图/PIE 的 MCP 工具。

## 8. 非目标（明确不支持）

- 读写 `.g2mod` ZIP、解压、ZIP bomb/路径穿越防护（属于物理层）。
- 解析或重打包 Pak、校验 Pak 成员、AssetRegistry 合并。
- 启动/停止游戏、PIE、热加载、运行期注入、UE4SS/Puerts 运行时加载。
- 修改原版游戏、Pak、存档、现有 manager 代码或 UE 编辑器资产。
- 根据存档内容自动启用 Mod。

任何“已支持运行时”的表述都不属于本 SDK 的交付内容。
