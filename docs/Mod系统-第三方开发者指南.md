# G2Depart Mod 系统第三方开发者指南（离线描述符 v1）

> 面向：为 G2Depart v1.0.52（UE4.27 / Pak V11）编写 Mod 元数据的第三方作者。  
> 适用工具：`sdk/platform_sdk.py`（离线解析器）与 `sdk/manifest.schema.json`（JSON Schema）。  
> 先读：[ModSDK 接口规范](ModSDK-接口规范.md)、[Mod 依赖与冲突解析](Mod依赖与冲突解析.md)。  
> 物理打包规则见：[G2mod 分发格式规范草案](G2mod-格式规范草案.md)。

## 1. 先明确：你写的是什么

本指南里的“描述符”是**离线元数据**，用于让管理器在**不启动游戏、不读取 Pak** 的情况下解析：

- 这个 Mod 是谁、什么版本；
- 依赖谁、和谁不兼容；
- 是否参与 A/B 互斥组；
- 注册了哪些逻辑 ID；
- 想对哪些逻辑 target 做什么补丁；
- 最终产物 Artifact 的 SHA256。

它**不是** `.g2mod` ZIP 本身。ZIP 里的 `g2mod.json`、`files[]`、`payloads[]`、Pak 字节属于物理分发层，本 SDK 不解析，并会明确拒绝这些字段。

**本 SDK 不提供游戏内加载能力。** 发布版没有可用的运行期注入/热加载/AssetRegistry 新增资产宿主；现有可行路径是“管理器在游戏启动前生成单一覆盖 Pak”。不要在本 SDK 上宣称“运行中加载”“游戏内 Mod 菜单”“新增可枚举角色”等能力。

## 2. 最小可用描述符

```json
{
  "descriptorVersion": 1,
  "id": "community.example.weapon",
  "name": "Example Weapon",
  "version": "0.1.0",
  "build": "r1",
  "authors": ["Example Author"],
  "license": "CC-BY-4.0",
  "target": {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11"
  },
  "artifact": {
    "sha256": "882557cb493999272bbd300768dad8be391dd7d0424af87b2c5e40d425e2a7bc",
    "size": 22565481
  },
  "dependencies": [],
  "incompatibilities": [],
  "loadAfter": [],
  "loadBefore": [],
  "registrations": [],
  "patches": [],
  "exclusiveGroups": [],
  "requiredFeatures": [],
  "extensions": {}
}
```

必填：`descriptorVersion`、`id`、`name`、`version`、`target`、`artifact`。  
`artifact.sha256` 必须是 64 位小写十六进制，且不能是全零占位符。

## 3. 稳定 ID

- 正则：`^[a-z0-9][a-z0-9._-]{2,127}$`。
- 建议使用 `publisher.modname` 或反向域名式。
- 发布后永不改变；展示名、文件名、作者变化不影响 ID。
- 不要用 `Mod.Name`、空格、中文或版本号作为 ID。
- 同一 ID 的多个版本可以存在于仓库，但一个 Profile 只能激活一个。

示例：

```text
local.ptrd41
community.aya.camera
community.example.shared-lib
```

## 4. 版本与构建号

- `version` 是 SemVer：`MAJOR.MINOR.PATCH[-prerelease][+build]`。
- 依赖范围只使用：`*`、`==`、`>=`、`>`、`<=`、`<`，多个条件用空格 AND。
- 不支持 `^`、`~`、`||`、逗号。
- `build`（如 `r29`）只是人可读标签，不参与比较。
- 稳定范围默认不包含 prerelease；要依赖 prerelease，必须在范围中显式写同核心的 prerelease 比较器。

推荐：

```json
"version": "1.2.0",
"build": "r29"
```

不要用文件名里的 `r29` 冒充 `version`。

## 5. target

v1 离线 SDK 只接受：

```json
"target": {
  "gameId": "g2depart",
  "gameVersion": ">=1.0.52 <1.0.53",
  "engineVersion": "4.27",
  "pakVersion": "V11"
}
```

