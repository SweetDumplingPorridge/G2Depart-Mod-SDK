# Mod 依赖与冲突解析规范（离线 v1）

> 实现：`sdk/platform_sdk.py` · 测试：`tests/platform/test_sdk.py`  
> 范围：只解析离线描述符；不读取 ZIP/Pak/游戏/存档/UE。  
> 物理容器与 Pak 规则见 [G2mod 分发格式规范草案](G2mod-格式规范草案.md)。

本文件说明 SDK 如何把一组激活描述符解析成确定性计划：版本校验 → 互斥排除 → 依赖检查 → 拓扑排序 → 注册冲突 → 补丁合并 → 锁指纹。任何一步失败都不会产出“部分成功”的计划。

## 1. Mod ID

- 正则：`^[a-z0-9][a-z0-9._-]{2,127}$`。
- 发布后不可变；已存在 ID 不因展示名、作者或包文件名变化而变化。
- 大小写不折叠为不同 ID：`Mod.Alpha` 直接非法，避免 Windows/大小写文件系统歧义。
- 仓库可保存同一 ID 的多个版本；**一个 Profile 只能激活一个**。激活列表出现重复 ID 时：

```json
{
  "code": "DUPLICATE_ACTIVE_ID",
  "details": {
    "modId": "community.ptrd41",
    "versions": ["0.1.0", "0.2.0"]
  }
}
```

## 2. SemVer 与版本范围

### 2.1 SemVer

- 必须是 `MAJOR.MINOR.PATCH[-prerelease][+build]`。
- 数字主版本不得有前导零；数字 prerelease 标识符不得有前导零。
- 优先级遵循 SemVer 2.0.0：数字标识符小于字母标识符；前缀相同时更短者更小；稳定版大于同核心 prerelease。
- `+build` **不参与优先级与范围判断**；`build` 字段也不参与。
- 规范化指纹里，版本范围会去掉 `+build`，避免同一语义产生两个范围哈希。

示例优先级：

```text
1.0.0-alpha < 1.0.0-alpha.1 < 1.0.0-alpha.beta
        < 1.0.0-beta < 1.0.0-beta.2 < 1.0.0-beta.11
        < 1.0.0-rc.1 < 1.0.0
```

### 2.2 范围语法

v1 只接受：

- `*`
- `==1.2.3`
- `>=1.2.3`、`>1.2.3`、`<=1.2.3`、`<1.2.3`
- 多个条件以空格连接，表示逻辑 AND，例如 `>=1.2.0 <2.0.0`

明确拒绝：

- `^`、`~`、`||`、逗号；
- 裸版本 `1.2.3`（必须写 `==1.2.3`）；
- 空字符串。

### 2.3 prerelease 默认不进入稳定范围

若候选版本含 prerelease，只有满足以下条件才算命中：

1. 所有比较器都成立；且
2. 至少一个比较器自身带 prerelease，并且其 `MAJOR.MINOR.PATCH` 与候选版本相同。

```text
>=1.0.0 <2.0.0       不匹配 1.5.0-beta
>=1.0.0-alpha <1.0.0 匹配   1.0.0-beta
*                    不匹配 1.0.0-rc.1
```

## 3. 依赖解析

### 3.1 required

对当前保留（未被互斥排除）的 Mod：

- 依赖 ID 不在激活集合 → `DEPENDENCY_MISSING`；
- 依赖 ID 存在但被互斥组整体排除 → `DEPENDENCY_EXCLUDED_BY_GROUP`；
- 依赖版本不满足范围 → `VERSION_UNSATISFIED`；
- 任一问题都阻断整个计划。

错误同时给出 `affected`：直接依赖者及其所有必需依赖下游闭包。

示例：`mod.qt` 必需 `mod.app`，`mod.app` 必需缺失的 `mod.missing`：

```json
{
  "code": "DEPENDENCY_RESOLUTION_FAILED",
  "details": {
    "problems": [
      {
        "code": "DEPENDENCY_MISSING",
        "modId": "mod.app",
        "dependencyId": "mod.missing",
        "constraint": ">=1.0.0"
      }
    ],
    "affected": ["mod.app", "mod.qt"]
  }
}
```

### 3.2 optional

- 依赖缺席：`OPTIONAL_DEPENDENCY_ABSENT` 警告，不阻断、不要求确认。
- 依赖存在但被互斥组排除：`OPTIONAL_DEPENDENCY_EXCLUDED` 警告，不阻断。
- 依赖存在但版本不满足：
  - 产生 `OPTIONAL_DEPENDENCY_UNSATISFIED` 警告；
  - `requiresAcknowledgement=true`；
  - 传入 `acknowledge_optional=True` 后警告保留、`acknowledged=true`，确认标志清除；
  - 不擅自升级或替换依赖版本。

### 3.3 硬顺序

只有 **required** 依赖产生硬边：

```text
依赖项 -> 依赖者
```

optional 依赖不产生顺序边，避免因“恰好同时启用”而改变用户顺序。

## 4. 目标校验

对保留 Mod 逐项校验：

| 检查 | 失败 code |
| --- | --- |
| `target.gameId` == Profile `gameId`（v1 固定 `g2depart`） | `TARGET_GAME_ID_MISMATCH` |
| Profile 实际版本命中 `target.gameVersion` | `TARGET_GAME_VERSION_UNSATISFIED` |
| `target.engineVersion` == `4.27` | `TARGET_ENGINE_UNSUPPORTED` |
| `target.pakVersion` == `V11` | `TARGET_PAK_UNSUPPORTED` |

目标校验先于依赖/补丁；被互斥组排除的 Mod 不参与目标校验。

## 5. 互斥组（A/B）与整 Mod 排除

### 5.1 声明

Mod 在描述符中声明自己参与的组：

```json
"exclusiveGroups": ["camera"]
```

Profile 为该组给出显式 winner：

```python
ExclusiveGroupRule(group_id="camera", winner="mod.camera-b", reason="用户选择 B")
```

如果描述符不便修改，也可以在 Profile 规则里直接给出成员（适合 A/B 配对）：

```python
ExclusiveGroupRule(
    group_id="camera",
    winner="mod.camera-b",
    reason="Profile 级 A/B",
    members=("mod.camera-a", "mod.camera-b"),
)
```

`members` 显式列表必须包含 winner；它与描述符的 `exclusiveGroups` 声明取并集，未激活的成员被忽略。

### 5.2 规则

1. 某个组有多个**已激活**成员时，必须有显式 winner；否则：

```json
{
  "code": "EXCLUSIVE_GROUP_ERROR",
  "details": {
    "code": "EXCLUSIVE_WINNER_REQUIRED",
    "groupId": "camera",
    "members": ["mod.camera-a", "mod.camera-b"]
  }
}
```

2. winner 必须是该组成员；否则 `EXCLUSIVE_WINNER_NOT_MEMBER`。
3. winner 之外的成员被**整体排除**：
   - 不进入顺序；
   - 其注册 ID 不参与冲突检测；
   - 其补丁不参与合并；
   - 其依赖不再要求满足；
   - 其不兼容声明不再生效；
   - 记录在 `exclusiveDecisions[].excluded`，并在 `excludedProvenance` 中保留 loser 的版本、build、artifact SHA 与 descriptor SHA。
   - 只排除 loser 自身；其他被 Profile 显式选中的 Mod 仍保留（也不会自动删除“仅被 loser 依赖”的 Mod）。激活集合由调用方决定，SDK 不擅自删减其他节点。
4. 如果某个保留 Mod 的 **required** 依赖指向被排除的 loser，不能静默删除该依赖，也不能静默保留 loser，直接阻断（`DEPENDENCY_EXCLUDED_BY_GROUP`）。
5. 若某组的 winner 又被另一个组排除，属于规则自相矛盾：`EXCLUSIVE_WINNER_EXCLUDED`。
6. Profile 给出的组在当前激活集合中不存在：警告 `EXCLUSIVE_GROUP_ABSENT`，不阻断；便于保留可复用配置。
7. 组内只有一个成员且提供了 winner：记录决策，不排除任何 Mod。

“整 Mod 排除”是刻意的：A/B 相机是同一语义资产的两个完整版本，不能只删掉冲突的 row/字段而保留 loser 的其他改动。SDK 不提供“只取 A 的 damage+B 的 range”的混合裁决。

## 6. 拓扑排序

### 6.1 边

| 来源 | 边 |
| --- | --- |
| `A` required 依赖 `B` | `B -> A` |
| `A.loadAfter = [B]` 且两者都保留 | `B -> A` |
| `A.loadBefore = [B]` 且两者都保留 | `A -> B` |