- `gameVersion` 是范围，Profile 的实际游戏版本必须命中。
- 不能只凭 UE4.27 推断游戏版本兼容。
- 未验证的引擎/Pak 组合不要发布“已验证”标签。

## 6. 依赖：required 与 optional

```json
"dependencies": [
  { "id": "community.example.shared-lib", "version": ">=1.2.0 <2.0.0", "kind": "required" },
  { "id": "community.example.optional-ui", "version": ">=0.3.0", "kind": "optional" }
]
```

### required

- 缺失、被互斥组排除、版本不满足：**阻断**。
- 错误会列出直接依赖者及全部下游受影响 Mod。
- 必需依赖自动产生顺序边：依赖项在依赖者之前。

### optional

- 缺失：仅警告。
- 存在但被排除：仅警告。
- 存在但版本不满足：警告 + 要求用户确认（`requiresAcknowledgement`）；不会自动升级。
- 不要用 optional 表达“必须有，但不想让管理器报错”；那会误导用户。

## 7. 不兼容声明

```json
"incompatibilities": [
  {
    "id": "community.example.other-camera",
    "version": "*",
    "reason": "Both replace the same camera DataTable rows"
  }
]
```

- 任一已启用 Mod 命中 ID/范围，即为硬冲突。
- 不能靠排序或补丁覆盖绕过。
- `reason` 只用于展示，不参与程序逻辑。
- 不兼容是作者声明，不等于“路径重叠”；路径不重叠也可能语义冲突。

## 8. 顺序建议：loadAfter / loadBefore

```json
"loadAfter": ["community.example.shared-lib"],
"loadBefore": ["community.example.cosmetics"]
```

- 只对已启用的目标生效；对方缺席不阻断、不自动安装。
- 依赖产生的硬边与这些边一起进入确定性拓扑。
- 成环会阻断并报告具体路径。
- 用户偏好顺序在合法范围内被尽量保留，但最终以解析计划的 `resolvedOrder` 与锁为准。

## 9. A/B 互斥组与“整 Mod 排除”

如果你的 Mod 与另一个 Mod 是**同一语义目标的完整替代**（例如相机 A 与相机 B），让两者声明同一个互斥组：

```json
"exclusiveGroups": ["camera"]
```

Profile 必须显式选择 winner：

```python
ExclusiveGroupRule(
    group_id="camera",
    winner="community.aya.camera-b",
    reason="用户选择 B",
)
```

规则：

- 没有显式 winner 且组内多个成员 → 阻断。
- winner 必须是成员。
- loser 被**整体排除**：不进入顺序、注册、补丁、依赖和不兼容检查。
- 保留 Mod 的 required 依赖若指向 loser → 阻断。
- 不支持“A 的伤害 + B 的射程”这种混合；这是刻意限制，防止产生未经验证的半混合资产。

## 10. 注册 ID

注册 ID 用于声明“这个 Mod 提供/占用哪个逻辑对象”。例如：

```json
"registrations": [
  "weapon.camera",
  { "id": "ui.camera.panel", "kind": "panel", "detail": { "slot": 1 } }
]
```

- 同一 Mod 内大小写折叠后不能重复。
- 不同 Mod 注册同一 ID（大小写折叠）→ 硬冲突。
- 同一逻辑对象的替代版本应通过 A/B 互斥组裁决，而不是同时注册。
- 解析计划会记录每个注册项的 provenance（Mod ID、版本、构建、artifact SHA、descriptor SHA）。
- 注册 ID 是管理器的逻辑命名空间；不要用磁盘绝对路径。

## 11. 补丁：Set / Add / Multiply / Replace

### 11.1 Set（绝对值）

```json
{ "target": "table.gun.row1.shooting_mode_auto", "op": "set", "value": true }
```

- 多个 Mod 对同一 target Set 相同值：去重，记录全部贡献者。
- 值不同：`PATCH_SET_DIVERGENCE` 硬冲突。
- 不能与 Add/Multiply 混在同一 target。