缺席或被排除的 `loadAfter/loadBefore` 目标被忽略，不阻断、不自动安装。

### 6.2 确定性

Kahn 算法，每次从入度为 0 的集合取最小优先级节点：

```text
(在 preferred_order 中的下标, Mod ID)
```

不在 `preferred_order` 中的节点排在其后，并按 Mod ID 字典序。因此：

- 输入描述符列表顺序不影响结果；
- 合法范围内尽量尊重用户偏好；
- 同一组输入与同一 Profile 重复解析得到完全相同的顺序。

### 6.3 成环

若排序后仍有节点，DFS 在剩余子图中找具体环：

```json
{
  "code": "ORDER_CYCLE",
  "details": {
    "cycle": ["mod.a", "mod.b", "mod.a"],
    "edges": [["mod.a", "mod.b"], ["mod.b", "mod.a"]],
    "remaining": ["mod.a", "mod.b"]
  }
}
```

`cycle` 首尾相同，便于直接展示具体边，而不是只报“存在循环”。

## 7. 注册 ID

- 同一 Mod 内，注册 ID 大小写折叠后必须唯一；重复 → 描述符错误。
- 不同 Mod 注册同一 ID（大小写折叠）→ 硬冲突：

```json
{
  "code": "REGISTRATION_CONFLICT",
  "details": {
    "conflicts": [
      {
        "registrationId": "weapon.Camera",
        "owners": [
          {"modId": "mod.alpha", "declaredId": "weapon.Camera", "...": "..."},
          {"modId": "mod.beta", "declaredId": "weapon.camera", "...": "..."}
        ]
      }
    ]
  }
}
```

解析成功时，每个注册项都带 provenance：

```json
{
  "id": "ui.camera.panel",
  "kind": "panel",
  "detail": {"slot": 1},
  "provenance": {
    "modId": "mod.camera-b",
    "version": "1.0.0",
    "build": "r2",
    "artifactSha256": "<64 hex>",
    "descriptorSha256": "<64 hex>"
  }
}
```

注册项按 `(casefold(id), id)` 排序，保证计划稳定。

## 8. 补丁合并

### 8.1 操作与行为描述符

| op | 默认 behavior | 绝对值/相对值 | 可交换 | 冲突规则 |
| --- | --- | --- | --- | --- |
| `set` | `absolute-set` | 绝对 | 否 | 多个 Set 值必须完全一致；不能与 Add/Multiply 混用 |
| `add` | `cumulative-add` | 相对 | 是 | 与其他 Add/Multiply 可组合；不能与 Set/Replace 混用 |
| `multiply` | `cumulative-multiply` | 相对 | 是 | 与其他 Add/Multiply 可组合；不能与 Set/Replace 混用 |
| `replace` | `structural-replace` | 结构绝对 | 否 | 独占；只允许多个完全相同的 Replace |

Add 与 Multiply 同时存在时，规范行为是 `ordered-relative`：

```text
(base + sum(adds)) * product(multiplies)
```

该混合行为不具交换性，但顺序是固定的、文档化的、确定性的。

### 8.2 冲突码

| code | 触发 |
| --- | --- |
| `PATCH_SET_DIVERGENCE` | 同一 target 多个 Set 值不同 |
| `PATCH_ABSOLUTE_RELATIVE_MIX` | Set 与 Add/Multiply 混用 |
| `PATCH_REPLACE_EXCLUSIVE` | Replace 与不同值或其他 op 混用 |
| `PATCH_RESULT_NON_FINITE` | 求值产生 Inf/NaN |

示例：

```json
{
  "code": "PATCH_CONFLICT",
  "details": {
    "conflicts": [
      {
        "target": "row.8.damage",
        "code": "PATCH_SET_DIVERGENCE",
        "message": "multiple absolute sets disagree on the same target",
        "contributors": [
          {"modId": "mod.camera-a", "op": "set", "value": 4500, "...": "..."},
          {"modId": "mod.camera-b", "op": "set", "value": 5000, "...": "..."}
        ]
      }
    ]
  }
}
```

### 8.3 输出计划

每个 target 输出：