### 11.2 Add（数值增量）

```json
{ "target": "player.speed", "op": "add", "value": 0.25 }
```

- 只允许有限数值。
- 多个 Add 可交换求和。
- 与 Multiply 同 target 时按固定顺序：`(base + sum(adds)) * product(multiplies)`。

### 11.3 Multiply（数值倍率）

```json
{ "target": "player.armor", "op": "multiply", "value": 1.25 }
```

- 只允许有限数值。
- 多个 Multiply 可交换求积。
- 与 Add 混用时遵循固定顺序。

### 11.4 Replace（结构整体替换）

```json
{
  "target": "camera.struct",
  "op": "replace",
  "value": { "fov": 90, "blend": 0.2 }
}
```

- 独占；不能与其他 op 或不同 Replace 值混用。
- 多个完全相同的 Replace 可以去重。
- 值可以是对象/数组；必须是有限 JSON。

### 11.5 behavior 字段

可省略。若写，必须与 op 的规范行为一致：

| op | 允许的 behavior |
| --- | --- |
| `set` | `absolute-set` |
| `add` | `cumulative-add` |
| `multiply` | `cumulative-multiply` |
| `replace` | `structural-replace` |

解析计划还会输出 `behaviorDescriptor`，描述该行为是否绝对、是否可交换、冲突策略与合并方式，便于管理器和用户理解。

### 11.6 base 值

`set`/`replace` 直接给出结果；`add`/`multiply` 只有 Profile 提供 `patch_base_values[target]` 时才计算具体数值。没有基线时：

```json
{
  "target": "player.speed",
  "behavior": "cumulative-add",
  "resolved": false,
  "value": null,
  "contributors": [ ... ]
}
```

补丁声明、贡献者、顺序仍进入锁与指纹；管理器可稍后提供基线重算。

## 12. requiredFeatures

只有当你确实依赖某个离线扩展时才写：

```json
"requiredFeatures": ["patches", "exclusive-groups"]
```

v1 支持：

```text
offline-descriptor.v1
semver-ranges
dependencies
exclusive-groups
registrations
patches
```

未知 token 会被拒绝，而不是忽略。不要用 `requiredFeatures` 声明运行期能力（例如“runtime-mount”），本 SDK 不提供这类能力。

## 13. extensions

```json
"extensions": {
  "example.vendor": {
    "homepage": "https://example.invalid/mod"
  }
}
```

- 必须是 JSON 对象。
- v1 核心解析不依赖它，但会纳入描述符 SHA 与锁的可追溯身份。
- 不要在 extensions 中放执行脚本、安装指令或未声明的安全关键语义。
- 不要依赖其他管理器会读取你的私有扩展。

## 14. 完整示例：相机 A/B + 手枪共存

```json
{
  "descriptorVersion": 1,
  "id": "community.aya.camera-a",
  "name": "Aya Camera A",
  "version": "1.0.0",
  "build": "r1",
  "authors": ["Example Author"],
  "license": "unknown",
  "target": {
    "gameId": "g2depart",
    "gameVersion": ">=1.0.52 <1.0.53",
    "engineVersion": "4.27",
    "pakVersion": "V11"
  },
  "artifact": { "sha256": "<64 hex A>" },
  "dependencies": [],
  "incompatibilities": [],
  "loadAfter": [],
  "loadBefore": [],
  "registrations": ["weapon.camera"],
  "patches": [
    { "target": "table.gun.row8.damage", "op": "set", "value": 4500 },
    { "target": "table.gun.row8.range", "op": "set", "value": 15000 }
  ],
  "exclusiveGroups": ["camera"],
  "requiredFeatures": ["patches", "exclusive-groups", "registrations"],
  "extensions": {}
}
```

相机 B 结构相同，`id` 不同，补丁值不同，并声明同一个 `exclusiveGroups: ["camera"]`。Profile 选择其中一个 winner 后，另一个被整体排除。

普通手枪 Mod 只 Set 第 1 行连发布尔，不参与相机组；它可与相机 A 或 B 共存，但若两者都尝试修改同一 target，则按第 11 节规则检测。

## 15. 发布前检查清单

- [ ] `id` 稳定、全小写、符合正则，且与之前发布一致。
- [ ] `version` 是合法 SemVer；`build` 不冒充版本。
- [ ] `artifact.sha256` 与实际交付产物逐字节一致，不是占位符。
- [ ] `target` 是实际验证过的 `g2depart` / `4.27` / `V11` 组合。
- [ ] required 依赖确实存在且范围可满足；optional 依赖语义正确。
- [ ] 不兼容声明覆盖已知硬冲突。
- [ ] 互斥组中每个成员都声明了同一个组名；Profile 提供显式 winner。
- [ ] 注册 ID 全局唯一；替代实现走互斥组，而不是重复注册。
- [ ] 补丁只改你真正验证过的 target；Set/Add/Multiply/Replace 不与不兼容的 op 混用。
- [ ] 不要在描述符中放 `files`、`payloads`、`formatVersion` 等物理 ZIP 字段。
- [ ] 运行 `python -m pytest tests/platform/test_sdk.py -q` 验证工具链。
- [ ] 不宣称本 SDK 具备运行时加载/注入/热更新能力。
- [ ] 第三方素材许可与署名单独说明；`license` 省略表示未知，不是公共领域。

## 16. 常见错误与修复

| 现象 | 原因 | 修复 |
| --- | --- | --- |
| `PHYSICAL_CONTAINER_FIELD` | 把 `.g2mod` ZIP 的 `files`/`payloads` 传给离线 SDK | 删除这些字段；产物身份写 `artifact.sha256` |
| `UNSUPPORTED_FEATURE` | `requiredFeatures` 有未知 token | 只使用 v1 支持的 token，或升级 SDK |
| `DEPENDENCY_MISSING` | required 依赖未激活 | 加入依赖或改为 optional（并确认语义） |
| `VERSION_UNSATISFIED` | 依赖版本不满足 | 调整范围或提供匹配版本 |
| `EXCLUSIVE_WINNER_REQUIRED` | 互斥组多成员但 Profile 未给 winner | 添加 `ExclusiveGroupRule` |
| `EXCLUSIVE_WINNER_NOT_MEMBER` | winner 不在该组 | 选择组内成员 |
| `REGISTRATION_CONFLICT` | 两个 Mod 注册同一逻辑 ID | 用互斥组裁决，或使用不同注册 ID |
| `PATCH_SET_DIVERGENCE` | 同一 target 两个不同 Set | 只保留一个，或用互斥组 |
| `PATCH_ABSOLUTE_RELATIVE_MIX` | Set 与 Add/Multiply 混用 | 改用一种模型，或拆到不同 target |
| `ORDER_CYCLE` | 依赖/顺序成环 | 按 `details.cycle` 断开循环 |
| `LOCK_FINGERPRINT_MISMATCH` | 锁被手改 | 重新生成锁，不要手工编辑 |

## 17. 明确的能力边界

可以依赖：

- 离线描述符校验；
- 稳定 ID、SemVer 范围、required/optional 依赖；
- 确定性拓扑与成环报告；
- 互斥组显式 winner 与整 Mod 排除；
- 注册冲突与 provenance；
- Set/Add/Multiply/Replace 冲突与 behavior 描述；
- 确定性锁与指纹。

不要依赖：

- ZIP/Pak 读取、解压、重打包；
- 游戏启动、Pak 热加载、运行期注入；
- AssetRegistry 新增可枚举资产；
- 按存档内容自动启用；
- UE 编辑器自动化或 PIE；
- 任何未在本仓库测试中证明的运行时行为。

运行时的真实边界见《国际版-运行时与存档证据》§12：启动期 Pak 覆盖可行；运行期注入、热加载、新增可枚举资产、发布版 Python/Puerts/MCPBridge 均不可行或未验证。