```json
{
  "target": "player.speed",
  "behavior": "ordered-relative",
  "behaviorDescriptor": {
    "name": "ordered-relative",
    "absolute": false,
    "commutative": false,
    "merge": "base + sum(adds), then product(multiplies)",
    "conflictsWithRelative": false,
    "description": "..."
  },
  "mergeOrder": "base + sum(adds), then product(multiplies)",
  "resolved": true,
  "baseValue": 10,
  "value": 36,
  "contributors": [
    {"modId": "mod.a", "op": "add", "value": 2, "...": "..."},
    {"modId": "mod.b", "op": "multiply", "value": 3, "...": "..."}
  ]
}
```

### 8.4 关于 base

- `set` / `replace` 直接得到具体值，`resolved=true`。
- `add` / `multiply` 只有在 Profile 提供 `patch_base_values[target]` 时才求值。
- 未提供 base 时，补丁计划保留 `resolved=false`、`value=null`，但操作、贡献者、behavior 与顺序仍进入锁与指纹；管理器可在后续知道基线值后重算。
- 数值运算按固定排序执行，避免浮点求和顺序导致不稳定结果。
- 不允许 NaN/Infinity 输入；求值得到非有限值同样拒绝。

## 9. 解析流水线与失败原子性

严格顺序：

```text
1. 校验 Profile 与激活描述符（重复 ID、描述符字段）
2. 互斥组裁决 -> 整体排除 loser
3. 目标校验（gameId/gameVersion/engine/pak）
4. 依赖解析（required 阻断；optional 警告/确认）
5. 不兼容声明检查
6. 确定性拓扑排序（成环则阻断）
7. 注册 ID 冲突检查
8. 补丁冲突检查/求值
9. 生成锁 + 指纹
```

任何一步失败都会抛错，不返回部分计划。互斥排除在设计上先于依赖检查，因此 loser 的依赖不会误伤保留集合；但保留 Mod 对 loser 的 required 依赖仍会明确报错。

## 10. 锁与指纹

### 10.1 锁内容

- `lockVersion`、`profileId`、`gameId`、`gameVersion`
- `preferredOrder`（仅保留激活 ID）
- `selected[]`：ID、版本、build、artifactSha256、descriptorSha256
- `resolvedOrder`
- `exclusiveGroups[]`：winner、members、excluded、reason
- `registrations[]`、`patches[]`
- `warnings[]`
- `requiresAcknowledgement`
- `patchBaseValues`（仅实际用到的 target）
- `fingerprintAlgorithm`、`fingerprint`

### 10.2 规范化

```python
canonical_json(value) = JSON(
    UTF-8,
    sort_keys=True,
    separators=(",", ":"),
    allow_nan=False
)
fingerprint = sha256(canonical_json(lock without "fingerprint"))
```

保证：

- 输入列表顺序不同，锁与指纹相同；
- 描述符列表内部等价重排，`descriptorSha256` 相同；
- artifact、选中版本、顺序、互斥裁决、注册、补丁、警告任一变化都会改变指纹；
- 不含时间戳、随机数、绝对路径、用户名或占位哈希；
- `verify_lock_fingerprint()` 可检测任何字段篡改。

## 11. 与物理层和运行时层的边界

| 问题 | 本 SDK |
| --- | --- |
| `.g2mod` ZIP 条目、`files[]`、`payloads[]` | 拒绝；由物理格式规范负责 |
| Pak V11/Zlib、挂载点、成员 SHA | 不读取、不验证 |
| 启动期 Pak 覆盖 | 不执行；由管理器部署层负责 |
| 运行中热加载/注入/AssetRegistry 新资产 | 不提供，且现有证据为阻塞 |
| 存档读取/改写 | 不提供 |
| UE 编辑器自动化 | 不调用；MCP 只做过只读诊断 |

## 12. 测试对照

`tests/platform/test_sdk.py` 中的主要对照：

- SemVer 优先级、build 忽略、非法版本；
- `*` 排除 prerelease、显式 prerelease 范围；
- required 缺失的下游影响、版本不满足；
- optional 缺失/存在但不满足/确认；
- 输入顺序无关的拓扑与锁；
- loadAfter/loadBefore、成环路径；
- A/B winner、loser 整 Mod 排除、loser 依赖忽略、保留者依赖 loser 阻断；
- 注册冲突与 provenance；
- Set/Add/Multiply/Replace、混合顺序、未解析、非有限结果；
- 锁指纹稳定性、artifact 变化、篡改检测；
- Schema 字段与代码字段一致、物理字段隔离。
